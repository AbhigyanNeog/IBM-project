"""
Anomaly Score Calibration Framework for NEXORA Module 3.

Provides calibration strategies to convert raw ranking anomaly scores
from neural temporal models into statistically interpretable confidence
or tiered operational alert levels.

Supported Methods:
  1. Platt / Sigmoid Calibration (Logistic regression on validation logits)
  2. Isotonic Calibration (Non-parametric piecewise constant regression)
  3. Threshold Alert Tiers (Nominal, Elevated Attention, High Anomaly)

Safety Guardrail:
  In accordance with system policy, calibration parameters MUST ONLY be fitted
  on an independent, non-leaking real validation dataset. Until fitted on real data,
  all model outputs remain strictly labeled as 'ANOMALY SCORE' and MUST NEVER be
  displayed or used as a calibrated probability or confirmed crime/threat.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger("calibration")


@dataclass
class CalibrationResult:
    raw_score: float
    calibrated_value: float
    output_type: str  # "ANOMALY_SCORE" or "CALIBRATED_PROBABILITY"
    alert_tier: str   # "NOMINAL", "ELEVATED_ATTENTION", "HIGH_ANOMALY"
    is_calibrated: bool
    calibrator_method: str
    provenance_dataset: str
    disclaimer: str = "AI-detected anomaly score. Not a confirmed crime or threat."

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_score": round(self.raw_score, 4),
            "calibrated_value": round(self.calibrated_value, 4),
            "output_type": self.output_type,
            "alert_tier": self.alert_tier,
            "is_calibrated": self.is_calibrated,
            "calibrator_method": self.calibrator_method,
            "provenance_dataset": self.provenance_dataset,
            "disclaimer": self.disclaimer,
        }


class BaseCalibrator(ABC):
    """Abstract base class for anomaly score calibration."""

    @abstractmethod
    def fit(self, val_scores: np.ndarray, val_labels: np.ndarray, dataset_name: str) -> None:
        """Fits calibration parameters on a real held-out validation set."""
        pass

    @abstractmethod
    def calibrate(self, raw_score: float) -> CalibrationResult:
        """Maps a raw score to a calibrated result."""
        pass


class ThresholdAlertTier:
    """
    Rule-based operational alert categorization.
    Provides discrete operational tiers even when continuous probability calibration
    is not yet supported or during cold-start.
    """

    def __init__(self, tier_low: float = 0.40, tier_high: float = 0.75):
        self.tier_low = tier_low
        self.tier_high = tier_high

    def classify_tier(self, score: float) -> str:
        if score < self.tier_low:
            return "NOMINAL"
        elif score < self.tier_high:
            return "ELEVATED_ATTENTION"
        else:
            return "HIGH_ANOMALY"


class PlattCalibrator(BaseCalibrator):
    """
    Platt / Sigmoid Calibration.
    Fits a univariate logistic sigmoid: P(Y=1 | s) = 1 / (1 + exp(A * s + B))
    where A and B are learned by minimizing negative log-likelihood on real validation data.
    """

    def __init__(self, alert_tier: Optional[ThresholdAlertTier] = None):
        self.alert_tier = alert_tier or ThresholdAlertTier()
        self.a: Optional[float] = None
        self.b: Optional[float] = None
        self.is_fitted: bool = False
        self.dataset_name: str = "UNFITTED_UNPROVENANCED"

    def fit(self, val_scores: np.ndarray, val_labels: np.ndarray, dataset_name: str) -> None:
        """
        Fits logistic regression parameters on validation set using Newton's method or scikit-learn.
        """
        if "synthetic" in dataset_name.lower():
            logger.warning(
                "Refusing to fit PlattCalibrator on synthetic data! "
                "Calibration parameters fitted on synthetic data produce dangerously overconfident probabilities."
            )
            return

        scores = np.asarray(val_scores, dtype=np.float64)
        labels = np.asarray(val_labels, dtype=np.float64)

        if len(scores) < 20 or len(np.unique(labels)) < 2:
            logger.warning("Insufficient samples or single class in validation set. Skipping fit.")
            return

        from sklearn.linear_model import LogisticRegression
        lr = LogisticRegression(solver="lbfgs")
        lr.fit(scores.reshape(-1, 1), labels)

        self.a = float(lr.coef_[0, 0])
        self.b = float(lr.intercept_[0])
        self.is_fitted = True
        self.dataset_name = dataset_name
        logger.info("PlattCalibrator fitted successfully on %s (A=%.4f, B=%.4f)", dataset_name, self.a, self.b)

    def calibrate(self, raw_score: float) -> CalibrationResult:
        s = float(np.clip(raw_score, 0.0, 1.0))
        tier = self.alert_tier.classify_tier(s)

        if not self.is_fitted or self.a is None or self.b is None:
            # Uncalibrated fallback: preserve raw score, label as ANOMALY_SCORE
            return CalibrationResult(
                raw_score=s,
                calibrated_value=s,
                output_type="ANOMALY_SCORE",
                alert_tier=tier,
                is_calibrated=False,
                calibrator_method="RAW_UNFITTED",
                provenance_dataset=self.dataset_name,
            )

        # Calibrated logistic probability
        prob = float(1.0 / (1.0 + np.exp(-(self.a * s + self.b))))
        prob = float(np.clip(prob, 0.01, 0.99))

        return CalibrationResult(
            raw_score=s,
            calibrated_value=prob,
            output_type="CALIBRATED_PROBABILITY",
            alert_tier=tier,
            is_calibrated=True,
            calibrator_method="PLATT_SIGMOID",
            provenance_dataset=self.dataset_name,
        )


class IsotonicCalibrator(BaseCalibrator):
    """
    Non-parametric isotonic regression calibrator.
    Fits a monotonic non-decreasing step function.
    Requires at least 100+ real validation samples to avoid overfitting step boundaries.
    """

    def __init__(self, alert_tier: Optional[ThresholdAlertTier] = None):
        self.alert_tier = alert_tier or ThresholdAlertTier()
        self._regressor = None
        self.is_fitted: bool = False
        self.dataset_name: str = "UNFITTED_UNPROVENANCED"

    def fit(self, val_scores: np.ndarray, val_labels: np.ndarray, dataset_name: str) -> None:
        if "synthetic" in dataset_name.lower():
            logger.warning("Refusing to fit IsotonicCalibrator on synthetic data.")
            return

        scores = np.asarray(val_scores, dtype=np.float64)
        labels = np.asarray(val_labels, dtype=np.float64)

        if len(scores) < 50:
            logger.warning("Isotonic regression requires at least 50 real validation samples.")
            return

        from sklearn.isotonic import IsotonicRegression
        ir = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99)
        ir.fit(scores, labels)
        self._regressor = ir
        self.is_fitted = True
        self.dataset_name = dataset_name
        logger.info("IsotonicCalibrator fitted successfully on %s", dataset_name)

    def calibrate(self, raw_score: float) -> CalibrationResult:
        s = float(np.clip(raw_score, 0.0, 1.0))
        tier = self.alert_tier.classify_tier(s)

        if not self.is_fitted or self._regressor is None:
            return CalibrationResult(
                raw_score=s,
                calibrated_value=s,
                output_type="ANOMALY_SCORE",
                alert_tier=tier,
                is_calibrated=False,
                calibrator_method="RAW_UNFITTED",
                provenance_dataset=self.dataset_name,
            )

        calibrated = float(self._regressor.predict([s])[0])
        return CalibrationResult(
            raw_score=s,
            calibrated_value=calibrated,
            output_type="CALIBRATED_PROBABILITY",
            alert_tier=tier,
            is_calibrated=True,
            calibrator_method="ISOTONIC_REGRESSION",
            provenance_dataset=self.dataset_name,
        )

