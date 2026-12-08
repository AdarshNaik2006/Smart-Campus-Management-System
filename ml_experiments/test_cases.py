"""Separate test-case verification table: input features, actual G3, predicted G3, absolute error."""

import argparse
import os
import joblib
import pandas as pd

from ml_experiments.inspect_dataset import DEFAULT_CSV, load_uci_dataset
from ml_experiments.preprocess import prepare_features_and_target
from ml_experiments.train_models import OUTPUT_DIR


def generate_test_cases(df: pd.DataFrame, include_g1_g2: bool = False, n_samples: int = 10, output_dir: str = OUTPUT_DIR) -> pd.DataFrame:
    exp_tag = "with_g1_g2" if include_g1_g2 else "without_g1_g2"
    model_path = os.path.join(output_dir, f"best_model_{exp_tag}.joblib")
    if not os.path.isfile(model_path):
        raise FileNotFoundError(
            f"Best model artifact not found at '{model_path}'. Run evaluate_models.py first."
        )

    model = joblib.load(model_path)
    _, X_test, _, y_test, _ = prepare_features_and_target(df, include_g1_g2=include_g1_g2)

    sample_X = X_test.iloc[:n_samples].copy()
    sample_y = y_test.iloc[:n_samples].values
    preds = model.predict(sample_X)

    records = []
    for idx in range(len(sample_X)):
        row_features = sample_X.iloc[idx].to_dict()
        actual = float(sample_y[idx])
        predicted = round(float(preds[idx]), 2)
        abs_err = round(abs(actual - predicted), 2)
        records.append(
            {
                "Sample_Index": int(sample_X.index[idx]),
                "Key_Features": {
                    k: row_features[k]
                    for k in ("studytime", "failures", "absences", "G1", "G2")
                    if k in row_features
                },
                "Actual_G3": actual,
                "Predicted_G3": predicted,
                "Absolute_Error": abs_err,
            }
        )

    out_df = pd.DataFrame(records)
    out_csv = os.path.join(output_dir, f"test_cases_{exp_tag}.csv")
    out_df.to_csv(out_csv, index=False)
    return out_df


def main():
    parser = argparse.ArgumentParser(description="Generate structured prediction test cases")
    parser.add_argument("--csv", default=DEFAULT_CSV)
    parser.add_argument("--with-g1-g2", action="store_true", help="Evaluate test cases for with_g1_g2 model")
    parser.add_argument("--samples", type=int, default=10)
    args = parser.parse_args()

    df = load_uci_dataset(args.csv)
    table = generate_test_cases(df, include_g1_g2=args.with_g1_g2, n_samples=args.samples)
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
