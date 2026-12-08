"""Dataset inspection for UCI Student Performance Dataset."""

import argparse
import os
import pandas as pd

DEFAULT_CSV = os.path.join(os.path.dirname(__file__), "data", "student-mat.csv")


def load_uci_dataset(csv_path: str) -> pd.DataFrame:
    if not os.path.isfile(csv_path):
        raise FileNotFoundError(
            f"Dataset CSV not found at '{csv_path}'. Download student-mat.csv from the UCI Student Performance Dataset and place it there."
        )
    # UCI student dataset uses ';' delimiter; auto-detect ',' fallback if needed
    df = pd.read_csv(csv_path, sep=";")
    if df.shape[1] == 1:
        df = pd.read_csv(csv_path, sep=",")
    return df


def inspect_dataset(csv_path: str) -> dict:
    df = load_uci_dataset(csv_path)
    missing_counts = df.isnull().sum()
    missing_total = int(missing_counts.sum())
    duplicate_count = int(df.duplicated().sum())
    numeric_cols = df.select_dtypes(include=["number", "bool"]).columns.tolist()
    categorical_cols = [c for c in df.columns if c not in numeric_cols]

    summary = {
        "rows": int(df.shape[0]),
        "columns": int(df.shape[1]),
        "missing_total": missing_total,
        "duplicate_rows": duplicate_count,
        "categorical_columns": categorical_cols,
        "numeric_columns": numeric_cols,
        "target_stats": df["G3"].describe().to_dict() if "G3" in df.columns else {},
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description="Inspect UCI Student Performance Dataset")
    parser.add_argument("--csv", default=DEFAULT_CSV, help="Path to student-mat.csv or student-por.csv")
    args = parser.parse_args()

    summary = inspect_dataset(args.csv)
    print("=== UCI Dataset Inspection ===")
    print(f"Shape: {summary['rows']} rows x {summary['columns']} columns")
    print(f"Missing values: {summary['missing_total']}")
    print(f"Duplicate rows: {summary['duplicate_rows']}")
    print(f"Categorical columns ({len(summary['categorical_columns'])}): {summary['categorical_columns']}")
    print(f"Numeric columns ({len(summary['numeric_columns'])}): {summary['numeric_columns']}")
    if summary["target_stats"]:
        print("Target (G3) summary:", summary["target_stats"])


if __name__ == "__main__":
    main()
