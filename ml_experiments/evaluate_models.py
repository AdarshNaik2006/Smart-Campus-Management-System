"""Evaluate SEE prediction models using validation and final testing data."""

import argparse
import os

import joblib
import numpy as np
import pandas as pd

from sklearn.base import clone
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    r2_score,
)

from ml_experiments.inspect_dataset import DEFAULT_CSV, load_dataset
from ml_experiments.preprocess import (
    FEATURE_EXPERIMENTS,
    GROUP_COLUMN,
    TARGET_COLUMN,
    prepare_features_and_target,
)
from ml_experiments.train_models import (
    OUTPUT_DIR,
    get_safe_model_name,
)


CATEGORIES = ["Low", "Average", "Good", "Excellent"]

MODEL_NAMES = [
    "Linear Regression",
    "Decision Tree",
    "Random Forest",
    "Linear Regression + Decision Tree",
    "Linear Regression + Random Forest",
    "Decision Tree + Random Forest",
    "All Three Models",
]


def get_see_category(marks):
    """Convert SEE marks into descriptive categories."""

    marks = np.clip(np.asarray(marks, dtype=float), 0, 50)

    return np.select(
        [
            marks < 20,
            marks < 30,
            marks < 40,
        ],
        [
            "Low",
            "Average",
            "Good",
        ],
        default="Excellent",
    )


def calculate_regression_metrics(actual, predicted):
    """Calculate regression evaluation metrics."""

    mae = mean_absolute_error(actual, predicted)

    rmse = np.sqrt(
        mean_squared_error(actual, predicted)
    )

    r2 = r2_score(actual, predicted)

    return {
        "MAE": mae,
        "RMSE": rmse,
        "R2": r2,
    }


def calculate_classification_metrics(actual, predicted):
    """Calculate secondary classification metrics."""

    actual_categories = get_see_category(actual)
    predicted_categories = get_see_category(predicted)

    precision, recall, f1, _ = (
        precision_recall_fscore_support(
            actual_categories,
            predicted_categories,
            labels=CATEGORIES,
            average="weighted",
            zero_division=0,
        )
    )

    return {
        "Accuracy": accuracy_score(
            actual_categories,
            predicted_categories,
        ),
        "Precision": precision,
        "Recall": recall,
        "F1_Score": f1,
    }


def save_confusion_matrix(actual, predicted, output_path):
    """Generate and save a confusion matrix."""

    matrix = confusion_matrix(
        get_see_category(actual),
        get_see_category(predicted),
        labels=CATEGORIES,
    )

    matrix_df = pd.DataFrame(
        matrix,
        index=CATEGORIES,
        columns=CATEGORIES,
    )

    matrix_df.index.name = "Actual / Predicted"
    matrix_df.to_csv(output_path)


