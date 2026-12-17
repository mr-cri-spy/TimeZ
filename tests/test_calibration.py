import json
from pathlib import Path

from timez.calibration import evaluate_calibration

ROOT = Path(__file__).resolve().parents[1]


def test_synthetic_benchmark_produces_four_calibration_bins():
    fixture = json.loads(
        (ROOT / "benchmarks" / "calibration_synthetic_v1.json").read_text(encoding="utf-8")
    )
    result = evaluate_calibration(fixture["samples"])
    assert result["sample_count"] == 8
    assert result["calibration_curve_status"] == "exploratory"
    assert len(result["calibration_curve"]) == 4
    assert sum(bucket["sample_count"] for bucket in result["calibration_curve"]) == 8
    assert result["evidence_backed_samples"] == 6
    assert result["interval_coverage_90"] == 0.75


def test_small_samples_do_not_claim_a_calibration_curve():
    result = evaluate_calibration([{
        "forecast_hours": 2, "actual_hours": 3,
        "interval_low_hours": 1, "interval_high_hours": 4,
        "evidence_ref_count": 0, "notes_count": 0,
    }])
    assert result["calibration_curve"] == []
    assert result["calibration_curve_status"] == "insufficient-samples"
    assert result["evidence_completeness_score"] == 0.4


def test_empty_calibration_is_explicit():
    result = evaluate_calibration([])
    assert result["sample_count"] == 0
    assert result["calibration_curve"] == []
