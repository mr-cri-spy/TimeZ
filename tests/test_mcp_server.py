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


def test_agent_coordination_mcp_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "agents"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    forecast = mcp_server.estimate_project("demo", json.dumps(tasks))
    first = mcp_server.claim_agent_task(
        "demo", forecast["forecast_id"], "api", "agent-alpha", 10
    )
    assert first["claimed"] is True
    blocked = mcp_server.claim_agent_task(
        "demo", forecast["forecast_id"], "api", "agent-beta", 10
    )
    assert blocked["claimed"] is False
    mcp_server.record_agent_event(
        first["run_id"], "progress", json.dumps({"step": "implementation"})
    )
    assert mcp_server.renew_agent_task_claim(first["run_id"], 20)["renewed"] is True
    mcp_server.finish_agent_run(first["run_id"], "completed", "Implementation done")
    trace = mcp_server.get_agent_run_trace(first["run_id"])
    assert trace["found"] is True
    assert trace["status"] == "completed"
    assert len(trace["events"]) == 4
    assert len(mcp_server.list_agent_runs("demo")) == 1


def test_agent_event_rejects_unsupported_type(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "event-validation"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    forecast = mcp_server.estimate_project("demo", json.dumps(tasks))
    run = mcp_server.claim_agent_task(
        "demo", forecast["forecast_id"], "api", "agent", 10
    )
    with pytest.raises(ValueError, match="Unsupported"):
        mcp_server.record_agent_event(run["run_id"], "shell", "{}")


@pytest.mark.parametrize("goal", ["Add export", "Add export "])
def test_decompose_schedule_and_read_saved_forecast(tmp_path, monkeypatch, goal):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path))
    tasks = mcp_server.decompose_task(goal, 1, 2, 3)["tasks"]
    fid = mcp_server.schedule_project("demo", json.dumps(tasks))["forecast_id"]
    expected = [item["name"] for item in tasks]
    assert all(name.endswith("Add export") for name in expected)
    run = mcp_server.claim_agent_task("demo", fid, expected[0], "agent")
    assert run["claimed"]
    mcp_server.finish_agent_run(run["run_id"], "completed")
    plan = mcp_server.execution_plan("demo", fid, 10, "USD")
    assert [item["task"] for item in plan["tasks"]] == expected
    dashboard = mcp_server.execution_dashboard(
        "demo", fid, ["agent"], 10, "USD", "2099-01-01T00:00:00+00:00"
    )
    assert dashboard["plan"]["tasks"] == plan["tasks"]


@pytest.mark.parametrize("name", ["api ", "x" * 121])
def test_legacy_task_names_are_read_without_renaming(tmp_path, monkeypatch, name):
    from timez import store

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path))
    tasks = [dict(name=name, optimistic_hours=1, likely_hours=2, pessimistic_hours=3),
             dict(name="dependent", optimistic_hours=0, likely_hours=0,
                  pessimistic_hours=0, dependencies=[name])]
    with pytest.raises(ValueError, match="1-120 printable"):
        mcp_server.schedule_project("demo", json.dumps(tasks))
    tasks[0]["name"] = "x" * 120
    mcp_server.schedule_project("boundary", json.dumps([tasks[0]]))
    tasks[0]["name"] = name
    fid = store.save_forecast("legacy", tasks, {})
    run = mcp_server.claim_agent_task("legacy", fid, name, "agent")["run_id"]
    store.finish_agent_run(run, "completed")
    result = mcp_server.execution_dashboard(
        "legacy", fid, ["agent"], 10, "USD", "2099-01-01T00:00:00+00:00"
    )
    assert result["plan"]["tasks"][0] == {
        "task": name, "status": "completed", "remaining_hours": 0
    }
    assert store.get_forecast("legacy", fid)["tasks"] == tasks


def test_mcp_claim_preserves_distinct_legacy_task_keys(tmp_path, monkeypatch):
    from timez import store

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path))
    names = ["api", "api ", "x" * 121]
    tasks = [dict(name=name, optimistic_hours=1, likely_hours=2, pessimistic_hours=3)
             for name in names]
    fid = store.save_forecast("legacy", tasks, {})
    trailing = mcp_server.claim_agent_task("legacy", fid, "api ", "agent-a")
    assert trailing["claimed"] and trailing["task_name"] == "api "
    normal = mcp_server.claim_agent_task("legacy", fid, "api", "agent-b")
    assert normal["claimed"] and normal["task_name"] == "api"
    long_name = mcp_server.claim_agent_task("legacy", fid, names[2], "agent-c")
    assert long_name["claimed"] and long_name["task_name"] == names[2]
    assert len({trailing["run_id"], normal["run_id"], long_name["run_id"]}) == 3
    duplicate = mcp_server.claim_agent_task("legacy", fid, "api ", "agent-d")
    assert not duplicate["claimed"] and duplicate["run_id"] == trailing["run_id"]
    assert {run["run_id"]: run["task_name"] for run in store.list_agent_runs("legacy")} == {
        trailing["run_id"]: "api ", normal["run_id"]: "api", long_name["run_id"]: names[2]
    }
    for missing in (" api", "api  ", "unknown", ""):
        with pytest.raises(ValueError):
            mcp_server.claim_agent_task("legacy", fid, missing, "agent")
    for invalid in (tasks[1], tasks[2]):
        with pytest.raises(ValueError, match="1-120 printable"):
            mcp_server.schedule_project("new", json.dumps([invalid]))


def test_linked_actuals_keep_exact_saved_task_names(tmp_path, monkeypatch):
    from timez import store

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path))
    names = ["api", "api ", "x" * 121]
    tasks = [dict(name=name, optimistic_hours=1, likely_hours=2, pessimistic_hours=3)
             for name in names]
    fid = store.save_forecast("legacy", tasks, {})
    second = store.save_forecast("legacy", tasks, {})
    for name, hours in zip(names, (1, 4, 5)):
        result = mcp_server.record_execution_actual(
            "legacy", name, hours, evidence_ref="test", forecast_id=fid
        )
        assert result["task_name"] == name
    compared = mcp_server.compare_forecast_actual("legacy", fid)
    assert {row["task_name"]: row["actual_hours"] for row in compared["tasks"]} == {
        "api": 1, "api ": 4, names[2]: 5
    }
    assert mcp_server.compare_forecast_actual("legacy", second)["actual_task_count"] == 0
    for unknown in (" api", "api  ", "unknown", ""):
        with pytest.raises(ValueError, match="task_name must exist"):
            mcp_server.record_execution_actual("legacy", unknown, 100, forecast_id=fid)
    with pytest.raises(ValueError, match="forecast_id must identify"):
        mcp_server.record_execution_actual("other", "api", 100, forecast_id=fid)
    assert len(store.project_history("legacy")["actuals"]) == 3
    unlinked = mcp_server.record_execution_actual("legacy", " api ", 7)
    assert unlinked["task_name"] == "api" and unlinked["forecast_id"] is None
    assert mcp_server.compare_forecast_actual("legacy", fid)["tasks"] == compared["tasks"]
