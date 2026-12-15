"""Data preprocessing for Smart Campus SEE Marks Prediction."""

from typing import Tuple

import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


TARGET_COLUMN = "Actual_SEE_Marks"
GROUP_COLUMN = "Student_ID"

BASE_FEATURES = [
    "Previous_CGPA",
    "Backlog_Count",
    "Attendance_Percentage",
    "Total_CIE_Marks",
]

FEATURE_EXPERIMENTS = {
    "A": BASE_FEATURES,
    "B": BASE_FEATURES + ["Subject_ID"],
    "C": BASE_FEATURES + ["Subject_Credits"],
    "D": BASE_FEATURES + ["Subject_ID", "Subject_Credits"],
}


def prepare_features_and_target(
    df: pd.DataFrame,
    feature_set: str = "A",
    test_size: float = 0.15,
    validation_size: float = 0.15,
    random_state: int = 42,
) -> Tuple[
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.Series,
    pd.Series,
    pd.Series,
    ColumnTransformer,
]:
    """
    Prepare features and create student-wise train, validation and test sets.

    test_size and validation_size represent proportions of the full dataset.
    """

    feature_set = feature_set.upper()

    if feature_set not in FEATURE_EXPERIMENTS:
        raise ValueError(
            f"Invalid feature set '{feature_set}'. "
            "Choose A, B, C or D."
        )

    selected_features = FEATURE_EXPERIMENTS[feature_set]

    required_columns = (
        selected_features + [TARGET_COLUMN, GROUP_COLUMN]
    )

    missing_columns = [
        col for col in required_columns if col not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"Required columns missing: {missing_columns}"
        )

    if df[required_columns].isnull().any().any():
        raise ValueError(
            "Missing values found in required columns."
        )

    if not 0 < test_size < 1:
        raise ValueError("test_size must be between 0 and 1.")

    if not 0 < validation_size < 1:
        raise ValueError("validation_size must be between 0 and 1.")

    if test_size + validation_size >= 1:
        raise ValueError(
            "Training proportion must be greater than zero."
        )

    X = df[selected_features].copy()
    y = df[TARGET_COLUMN].astype(float)
    groups = df[GROUP_COLUMN].copy()

    # Identify numerical and categorical features.
    numeric_columns = [
        col for col in selected_features
        if col != "Subject_ID"
    ]

    categorical_columns = [
        col for col in selected_features
        if col == "Subject_ID"
    ]

    # Numerical preprocessing.
    numeric_pipeline = Pipeline(steps=[
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
    ])

    # Categorical preprocessing.
    categorical_pipeline = Pipeline(steps=[
        ("imputer", SimpleImputer(strategy="most_frequent")),
        (
            "encoder",
            OneHotEncoder(
                handle_unknown="ignore",
                sparse_output=False,
            ),
        ),
    ])

    # Combine preprocessing pipelines.
    transformers = []

    if numeric_columns:
        transformers.append(
            ("num", numeric_pipeline, numeric_columns)
        )

    if categorical_columns:
        transformers.append(
            ("cat", categorical_pipeline, categorical_columns)
        )

    preprocessor = ColumnTransformer(
        transformers=transformers
    )

    # First split: reserve the final testing students.
    first_splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=test_size,
        random_state=random_state,
    )

    train_val_indices, test_indices = next(
        first_splitter.split(X, y, groups=groups)
    )

    # Extract the remaining training and validation candidates.
    X_train_val = X.iloc[train_val_indices]
    y_train_val = y.iloc[train_val_indices]
    groups_train_val = groups.iloc[train_val_indices]

    # Calculate validation proportion within the remaining data.
    validation_fraction = (
        validation_size / (1 - test_size)
    )

    # Second split: separate validation students.
    second_splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=validation_fraction,
        random_state=random_state,
    )

    train_relative_indices, val_relative_indices = next(
        second_splitter.split(
            X_train_val,
            y_train_val,
            groups=groups_train_val,
        )
    )

    train_indices = train_val_indices[train_relative_indices]
    val_indices = train_val_indices[val_relative_indices]

    # Create the three feature datasets.
    X_train = X.iloc[train_indices].copy()
    X_val = X.iloc[val_indices].copy()
    X_test = X.iloc[test_indices].copy()

    # Create the three target datasets.
    y_train = y.iloc[train_indices].copy()
    y_val = y.iloc[val_indices].copy()
    y_test = y.iloc[test_indices].copy()

    # Verify student separation.
    train_students = set(groups.iloc[train_indices])
    val_students = set(groups.iloc[val_indices])
    test_students = set(groups.iloc[test_indices])

    if train_students.intersection(val_students):
        raise RuntimeError(
            "Student leakage detected between training and validation."
        )

    if train_students.intersection(test_students):
        raise RuntimeError(
            "Student leakage detected between training and testing."
        )

    if val_students.intersection(test_students):
        raise RuntimeError(
            "Student leakage detected between validation and testing."
        )

    return (
        X_train,
        X_val,
        X_test,
        y_train,
        y_val,
        y_test,
        preprocessor,
    )