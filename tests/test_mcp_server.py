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
    mcp_server.record_execution_actual(
        "demo", "api", 2.5, "commit:abc123", "verified", forecast["forecast_id"]
    )
    after = mcp_server.compare_forecast_actual("demo")
    assert after["tasks"][0]["variance_hours"] == 0.5
    assert after["tasks"][0]["evidence_records"] == 1
    report = mcp_server.calibration_report("demo")
    assert report["sample_count"] == 1
    assert report["evidence_backed_samples"] == 1


def test_rejects_bad_actuals():
    with pytest.raises(ValueError):
        mcp_server.record_execution_actual("demo", "api", float("nan"))


def test_project_lifecycle_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "lifecycle"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    forecast = mcp_server.estimate_project("demo", json.dumps(tasks))
    mcp_server.record_execution_actual(
        "demo", "api", 2.5, "commit:abc", "verified", forecast["forecast_id"]
    )
    exported = mcp_server.export_project_history("demo")
    assert len(exported["forecasts"]) == 1
    with pytest.raises(ValueError, match="confirm=true"):
        mcp_server.delete_project_history("demo")
    imported = mcp_server.import_project_history("restored", json.dumps(exported))
    assert imported == {"forecasts_imported": 1, "actuals_imported": 1,
                        "agent_runs_imported": 0, "agent_events_imported": 0}
    preview = mcp_server.manage_project_retention("restored", 30)
    assert preview["dry_run"] is True
    assert preview["forecasts_eligible"] == 0
    deleted = mcp_server.delete_project_history("restored", confirm=True)
    assert deleted == {"forecasts_deleted": 1, "actuals_deleted": 1,
                       "agent_runs_deleted": 0}


def test_retention_rejects_invalid_days():
    with pytest.raises(ValueError, match="between 1 and 36500"):
        mcp_server.manage_project_retention("demo", 0)


def test_schedule_project_persists_dependency_forecast(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "schedule"))
    tasks = [
        {"name": "deploy", "optimistic_hours": 1, "likely_hours": 1,
         "pessimistic_hours": 1, "dependencies": ["api"]},
        {"name": "api", "optimistic_hours": 2, "likely_hours": 2,
         "pessimistic_hours": 2},
    ]
    result = mcp_server.schedule_project("release", json.dumps(tasks))
    assert result["schedule"]["critical_path"] == ["api", "deploy"]
    assert result["schedule"]["expected_critical_path_hours"] == 3
    saved = mcp_server.compare_forecast_actual("release")
    assert saved["found"] is True
    assert saved["forecast_task_count"] == 2
