"""Transparent, sample-aware calibration metrics; no model fitting is performed."""
from __future__ import annotations

from math import ceil
from statistics import mean
from typing import Any


def evaluate_calibration(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate linked forecast/actual pairs and metadata completeness."""
    if not samples:
        return {
            "sample_count": 0,
            "percentage_error_sample_count": 0,
            "message": "No forecast-linked actuals are available yet.",
            "calibration_curve": [],
        }

    percentage_errors = [
        (sample["actual_hours"] - sample["forecast_hours"]) / sample["forecast_hours"]
        for sample in samples if sample["forecast_hours"] > 0
    ]
    covered = [
        sample["interval_low_hours"] <= sample["actual_hours"]
        <= sample["interval_high_hours"] for sample in samples
    ]
    completeness = [
        0.4
        + (0.4 if sample["evidence_ref_count"] > 0 else 0.0)
        + (0.2 if sample["notes_count"] > 0 else 0.0)
        for sample in samples
    ]

    curve: list[dict[str, Any]] = []
    if len(samples) >= 8:
        ordered = sorted(samples, key=lambda sample: sample["forecast_hours"])
        for bucket in range(4):
            group = [
                sample for index, sample in enumerate(ordered)
                if min(3, index * 4 // len(ordered)) == bucket
            ]
            if not group:
                continue
            predicted = mean(sample["forecast_hours"] for sample in group)
            actual = mean(sample["actual_hours"] for sample in group)
            curve.append({
                "bucket": bucket + 1,
                "sample_count": len(group),
                "mean_forecast_hours": round(predicted, 2),
                "mean_actual_hours": round(actual, 2),
                "actual_to_forecast_ratio": (
                    round(actual / predicted, 4) if predicted > 0 else None
                ),
            })

    result: dict[str, Any] = {
        "sample_count": len(samples),
        "percentage_error_sample_count": len(percentage_errors),
        "interval_coverage_90": round(mean(covered), 4),
        "evidence_completeness_score": round(mean(completeness), 4),
        "evidence_backed_samples": sum(
            sample["evidence_ref_count"] > 0 for sample in samples
        ),
        "notes_backed_samples": sum(sample["notes_count"] > 0 for sample in samples),
        "calibration_curve": curve,
        "calibration_curve_status": (
            "exploratory" if len(samples) >= 8 else "insufficient-samples"
        ),
        "warning": (
            "Descriptive evaluation only. Metadata completeness does not verify evidence "
            "truth. Small or non-comparable samples must not be used to retrain or retune "
            "the estimator."
        ),
    }
    if percentage_errors:
        result["mean_absolute_percentage_error"] = round(
            mean(abs(error) for error in percentage_errors), 4
        )
        result["mean_signed_percentage_error"] = round(mean(percentage_errors), 4)
    else:
        result["mean_absolute_percentage_error"] = None
        result["mean_signed_percentage_error"] = None
    return result
