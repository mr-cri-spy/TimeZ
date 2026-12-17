from timez import store


def test_forecast_and_actual_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "private"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3, "risk": 0, "uncertainty": 0, "dependencies": []}]
    estimate = {"expected_hours": 2}
    forecast_id = store.save_forecast("demo", tasks, estimate)
    assert forecast_id == 1
    loaded = store.latest_forecast("demo")
    assert loaded["tasks"] == tasks
    assert loaded["estimate"] == estimate
    store.record_actual("demo", "api", 2.5, "https://example.test/pr/1", None)
    rows = store.actuals_for_project("demo")
    assert rows[0]["actual_hours"] == 2.5
    assert rows[0]["evidenced_records"] == 1


def test_actuals_are_bound_to_their_forecast_version(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "linked"))
    task = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
             "pessimistic_hours": 3}]
    first = store.save_forecast("demo", task, {"version": 1})
    second = store.save_forecast("demo", task, {"version": 2})
    store.record_actual("demo", "api", 2.5, "commit:first", "verified", first)
    store.record_actual("demo", "api", 3.5, "commit:second", "verified", second)
    first_samples = store.calibration_samples("demo")
    assert [sample["actual_hours"] for sample in first_samples] == [2.5, 3.5]
    assert [sample["forecast_id"] for sample in first_samples] == [first, second]
    assert store.actuals_for_forecast("demo", first)[0]["actual_hours"] == 2.5


def test_import_remaps_forecast_links(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "import-linked"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    source_id = store.save_forecast("source", tasks, {"expected_hours": 2})
    store.record_actual("source", "api", 2.5, "commit:abc", "reviewed", source_id)
    exported = store.project_history("source")
    store.import_project_history("restored", exported)
    restored = store.latest_forecast("restored")
    samples = store.calibration_samples("restored")
    assert samples[0]["forecast_id"] == restored["id"]
    assert samples[0]["actual_hours"] == 2.5


def test_retention_removes_actuals_linked_to_expired_forecast(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "retention-linked"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    forecast_id = store.save_forecast("demo", tasks, {"expected_hours": 2})
    store.record_actual("demo", "api", 2.5, "commit:abc", "verified", forecast_id)
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    with store._connect() as con:
        con.execute("UPDATE forecasts SET created_at=? WHERE id=?", (old, forecast_id))
    preview = store.retention_preview("demo", 30)
    assert preview["forecasts_eligible"] == 1
    assert preview["actuals_eligible"] == 1
    deleted = store.retention_cleanup("demo", 30)
    assert deleted == {"forecasts_deleted": 1, "actuals_deleted": 1, "agent_runs_deleted": 0}
    assert store.project_history("demo")["actuals"] == []


def _forecast_for_claim(project_id):
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3}]
    return store.save_forecast(project_id, tasks, {"expected_hours": 2})


def test_task_claim_is_exclusive_and_traceable(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "claims"))
    forecast_id = _forecast_for_claim("demo")
    first = store.claim_agent_task("demo", forecast_id, "api", "agent-alpha", 15)
    assert first["claimed"] is True
    second = store.claim_agent_task("demo", forecast_id, "api", "agent-beta", 15)
    assert second["claimed"] is False
    assert second["run_id"] == first["run_id"]
    store.record_agent_event(first["run_id"], "progress", {"percent": 50})
    renewed = store.renew_agent_task_claim(first["run_id"], 30)
    assert renewed["renewed"] is True
    finished = store.finish_agent_run(first["run_id"], "completed", "API task done")
    assert finished["status"] == "completed"
    trace = store.get_agent_run_trace(first["run_id"])
    assert trace["status"] == "completed"
    assert [event["event_type"] for event in trace["events"]] == [
        "task_claimed", "progress", "lease_renewed", "run_finished"
    ]
    third = store.claim_agent_task("demo", forecast_id, "api", "agent-beta", 15)
    assert third["claimed"] is True
    assert third["run_id"] != first["run_id"]


def test_expired_claim_is_reclaimed_and_old_run_interrupted(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "expired"))
    forecast_id = _forecast_for_claim("demo")
    first = store.claim_agent_task("demo", forecast_id, "api", "agent-one", 15)
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with store._connect() as con:
        con.execute(
            "UPDATE task_claims SET lease_until=? WHERE run_id=?",
            (expired, first["run_id"]),
        )
    second = store.claim_agent_task("demo", forecast_id, "api", "agent-two", 15)
    assert second["claimed"] is True
    assert store.get_agent_run_trace(first["run_id"])["status"] == "interrupted"
    assert store.get_agent_run_trace(second["run_id"])["status"] == "running"


def test_agent_traces_survive_project_export_import(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "trace-export"))
    forecast_id = _forecast_for_claim("source")
    claim = store.claim_agent_task("source", forecast_id, "api", "agent-one", 15)
    store.record_agent_event(claim["run_id"], "decision", {"choice": "cache"})
    store.finish_agent_run(claim["run_id"], "completed", "Finished")
    exported = store.project_history("source")
    assert len(exported["agent_runs"]) == 1
    assert len(exported["agent_events"]) == 3
    counts = store.import_project_history("restored", exported)
    assert counts["agent_runs_imported"] == 1
    assert counts["agent_events_imported"] == 3
    restored_run = store.list_agent_runs("restored")[0]
    trace = store.get_agent_run_trace(restored_run["run_id"])
    assert trace["status"] == "completed"
    assert trace["events"][-1]["event_type"] == "run_finished"
    assert store.project_history("restored")["agent_runs"][0]["source_run_id"] == (
        restored_run["run_id"]
    )


def test_active_agent_run_imports_as_interrupted_without_lease(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "active-export"))
    forecast_id = _forecast_for_claim("source")
    claim = store.claim_agent_task("source", forecast_id, "api", "agent-active", 15)
    exported = store.project_history("source")
    store.import_project_history("restored", exported)
    imported_run = store.list_agent_runs("restored")[0]
    assert imported_run["status"] == "interrupted"
    with store._connect() as con:
        assert con.execute(
            "SELECT COUNT(*) FROM task_claims WHERE project_id='restored'"
        ).fetchone()[0] == 0


def test_project_deletion_removes_agent_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "delete-runs"))
    forecast_id = _forecast_for_claim("demo")
    store.claim_agent_task("demo", forecast_id, "api", "agent", 15)
    deleted = store.delete_project_history("demo")
    assert deleted == {
        "forecasts_deleted": 1, "actuals_deleted": 0, "agent_runs_deleted": 1
    }
    assert store.list_agent_runs("demo") == []


def test_retention_removes_agent_runs_for_expired_forecast(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "retention-runs"))
    forecast_id = _forecast_for_claim("demo")
    claim = store.claim_agent_task("demo", forecast_id, "api", "agent", 15)
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    with store._connect() as con:
        con.execute("UPDATE forecasts SET created_at=? WHERE id=?", (old, forecast_id))
    preview = store.retention_preview("demo", 30)
    assert preview["agent_runs_eligible"] == 1
    deleted = store.retention_cleanup("demo", 30)
    assert deleted["agent_runs_deleted"] == 1
    assert store.get_agent_run_trace(claim["run_id"]) is None
