"""Training individual and ensemble models for SEE marks prediction."""

import os
import joblib

from sklearn.base import clone
from sklearn.ensemble import RandomForestRegressor, VotingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline
from sklearn.tree import DecisionTreeRegressor

from ml_experiments.preprocess import (
    FEATURE_EXPERIMENTS,
    prepare_features_and_target,
)


# Store new experiment results separately from previous results.
OUTPUT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "outputs",
    "train_val_test",
)


def get_three_models(random_state: int = 42) -> dict:
    """Return the three selected regression models."""

    return {
        "Linear Regression": LinearRegression(),

        "Decision Tree": DecisionTreeRegressor(
            max_depth=6,
            random_state=random_state,
        ),

        "Random Forest": RandomForestRegressor(
            n_estimators=150,
            random_state=random_state,
            n_jobs=-1,
        ),
    }


def get_all_models(preprocessor, random_state: int = 42) -> dict:
    """Create three individual models and four ensemble models."""

    base_models = get_three_models(random_state)

    pipelines = {
        name: Pipeline(steps=[
            ("preprocessor", clone(preprocessor)),
            ("model", clone(estimator)),
        ])
        for name, estimator in base_models.items()
    }

    models = {
        **pipelines,

        "Linear Regression + Decision Tree": VotingRegressor([
            ("linear", clone(pipelines["Linear Regression"])),
            ("tree", clone(pipelines["Decision Tree"])),
        ]),

        "Linear Regression + Random Forest": VotingRegressor([
            ("linear", clone(pipelines["Linear Regression"])),
            ("forest", clone(pipelines["Random Forest"])),
        ]),

        "Decision Tree + Random Forest": VotingRegressor([
            ("tree", clone(pipelines["Decision Tree"])),
            ("forest", clone(pipelines["Random Forest"])),
        ]),

        "All Three Models": VotingRegressor([
            ("linear", clone(pipelines["Linear Regression"])),
            ("tree", clone(pipelines["Decision Tree"])),
            ("forest", clone(pipelines["Random Forest"])),
        ]),
    }

    return models


def get_safe_model_name(name: str) -> str:
    """Convert model name into a safe filename."""

    return (
        name.lower()
        .replace(" + ", "_plus_")
        .replace(" ", "_")
    )


def train_experiment(
    df,
    feature_set: str = "A",
    output_dir: str = OUTPUT_DIR,
):
    """Train seven models using training data only."""

    feature_set = feature_set.upper()

    if feature_set not in FEATURE_EXPERIMENTS:
        raise ValueError(
            f"Invalid feature set: {feature_set}"
        )

    os.makedirs(output_dir, exist_ok=True)

    (
        X_train,
        X_val,
        X_test,
        y_train,
        y_val,
        y_test,
        preprocessor,
    ) = prepare_features_and_target(
        df,
        feature_set=feature_set,
    )

    models = get_all_models(preprocessor)

    trained_models = {}

    for name, model in models.items():

        print(
            f"Training Experiment {feature_set}: {name}"
        )

        # Only training data is used here.
        model.fit(X_train, y_train)

        trained_models[name] = model

        safe_name = get_safe_model_name(name)

        model_path = os.path.join(
            output_dir,
            f"experiment_{feature_set}__{safe_name}.joblib",
        )

        joblib.dump(model, model_path)

    return (
        trained_models,
        X_train,
        X_val,
        X_test,
        y_train,
        y_val,
        y_test,
    )


def main():

    import argparse
    import pandas as pd

    parser = argparse.ArgumentParser(
        description="Train SEE marks regression models."
    )

    parser.add_argument(
        "--csv",
        default=(
            r"D:\Downloads"
            r"\Smart_Campus_VTU_Student_Subject_Dataset_3000.csv"
        ),
    )

    args = parser.parse_args()

    df = pd.read_csv(args.csv)

    total_models = 0

    for feature_set in FEATURE_EXPERIMENTS:

        (
            trained,
            X_train,
            X_val,
            X_test,
            _,
            _,
            _,
        ) = train_experiment(
            df,
            feature_set=feature_set,
        )

        total_models += len(trained)

        print(f"\nExperiment {feature_set} completed.")
        print(f"Training records: {len(X_train)}")
        print(f"Validation records: {len(X_val)}")
        print(f"Testing records: {len(X_test)}")
        print(f"Models trained: {len(trained)}")

    print("\n======================================")
    print(f"Total models trained: {total_models}")
    print("Expected models: 28")
    print(f"New model directory: {OUTPUT_DIR}")
    print("All training experiments completed.")
    print("======================================")


if __name__ == "__main__":
    main()