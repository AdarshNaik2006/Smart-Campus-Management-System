"""
Integration-ready predictor for Smart Campus SEE marks prediction.

This module predicts SEE marks out of 50 using the selected
Experiment C model.

NOTE:
This predictor is not connected to live dashboards.
Validation on real engineering-college data is required
before production integration.
"""

import math
import os

import joblib
import pandas as pd

from ml_experiments.train_models import OUTPUT_DIR


# Features used by the selected Experiment C model.
REQUIRED_FEATURES = [
    "Previous_CGPA",
    "Backlog_Count",
    "Attendance_Percentage",
    "Total_CIE_Marks",
    "Subject_Credits",
]


class AcademicPerformancePredictor:
    """Predict SEE marks using the final trained ML model."""

    def __init__(self, model_path: str = None):

        self.model_path = model_path or os.path.join(
            OUTPUT_DIR,
            "best_model_overall.joblib",
        )

        self._pipeline = None

    def load(self) -> None:
        """Load the saved final model."""

        if not os.path.isfile(self.model_path):
            raise FileNotFoundError(
                f"Trained model artifact not found at "
                f"'{self.model_path}'. "
                "Run the training and evaluation process first."
            )

        self._pipeline = joblib.load(self.model_path)

    def _validate_features(self, features: dict) -> dict:
        """Validate and convert prediction input features."""

        if not isinstance(features, dict):
            raise TypeError(
                "Features must be provided as a dictionary."
            )

        missing_features = [
            feature
            for feature in REQUIRED_FEATURES
            if feature not in features
        ]

        if missing_features:
            raise ValueError(
                f"Missing required features: {missing_features}"
            )

        extra_features = [
            feature
            for feature in features
            if feature not in REQUIRED_FEATURES
        ]

        if extra_features:
            raise ValueError(
                f"Unexpected features provided: {extra_features}"
            )

        validated = {}

        for feature in REQUIRED_FEATURES:

            try:
                value = float(features[feature])

            except (TypeError, ValueError):
                raise ValueError(
                    f"{feature} must be a valid number."
                )

            if not math.isfinite(value):
                raise ValueError(
                    f"{feature} must be a finite number."
                )

            validated[feature] = value

        # Previous CGPA validation.
        if not 0 <= validated["Previous_CGPA"] <= 10:
            raise ValueError(
                "Previous_CGPA must be between 0 and 10."
            )

        # Backlog validation.
        backlog = validated["Backlog_Count"]

        if backlog < 0 or not backlog.is_integer():
            raise ValueError(
                "Backlog_Count must be a non-negative whole number."
            )

        # Attendance validation.
        if not 0 <= validated["Attendance_Percentage"] <= 100:
            raise ValueError(
                "Attendance_Percentage must be between 0 and 100."
            )

        # CIE validation.
        if not 0 <= validated["Total_CIE_Marks"] <= 50:
            raise ValueError(
                "Total_CIE_Marks must be between 0 and 50."
            )

        # Credit validation for the current synthetic dataset.
        credits = validated["Subject_Credits"]

        if not 1 <= credits <= 4:
            raise ValueError(
                "Subject_Credits must be between 1 and 4 "
                "for the current trained dataset."
            )

        return validated

    def predict_single(self, features: dict) -> float:
        """Predict SEE marks for one student-subject record."""

        validated_features = self._validate_features(features)

        if self._pipeline is None:
            self.load()

        input_df = pd.DataFrame(
            [validated_features],
            columns=REQUIRED_FEATURES,
        )

        prediction = float(
            self._pipeline.predict(input_df)[0]
        )

        # SEE marks cannot be below 0 or above 50.
        prediction = max(
            0.0,
            min(50.0, prediction),
        )

        return round(prediction, 2)