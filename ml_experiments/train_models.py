"""Model definitions and training pipelines for the 5 required regression models."""

import argparse
import os
import joblib
from sklearn.base import clone
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import Pipeline
from sklearn.svm import SVR
from sklearn.tree import DecisionTreeRegressor

from ml_experiments.inspect_dataset import DEFAULT_CSV, load_uci_dataset
from ml_experiments.preprocess import prepare_features_and_target

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "outputs")


def get_five_models(random_state: int = 42) -> dict:
    """Return exactly the five regression models specified for comparison."""
    return {
        "Linear Regression": LinearRegression(),
        "Decision Tree Regressor": DecisionTreeRegressor(max_depth=6, random_state=random_state),
        "Random Forest Regressor": RandomForestRegressor(n_estimators=150, random_state=random_state),
        "Support Vector Regression": SVR(kernel="rbf", C=10.0, epsilon=0.5),
        "K-Nearest Neighbors Regressor": KNeighborsRegressor(n_neighbors=7),
    }


def train_experiment(df, include_g1_g2: bool, output_dir: str = OUTPUT_DIR):
    """Train all 5 models under a single unified preprocessing & split setup."""
    os.makedirs(output_dir, exist_ok=True)
    X_train, X_test, y_train, y_test, preprocessor = prepare_features_and_target(
        df, include_g1_g2=include_g1_g2
    )
    models = get_five_models()
    trained = {}
    exp_tag = "with_g1_g2" if include_g1_g2 else "without_g1_g2"

    for name, estimator in models.items():
        pipe = Pipeline(steps=[("preprocessor", clone(preprocessor)), ("model", estimator)])
        pipe.fit(X_train, y_train)
        trained[name] = pipe

        safe_name = name.lower().replace(" ", "_")
        joblib.dump(pipe, os.path.join(output_dir, f"{exp_tag}__{safe_name}.joblib"))

    return trained, X_train, X_test, y_train, y_test


def main():
    parser = argparse.ArgumentParser(description="Train 5 regression models on UCI Student Performance Dataset")
    parser.add_argument("--csv", default=DEFAULT_CSV)
    args = parser.parse_args()

    df = load_uci_dataset(args.csv)
    for include_flag in (True, False):
        tag = "with G1 & G2 (late-term forecasting)" if include_flag else "without G1 & G2 (early-semester prediction)"
        trained, X_train, X_test, _, _ = train_experiment(df, include_g1_g2=include_flag)
        print(f"Trained {len(trained)} models [{tag}] | train={len(X_train)}, test={len(X_test)}")


if __name__ == "__main__":
    main()
