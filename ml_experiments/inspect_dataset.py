"""Dataset inspection for Smart Campus SEE Marks Prediction."""

import argparse
import os
import pandas as pd


DEFAULT_CSV = r"D:\Downloads\Smart_Campus_VTU_Student_Subject_Dataset_3000.csv"

REQUIRED_COLUMNS = [
    "Student_ID",
    "Previous_CGPA",
    "Backlog_Count",
    "Subject_ID",
    "Subject_Credits",
    "Attendance_Percentage",
    "IA_Test_1_Marks",
    "IA_Test_2_Marks",
    "IAT_Marks",
    "CCE_Marks",
    "Total_CIE_Marks",
    "Actual_SEE_Marks",
]


def load_dataset(csv_path: str) -> pd.DataFrame:
    """Load and validate the Smart Campus dataset."""

    if not os.path.isfile(csv_path):
        raise FileNotFoundError(
            f"Dataset not found at '{csv_path}'."
        )

    df = pd.read_csv(csv_path)

    missing_columns = [
        col for col in REQUIRED_COLUMNS if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Required columns missing: {missing_columns}"
        )

    return df


def inspect_dataset(csv_path: str) -> dict:
    """Generate a detailed dataset inspection report."""

    df = load_dataset(csv_path)

    missing_counts = df.isnull().sum()
    duplicate_count = int(
        df.duplicated(subset=["Student_ID", "Subject_ID"]).sum()
    )

    numeric_columns = df.select_dtypes(
        include=["number"]
    ).columns.tolist()

    summary = {
        "rows": len(df),
        "columns": len(df.columns),
        "unique_students": int(df["Student_ID"].nunique()),
        "unique_subjects": int(df["Subject_ID"].nunique()),
        "missing_total": int(missing_counts.sum()),
        "missing_counts": missing_counts.to_dict(),
        "duplicate_student_subjects": duplicate_count,
        "numeric_columns": numeric_columns,
        "student_subject_counts": (
            df.groupby("Student_ID").size().describe().to_dict()
        ),
        "see_statistics": df["Actual_SEE_Marks"].describe().to_dict(),
        "see_distribution": pd.cut(
            df["Actual_SEE_Marks"],
            bins=[0, 10, 20, 30, 40, 50],
            include_lowest=True,
        ).value_counts().sort_index().to_dict(),
        "feature_ranges": df[numeric_columns].agg(
            ["min", "max", "mean"]
        ).to_dict(),
    }

    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Inspect Smart Campus SEE Marks Dataset"
    )

    parser.add_argument(
        "--csv",
        default=DEFAULT_CSV,
        help="Path to the Smart Campus CSV dataset",
    )

    args = parser.parse_args()

    summary = inspect_dataset(args.csv)

    print("\n========== SMART CAMPUS DATASET INSPECTION ==========")

    print(f"\nTotal Records: {summary['rows']}")
    print(f"Total Columns: {summary['columns']}")
    print(f"Unique Students: {summary['unique_students']}")
    print(f"Unique Subjects: {summary['unique_subjects']}")

    print(f"\nMissing Values: {summary['missing_total']}")
    print(
        "Duplicate Student-Subject Records:",
        summary["duplicate_student_subjects"],
    )

    print("\nMissing Values Per Column:")
    print(pd.Series(summary["missing_counts"]))

    print("\nStudent Subject Count Statistics:")
    print(pd.Series(summary["student_subject_counts"]))

    print("\nSEE Marks Statistics:")
    print(pd.Series(summary["see_statistics"]))

    print("\nSEE Marks Distribution:")
    print(pd.Series(summary["see_distribution"]))

    print("\nFeature Ranges (Min, Max, Mean):")
    print(pd.DataFrame(summary["feature_ranges"]))

    print("\n======================================================")


if __name__ == "__main__":
    main()