def evaluate_models_for_dataframe(
    df,
    output_dir=OUTPUT_DIR,
):
    """
    Compare models on validation data.

    Retrain the selected model using training + validation data.
    Evaluate the selected model on the final testing data.
    """

    os.makedirs(output_dir, exist_ok=True)

    validation_regression_results = []
    validation_classification_results = []

    # Store the dataset splits for each experiment.
    experiment_data = {}

    # --------------------------------------------------
    # PHASE 1: VALIDATION
    # --------------------------------------------------

    print("\n======================================")
    print("PHASE 1: VALIDATION MODEL COMPARISON")
    print("======================================")

    for feature_set in FEATURE_EXPERIMENTS:

        print(f"\nEvaluating Experiment {feature_set}")

        (
            X_train,
            X_val,
            X_test,
            y_train,
            y_val,
            y_test,
            _,
        ) = prepare_features_and_target(
            df,
            feature_set=feature_set,
        )

        experiment_data[feature_set] = (
            X_train,
            X_val,
            X_test,
            y_train,
            y_val,
            y_test,
        )

        print(f"Training records: {len(X_train)}")
        print(f"Validation records: {len(X_val)}")
        print(f"Testing records: {len(X_test)}")

        for model_name in MODEL_NAMES:

            safe_name = get_safe_model_name(model_name)

            model_filename = (
                f"experiment_{feature_set}__"
                f"{safe_name}.joblib"
            )

            model_path = os.path.join(
                output_dir,
                model_filename,
            )

            if not os.path.exists(model_path):
                raise FileNotFoundError(
                    f"Trained model not found: {model_path}"
                )

            model = joblib.load(model_path)

            # Use validation data for model comparison.
            predictions = model.predict(X_val)

            regression_metrics = (
                calculate_regression_metrics(
                    y_val,
                    predictions,
                )
            )

            classification_metrics = (
                calculate_classification_metrics(
                    y_val,
                    predictions,
                )
            )

            validation_regression_results.append({
                "Experiment": feature_set,
                "Model": model_name,
                **regression_metrics,
            })

            validation_classification_results.append({
                "Experiment": feature_set,
                "Model": model_name,
                **classification_metrics,
            })

            matrix_path = os.path.join(
                output_dir,
                f"validation_confusion_matrix_{feature_set}_"
                f"{safe_name}.csv",
            )

            save_confusion_matrix(
                y_val,
                predictions,
                matrix_path,
            )

            print(f"Completed: {model_name}")

    # Save validation regression comparison.
    regression_table = pd.DataFrame(
        validation_regression_results
    ).sort_values(
        by="RMSE",
        ascending=True,
    )

    regression_path = os.path.join(
        output_dir,
        "validation_regression_comparison.csv",
    )

    regression_table.to_csv(
        regression_path,
        index=False,
        float_format="%.4f",
    )

    # Save validation classification comparison.
    classification_table = pd.DataFrame(
        validation_classification_results
    ).sort_values(
        by="F1_Score",
        ascending=False,
    )

    classification_path = os.path.join(
        output_dir,
        "validation_classification_metrics.csv",
    )

    classification_table.to_csv(
        classification_path,
        index=False,
        float_format="%.4f",
    )

    # --------------------------------------------------
    # PHASE 2: SELECT BEST MODEL
    # --------------------------------------------------

    best_result = regression_table.iloc[0]

    best_feature_set = best_result["Experiment"]
    best_model_name = best_result["Model"]

    print("\n======================================")
    print("MODEL SELECTED USING VALIDATION DATA")
    print("======================================")

    print(f"Experiment: {best_feature_set}")
    print(f"Model: {best_model_name}")
    print(f"Validation MAE: {best_result['MAE']:.4f}")
    print(f"Validation RMSE: {best_result['RMSE']:.4f}")
    print(f"Validation R2: {best_result['R2']:.4f}")

    # --------------------------------------------------
    # PHASE 3: RETRAIN SELECTED MODEL
    # --------------------------------------------------

    print("\n======================================")
    print("PHASE 3: FINAL MODEL TRAINING")
    print("======================================")

    (
        X_train,
        X_val,
        X_test,
        y_train,
        y_val,
        y_test,
    ) = experiment_data[best_feature_set]

    safe_name = get_safe_model_name(best_model_name)

    selected_model_path = os.path.join(
        output_dir,
        f"experiment_{best_feature_set}__"
        f"{safe_name}.joblib",
    )

    selected_model = joblib.load(selected_model_path)

    # Clone removes the earlier fitted state.
    final_model = clone(selected_model)

    # Combine training and validation records.
    X_train_val = pd.concat(
        [X_train, X_val],
        axis=0,
    )

    y_train_val = pd.concat(
        [y_train, y_val],
        axis=0,
    )

    print(
        f"Final training records: {len(X_train_val)}"
    )

    # Fit the selected model on training + validation data.
    final_model.fit(
        X_train_val,
        y_train_val,
    )

    best_output_path = os.path.join(
        output_dir,
        "best_model_overall.joblib",
    )

    joblib.dump(
        final_model,
        best_output_path,
    )

    print("Final model trained and saved.")

    # --------------------------------------------------
    # PHASE 4: FINAL TESTING
    # --------------------------------------------------

    print("\n======================================")
    print("PHASE 4: FINAL TEST EVALUATION")
    print("======================================")

    # The testing data is used only for the selected model.
    test_predictions = final_model.predict(X_test)

    test_regression_metrics = (
        calculate_regression_metrics(
            y_test,
            test_predictions,
        )
    )

    test_classification_metrics = (
        calculate_classification_metrics(
            y_test,
            test_predictions,
        )
    )

    final_test_results = {
        "Experiment": best_feature_set,
        "Model": best_model_name,
        **test_regression_metrics,
        **test_classification_metrics,
    }

    final_test_table = pd.DataFrame([
        final_test_results
    ])

    final_test_path = os.path.join(
        output_dir,
        "final_test_metrics.csv",
    )

    final_test_table.to_csv(
        final_test_path,
        index=False,
        float_format="%.4f",
    )

    # Save final test confusion matrix.
    final_matrix_path = os.path.join(
        output_dir,
        "final_test_confusion_matrix.csv",
    )

    save_confusion_matrix(
        y_test,
        test_predictions,
        final_matrix_path,
    )

    # Save individual final test predictions.
    prediction_data = {
        "Student_ID": df.loc[
            X_test.index, GROUP_COLUMN
        ].to_numpy(),

        "Subject_ID": df.loc[
            X_test.index, "Subject_ID"
        ].to_numpy(),

        "Actual_SEE_Marks": y_test.to_numpy(),

        "Predicted_SEE_Marks": test_predictions,

        "Absolute_Error": np.abs(
            y_test.to_numpy() - test_predictions
        ),
    }

    predictions_df = pd.DataFrame(prediction_data)

    predictions_path = os.path.join(
        output_dir,
        "final_test_predictions.csv",
    )

    predictions_df.to_csv(
        predictions_path,
        index=False,
    )

    print("\nFINAL TEST RESULTS")
    print("------------------------------")

    print(f"MAE: {test_regression_metrics['MAE']:.4f}")
    print(f"RMSE: {test_regression_metrics['RMSE']:.4f}")
    print(f"R2: {test_regression_metrics['R2']:.4f}")

    print(
        "Classification accuracy: "
        f"{test_classification_metrics['Accuracy']:.4f}"
    )

    print("\n======================================")
    print("ML EVALUATION COMPLETED")
    print("======================================")

    print(f"Validation regression results: {regression_path}")
    print(f"Validation classification results: {classification_path}")
    print(f"Final test metrics: {final_test_path}")
    print(f"Final model: {best_output_path}")
    print(f"Final predictions: {predictions_path}")

    return (
        regression_table,
        classification_table,
        final_test_table,
    )


def main():

    parser = argparse.ArgumentParser(
        description="Evaluate Smart Campus SEE prediction models."
    )

    parser.add_argument(
        "--csv",
        default=DEFAULT_CSV,
    )

    args = parser.parse_args()

    df = load_dataset(args.csv)

    evaluate_models_for_dataframe(df)


if __name__ == "__main__":
    main()