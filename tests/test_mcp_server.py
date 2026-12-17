import importlib
import json

import pytest

pytest.importorskip("mcp")
mcp_server = importlib.import_module("timez.mcp_server")


def test_estimate_and_compare(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "db"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    forecast = mcp_server.estimate_project("demo", json.dumps(tasks))
    assert forecast["estimate"]["expected_hours"] == 2
    before = mcp_server.compare_forecast_actual("demo")
    assert before["actual_task_count"] == 0
    mcp_server.record_execution_actual("demo", "api", 2.5, "commit:abc123")
    after = mcp_server.compare_forecast_actual("demo")
    assert after["tasks"][0]["variance_hours"] == 0.5
    report = mcp_server.calibration_report("demo")
    assert report["sample_count"] == 1
    assert report["evidence_backed_samples"] == 1


def test_rejects_bad_actuals():
    with pytest.raises(ValueError):
        mcp_server.record_execution_actual("demo", "api", float("nan"))
