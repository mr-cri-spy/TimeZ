from datetime import datetime, timedelta, timezone

import pytest

from timez import store


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "private"))
    tasks = [{"name": "api", "optimistic_hours": 1, "likely_hours": 2,
              "pessimistic_hours": 3, "risk": 0, "uncertainty": 0, "dependencies": []}]
    store.save_forecast("demo", tasks, {"expected_hours": 2})
    store.record_actual("demo", "api", 2.5, "commit:abc", "verified")


def test_forecast_and_actual_round_trip(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    loaded = store.latest_forecast("demo")
    assert loaded["estimate"] == {"expected_hours": 2}
    rows = store.actuals_for_project("demo")
    assert rows[0]["actual_hours"] == 2.5
    assert rows[0]["evidenced_records"] == 1


def test_schema_migration_preserves_v1_records(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_DATA_DIR", str(tmp_path / "legacy"))
    db_dir = tmp_path / "legacy"
    db_dir.mkdir()
    import sqlite3
    con = sqlite3.connect(db_dir / "timez.sqlite3")
    con.executescript("""
        CREATE TABLE forecasts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL,
            tasks_json TEXT NOT NULL, estimate_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE actuals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL,
            task_name TEXT NOT NULL, actual_hours REAL NOT NULL,
            evidence_ref TEXT, notes TEXT, recorded_at TEXT NOT NULL
        );
        INSERT INTO forecasts(project_id,tasks_json,estimate_json,created_at)
        VALUES('legacy','[]','{}','2026-01-01T00:00:00+00:00');
        PRAGMA user_version = 1;
    """)
    con.close()
    store.initialize()
    assert store.latest_forecast("legacy")["estimate"] == {}
    with store._connect() as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == 4
        assert migrated.execute(
            "SELECT project_id FROM projects WHERE project_id='legacy'"
        ).fetchone()[0] == "legacy"
        columns = {row[1] for row in migrated.execute("PRAGMA table_info(actuals)")}
        assert "forecast_id" in columns


def test_export_import_is_atomic_and_protects_existing_records(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    exported = store.project_history("demo")
    assert exported["format"] == "timez-project-history"
    assert len(exported["forecasts"]) == 1
    assert len(exported["actuals"]) == 1
    with pytest.raises(ValueError, match="already has records"):
        store.import_project_history("demo", exported)
    counts = store.import_project_history("restored", exported)
    assert counts == {"forecasts_imported": 1, "actuals_imported": 1,
                      "agent_runs_imported": 0, "agent_events_imported": 0}
    assert store.latest_forecast("restored")["tasks"] == exported["forecasts"][0]["tasks"]
    assert store.actuals_for_project("restored")[0]["actual_hours"] == 2.5


def test_import_replace_and_invalid_payload(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    exported = store.project_history("demo")
    store.save_forecast("restore", [], {"expected_hours": 9})
    with pytest.raises(ValueError, match="already has records"):
        store.import_project_history("restore", exported)
    counts = store.import_project_history("restore", exported, replace_existing=True)
    assert counts["forecasts_imported"] == 1
    assert store.latest_forecast("restore")["estimate"] == {"expected_hours": 2}
    with pytest.raises(ValueError, match="Unsupported"):
        store.import_project_history("bad", {"format": "unknown"})


def test_delete_project_history_removes_all_records(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    result = store.delete_project_history("demo")
    assert result == {"forecasts_deleted": 1, "actuals_deleted": 1, "agent_runs_deleted": 0}
    assert store.project_history("demo")["forecasts"] == []
    assert store.project_history("demo")["actuals"] == []


def test_retention_preview_then_cleanup(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    with store._connect() as con:
        con.execute("UPDATE forecasts SET created_at=? WHERE project_id='demo'", (old,))
        con.execute("UPDATE actuals SET recorded_at=? WHERE project_id='demo'", (old,))
    preview = store.retention_preview("demo", 30)
    assert preview["forecasts_eligible"] == 1
    assert preview["actuals_eligible"] == 1
    assert len(store.project_history("demo")["forecasts"]) == 1
    deleted = store.retention_cleanup("demo", 30)
    assert deleted == {"forecasts_deleted": 1, "actuals_deleted": 1, "agent_runs_deleted": 0}
    assert store.project_history("demo")["forecasts"] == []


def test_list_projects_returns_counts_without_notes(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    projects = store.list_projects()
    assert len(projects) == 1
    assert projects[0]["project_id"] == "demo"
    assert projects[0]["forecast_count"] == 1
    assert projects[0]["actual_count"] == 1
    assert projects[0]["agent_run_count"] == 0
    assert "notes" not in projects[0]
