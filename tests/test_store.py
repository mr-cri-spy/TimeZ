import json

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
