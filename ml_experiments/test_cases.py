"""Generate SEE marks prediction test cases."""

import argparse
import os

import joblib
import pandas as pd

from ml_experiments.inspect_dataset import (
    DEFAULT_CSV,
    load_dataset,
)

from ml_experiments.preprocess import (
    FEATURE_EXPERIMENTS,
    GROUP_COLUMN,
    prepare_features_and_target,
)

from ml_experiments.train_models import OUTPUT_DIR


def generate_test_cases(
    df: pd.DataFrame,
    n_samples: int = 10,
    output_dir: str = OUTPUT_DIR,
) -> pd.DataFrame:
    """Generate test cases using the final selected model."""

    if n_samples < 1:
        raise ValueError("n_samples must be at least 1.")

    # Locate final model and evaluation results.
    model_path = os.path.join(
        output_dir,
        "best_model_overall.joblib",
    )

    metrics_path = os.path.join(
        output_dir,
        "final_test_metrics.csv",
    )

    if not os.path.isfile(model_path):
        raise FileNotFoundError(
            f"Final model not found: {model_path}. "
            "Run evaluate_models.py first."
        )

    if not os.path.isfile(metrics_path):
        raise FileNotFoundError(
            f"Final test metrics not found: {metrics_path}."
        )

    # Read the selected feature experiment.
    metrics_df = pd.read_csv(metrics_path)

    if metrics_df.empty:
        raise ValueError(
            "Final test metrics file is empty."
        )

    feature_set = str(
        metrics_df.iloc[0]["Experiment"]
    ).upper()

    if feature_set not in FEATURE_EXPERIMENTS:
        raise ValueError(
            f"Invalid feature experiment: {feature_set}"
        )

    model_name = metrics_df.iloc[0]["Model"]

    # Load the final trained model.
    model = joblib.load(model_path)

    # Recreate the same student-wise dataset split.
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

    if X_test.empty:
        raise ValueError("Testing dataset is empty.")

    # Select a reproducible sample from final test records.
    sample_count = min(n_samples, len(X_test))

    sample_X = X_test.sample(
        n=sample_count,
        random_state=42,
    )

    sample_y = y_test.loc[sample_X.index]

    # Predict SEE marks.
    predictions = model.predict(sample_X)

    records = []

    for position, idx in enumerate(sample_X.index):

        actual = float(sample_y.loc[idx])
        predicted = float(predictions[position])

        record = {
            "Dataset_Row_Index": int(idx),
            "Student_ID": df.at[idx, GROUP_COLUMN],
            "Subject_ID": df.at[idx, "Subject_ID"],
            "Experiment": feature_set,
            "Model": model_name,
        }

        # Include the features used by the selected model.
        for feature in FEATURE_EXPERIMENTS[feature_set]:
            record[feature] = sample_X.at[idx, feature]

        record.update({
            "Actual_SEE_Marks": round(actual, 2),
            "Predicted_SEE_Marks": round(predicted, 2),
            "Absolute_Error": round(
                abs(actual - predicted),
                2,
            ),
        })

        records.append(record)

    result_df = pd.DataFrame(records)

    # Save test cases.
    os.makedirs(output_dir, exist_ok=True)

    output_path = os.path.join(
        output_dir,
        f"test_cases_experiment_{feature_set}.csv",
    )

    result_df.to_csv(
        output_path,
        index=False,
    )

    print(f"\nExperiment: {feature_set}")
    print(f"Model: {model_name}")
    print(f"Test cases generated: {len(result_df)}")
    print(f"Saved to: {output_path}")

    return result_df


def main():

    parser = argparse.ArgumentParser(
        description="Generate SEE marks prediction test cases."
    )

    parser.add_argument(
        "--csv",
        default=DEFAULT_CSV,
    )

    parser.add_argument(
        "--samples",
        type=int,
        default=10,
    )

    args = parser.parse_args()

    df = load_dataset(args.csv)

    result = generate_test_cases(
        df,
        n_samples=args.samples,
    )

    print("\nPREDICTION TEST CASES")
    print("==============================")

    print(
        result.to_string(index=False)
    )


if __name__ == "__main__":
    main()