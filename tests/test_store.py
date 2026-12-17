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
