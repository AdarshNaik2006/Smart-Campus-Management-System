"""Integration-ready predictor module for future Smart Campus integration.

NOTE: This module is intentionally NOT wired into live student/faculty dashboards
until the trained model is validated on engineering-college data and approved.
"""

import os
import joblib
import pandas as pd

from ml_experiments.train_models import OUTPUT_DIR


class AcademicPerformancePredictor:
    """Loads an approved sklearn Pipeline artifact for G3 grade prediction."""

    def __init__(self, model_path: str = None):
        self.model_path = model_path or os.path.join(OUTPUT_DIR, "best_model_without_g1_g2.joblib")
        self._pipeline = None

    def load(self) -> None:
        if not os.path.isfile(self.model_path):
            raise FileNotFoundError(
                f"Trained model artifact not found at '{self.model_path}'. Train and evaluate models first."
            )
        self._pipeline = joblib.load(self.model_path)

    def predict_single(self, features: dict) -> float:
        if self._pipeline is None:
            self.load()
        df = pd.DataFrame([features])
        pred = float(self._pipeline.predict(df)[0])
        return round(max(0.0, min(20.0, pred)), 2)
