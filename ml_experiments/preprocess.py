"""Preprocessing utilities for UCI Student Performance regression experiments."""

from typing import Tuple
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


def prepare_features_and_target(
    df: pd.DataFrame,
    include_g1_g2: bool = True,
    test_size: float = 0.2,
    random_state: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series, ColumnTransformer]:
    """Clean duplicates, split train/test, and build ColumnTransformer preprocessor.

    Scaling (`StandardScaler`) is applied to numeric columns so distance/kernel
    models (SVR and KNN) operate on standardized scales consistently with all models.
    """
    if "G3" not in df.columns:
        raise ValueError("Target column 'G3' not found in dataset.")

    cleaned = df.drop_duplicates().copy()
    drop_cols = ["G3"]
    if not include_g1_g2:
        for col in ("G1", "G2"):
            if col in cleaned.columns:
                drop_cols.append(col)

    X = cleaned.drop(columns=drop_cols)
    y = cleaned["G3"].astype(float)

    numeric_cols = X.select_dtypes(include=["number", "bool"]).columns.tolist()
    categorical_cols = [c for c in X.columns if c not in numeric_cols]

    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )

    preprocessor = ColumnTransformer(
        transformers=[
            ("num", numeric_pipeline, numeric_cols),
            ("cat", categorical_pipeline, categorical_cols),
        ]
    )

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_state
    )
    return X_train, X_test, y_train, y_test, preprocessor
