"""Local, opt-in SQLite storage with versioned schema and project data lifecycle controls."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from timez.estimator import Task, estimate
from timez.timing import measure, recommend

SCHEMA_VERSION = 4
EXPORT_VERSION = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_timestamp(value: str, label: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone offset")



def _validate_forecast_tasks(raw: Any) -> None:
    if not isinstance(raw, list) or not raw or len(raw) > 500:
        raise ValueError("Imported forecast tasks must contain 1-500 tasks")
    tasks: list[Task] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError("Imported task must have a string name")
        dependencies = item.get("dependencies", [])
        if (not isinstance(dependencies, list)
                or any(not isinstance(dep, str) for dep in dependencies)):
            raise ValueError("Imported task dependencies must be an array of strings")
        values: dict[str, float] = {}
        for field in (
            "optimistic_hours", "likely_hours", "pessimistic_hours", "risk", "uncertainty"
        ):
            default = 0 if field in ("risk", "uncertainty") else None
            value = item.get(field, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Imported task field {field} must be numeric")
            values[field] = float(value)
        task = Task(
            name=item["name"],
            optimistic_hours=values["optimistic_hours"],
            likely_hours=values["likely_hours"],
            pessimistic_hours=values["pessimistic_hours"],
            risk=values["risk"],
            uncertainty=values["uncertainty"],
            dependencies=tuple(dependencies),
        )
        task.validate()
        tasks.append(task)
    estimate(tasks)

def _retention_cutoff(older_than_days: int) -> str:
    if isinstance(older_than_days, bool) or not isinstance(older_than_days, int):
        raise ValueError("older_than_days must be an integer")
    if older_than_days < 1 or older_than_days > 36500:
        raise ValueError("older_than_days must be between 1 and 36500")
    return (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()


def _data_dir() -> Path:
    raw = os.environ.get("TIMEZ_DATA_DIR")
    path = Path(raw).expanduser() if raw else Path.home() / ".timez"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def _connect() -> sqlite3.Connection:
    db = _data_dir() / "timez.sqlite3"
    connection = sqlite3.connect(db, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        db.chmod(0o600)
    except OSError:
        pass
    return connection


def initialize() -> None:
    """Apply forward-only, idempotent schema migrations."""
    with _connect() as con:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database schema {version} is newer than supported {SCHEMA_VERSION}"
            )
        if version < 1:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS forecasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                tasks_json TEXT NOT NULL,
                estimate_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_forecasts_project
                ON forecasts(project_id, id DESC);
            CREATE TABLE IF NOT EXISTS actuals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                task_name TEXT NOT NULL,
                actual_hours REAL NOT NULL CHECK(actual_hours >= 0),
                evidence_ref TEXT,
                notes TEXT,
                recorded_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_actuals_project_task
                ON actuals(project_id, task_name);
            """)
            con.execute("PRAGMA user_version = 1")
            version = 1
        if version < 2:
            con.execute("""
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            con.execute("""
                INSERT OR IGNORE INTO projects(project_id, created_at, updated_at)
                SELECT project_id, MIN(event_time), MAX(event_time)
                FROM (
                    SELECT project_id, created_at AS event_time FROM forecasts
                    UNION ALL
                    SELECT project_id, recorded_at AS event_time FROM actuals
                )
                GROUP BY project_id
            """)
            con.execute("PRAGMA user_version = 2")
            version = 2
        if version < 3:
            con.execute(
                "ALTER TABLE actuals ADD COLUMN forecast_id INTEGER REFERENCES forecasts(id)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_actuals_forecast_task "
                "ON actuals(forecast_id, task_name)"
            )
            con.execute("PRAGMA user_version = 3")
            version = 3
        if version < 4:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS agent_runs (
                run_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                forecast_id INTEGER,
                task_name TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'running', 'completed', 'failed', 'cancelled', 'interrupted'
                )),
                started_at TEXT NOT NULL,
                finished_at TEXT,
                summary TEXT,
                FOREIGN KEY(forecast_id) REFERENCES forecasts(id)
            );
            CREATE INDEX IF NOT EXISTS idx_agent_runs_project
                ON agent_runs(project_id, started_at DESC);
            CREATE TABLE IF NOT EXISTS agent_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                FOREIGN KEY(run_id) REFERENCES agent_runs(run_id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_events_run
                ON agent_events(run_id, event_id);
            CREATE TABLE IF NOT EXISTS task_claims (
                project_id TEXT NOT NULL,
                forecast_id INTEGER NOT NULL,
                task_name TEXT NOT NULL,
                run_id TEXT NOT NULL UNIQUE,
                agent_name TEXT NOT NULL,
                claimed_at TEXT NOT NULL,
                lease_until TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'active', 'completed', 'released', 'expired'
                )),
                PRIMARY KEY(project_id, forecast_id, task_name),
                FOREIGN KEY(forecast_id) REFERENCES forecasts(id),
                FOREIGN KEY(run_id) REFERENCES agent_runs(run_id)
            );
            """)
            con.execute("PRAGMA user_version = 4")


def _touch_project(
    con: sqlite3.Connection, project_id: str, created_at: str, updated_at: str | None = None
) -> None:
    updated_at = updated_at or created_at
    con.execute("""
        INSERT INTO projects(project_id, created_at, updated_at) VALUES(?,?,?)
        ON CONFLICT(project_id) DO UPDATE SET updated_at=excluded.updated_at
    """, (project_id, created_at, updated_at))


def save_forecast(project_id: str, tasks: list[dict[str, Any]],
                  estimate: dict[str, Any]) -> int:
    initialize()
    timestamp = _now()
    with _connect() as con:
        cur = con.execute(
            "INSERT INTO forecasts(project_id,tasks_json,estimate_json,created_at) VALUES(?,?,?,?)",
            (project_id, json.dumps(tasks, allow_nan=False),
             json.dumps(estimate, allow_nan=False), timestamp),
        )
        _touch_project(con, project_id, timestamp)
        return int(cur.lastrowid)


def latest_forecast(project_id: str) -> dict[str, Any] | None:
    return get_forecast(project_id)


def get_forecast(project_id: str, forecast_id: int | None = None) -> dict[str, Any] | None:
    """Read one forecast in this project, defaulting to the latest revision."""
    initialize()
    with _connect() as con:
        if forecast_id is None:
            row = con.execute(
                "SELECT * FROM forecasts WHERE project_id=? ORDER BY id DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        else:
            row = con.execute(
                "SELECT * FROM forecasts WHERE project_id=? AND id=?",
                (project_id, forecast_id),
            ).fetchone()
    if row is None:
        return None
    return {"id": row["id"], "project_id": row["project_id"],
            "tasks": json.loads(row["tasks_json"]),
            "estimate": json.loads(row["estimate_json"]),
            "created_at": row["created_at"]}


def record_actual(project_id: str, task_name: str, actual_hours: float,
                  evidence_ref: str | None, notes: str | None,
                  forecast_id: int | None = None) -> int:
    initialize()
    timestamp = _now()
    with _connect() as con:
        if forecast_id is not None:
            owner = con.execute(
                "SELECT project_id FROM forecasts WHERE id=?", (forecast_id,)
            ).fetchone()
            if owner is None or owner["project_id"] != project_id:
                raise ValueError("forecast_id must identify a forecast in this project")
        cur = con.execute(
            """INSERT INTO actuals(
                   project_id, task_name, actual_hours, evidence_ref, notes, recorded_at,
                   forecast_id
               ) VALUES(?,?,?,?,?,?,?)""",
            (project_id, task_name, actual_hours, evidence_ref, notes, timestamp, forecast_id),
        )
        _touch_project(con, project_id, timestamp)
        return int(cur.lastrowid)


def actuals_for_project(project_id: str) -> list[dict[str, Any]]:
    initialize()
    with _connect() as con:
        rows = con.execute(
            """SELECT task_name, SUM(actual_hours) AS actual_hours,
                      COUNT(*) AS records, MAX(recorded_at) AS last_recorded,
                      SUM(CASE WHEN evidence_ref IS NOT NULL AND evidence_ref != ''
                               THEN 1 ELSE 0 END) AS evidenced_records
               FROM actuals WHERE project_id=? GROUP BY task_name ORDER BY task_name""",
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def actuals_for_forecast(project_id: str, forecast_id: int) -> list[dict[str, Any]]:
    initialize()
    with _connect() as con:
        rows = con.execute(
            """SELECT task_name, SUM(actual_hours) AS actual_hours,
                      COUNT(*) AS records,
                      SUM(CASE WHEN evidence_ref IS NOT NULL AND evidence_ref != ''
                               THEN 1 ELSE 0 END) AS evidence_ref_count,
                      SUM(CASE WHEN notes IS NOT NULL AND notes != ''
                               THEN 1 ELSE 0 END) AS notes_count
               FROM actuals
               WHERE project_id=? AND forecast_id=?
               GROUP BY task_name ORDER BY task_name""",
            (project_id, forecast_id),
        ).fetchall()
    return [dict(row) for row in rows]


def unlinked_actual_count(project_id: str) -> int:
    initialize()
    with _connect() as con:
        return int(con.execute(
            "SELECT COUNT(*) FROM actuals WHERE project_id=? AND forecast_id IS NULL",
            (project_id,),
        ).fetchone()[0])


def calibration_samples(project_id: str) -> list[dict[str, Any]]:
    """Return task-level forecast/actual pairs, never mixing unrelated forecasts."""
    initialize()
    with _connect() as con:
        forecasts = con.execute(
            "SELECT id, tasks_json FROM forecasts WHERE project_id=? ORDER BY id",
            (project_id,),
        ).fetchall()
        samples: list[dict[str, Any]] = []
        for forecast in forecasts:
            actual_rows = con.execute(
                """SELECT task_name, SUM(actual_hours) AS actual_hours,
                          SUM(CASE WHEN evidence_ref IS NOT NULL AND evidence_ref != ''
                                   THEN 1 ELSE 0 END) AS evidence_ref_count,
                          SUM(CASE WHEN notes IS NOT NULL AND notes != ''
                                   THEN 1 ELSE 0 END) AS notes_count
                   FROM actuals WHERE project_id=? AND forecast_id=?
                   GROUP BY task_name""",
                (project_id, forecast["id"]),
            ).fetchall()
            actuals = {row["task_name"]: dict(row) for row in actual_rows}
            for task in json.loads(forecast["tasks_json"]):
                actual = actuals.get(task["name"])
                if actual is None:
                    continue
                expected = (
                    task["optimistic_hours"] + 4 * task["likely_hours"]
                    + task["pessimistic_hours"]
                ) / 6
                deviation = (task["pessimistic_hours"] - task["optimistic_hours"]) / 6
                samples.append({
                    "forecast_id": forecast["id"],
                    "task_name": task["name"],
                    "forecast_hours": expected,
                    "actual_hours": actual["actual_hours"],
                    "interval_low_hours": max(0.0, expected - 1.645 * deviation),
                    "interval_high_hours": expected + 1.645 * deviation,
                    "evidence_ref_count": actual["evidence_ref_count"],
                    "notes_count": actual["notes_count"],
                })
    return samples


def project_history(project_id: str) -> dict[str, Any]:
    """Return all project records in a portable, versioned export envelope."""
    initialize()
    with _connect() as con:
        forecasts = con.execute(
            """SELECT id, tasks_json, estimate_json, created_at FROM forecasts
               WHERE project_id=? ORDER BY id""", (project_id,)
        ).fetchall()
        actuals = con.execute(
            """SELECT task_name, actual_hours, evidence_ref, notes, recorded_at, forecast_id
               FROM actuals WHERE project_id=? ORDER BY id""", (project_id,)
        ).fetchall()
        runs = con.execute(
            """SELECT run_id, forecast_id, task_name, agent_name, status,
                      started_at, finished_at, summary
               FROM agent_runs WHERE project_id=? ORDER BY started_at, run_id""",
            (project_id,),
        ).fetchall()
        events = con.execute(
            """SELECT e.run_id, e.event_type, e.payload_json, e.occurred_at
               FROM agent_events e JOIN agent_runs r ON r.run_id=e.run_id
               WHERE r.project_id=? ORDER BY e.event_id""",
            (project_id,),
        ).fetchall()
    return {
        "format": "timez-project-history",
        "export_version": EXPORT_VERSION,
        "project_id": project_id,
        "exported_at": _now(),
        "forecasts": [
            {"source_id": row["id"], "tasks": json.loads(row["tasks_json"]),
             "estimate": json.loads(row["estimate_json"]), "created_at": row["created_at"]}
            for row in forecasts
        ],
        "actuals": [dict(row) for row in actuals],
        "agent_runs": [
            {"source_run_id": row["run_id"], "forecast_id": row["forecast_id"],
             "task_name": row["task_name"], "agent_name": row["agent_name"],
             "status": row["status"], "started_at": row["started_at"],
             "finished_at": row["finished_at"], "summary": row["summary"]}
            for row in runs
        ],
        "agent_events": [
            {"source_run_id": row["run_id"], "event_type": row["event_type"],
             "payload": json.loads(row["payload_json"]), "occurred_at": row["occurred_at"]}
            for row in events
        ],
    }


def import_project_history(project_id: str, payload: dict[str, Any],
                           replace_existing: bool = False) -> dict[str, int]:
    """Validate and atomically import a project export; never silently overwrite."""
    initialize()
    if not isinstance(payload, dict) or payload.get("format") != "timez-project-history":
        raise ValueError("Unsupported TimeZ export format")
    export_version = payload.get("export_version")
    if export_version not in (1, 2, EXPORT_VERSION):
        raise ValueError("Unsupported export version")
    if not isinstance(payload.get("project_id"), str) or not payload["project_id"].strip():
        raise ValueError("Export project_id is required")
    _validate_timestamp(payload.get("exported_at"), "exported_at")
    forecasts = payload.get("forecasts")
    actuals = payload.get("actuals")
    agent_runs = payload.get("agent_runs", [])
    agent_events = payload.get("agent_events", [])
    if (not isinstance(forecasts, list) or not isinstance(actuals, list)
            or not isinstance(agent_runs, list) or not isinstance(agent_events, list)):
        raise ValueError("Export forecasts and actuals must be arrays")
    if (len(forecasts) > 10000 or len(actuals) > 100000
            or len(agent_runs) > 100000 or len(agent_events) > 1_000_000):
        raise ValueError("Export exceeds the supported record limits")
    for item in forecasts:
        if (not isinstance(item, dict) or not isinstance(item.get("tasks"), list)
                or not isinstance(item.get("estimate"), dict)
                or not isinstance(item.get("created_at"), str)):
            raise ValueError("Invalid forecast record in export")
        _validate_timestamp(item["created_at"], "forecast created_at")
        _validate_forecast_tasks(item["tasks"])
        json.dumps(item["tasks"], allow_nan=False)
        json.dumps(item["estimate"], allow_nan=False)
    for item in actuals:
        if not isinstance(item, dict) or not isinstance(item.get("task_name"), str):
            raise ValueError("Invalid actual record in export")
        hours = item.get("actual_hours")
        if (isinstance(hours, bool) or not isinstance(hours, (int, float))
                or not math.isfinite(hours) or hours < 0 or hours > 1_000_000):
            raise ValueError("Invalid actual_hours in export")
        if not isinstance(item.get("recorded_at"), str):
            raise ValueError("Invalid actual timestamp in export")
        _validate_timestamp(item["recorded_at"], "actual recorded_at")
        task_name = item["task_name"]
        if (not task_name or len(task_name) > 120
                or any(ord(char) < 32 for char in task_name)):
            raise ValueError("Invalid task_name in export")
        evidence_ref = item.get("evidence_ref")
        notes = item.get("notes")
        if evidence_ref is not None and (
                not isinstance(evidence_ref, str) or len(evidence_ref) > 500):
            raise ValueError("Invalid evidence_ref in export")
        if notes is not None and (not isinstance(notes, str) or len(notes) > 2000):
            raise ValueError("Invalid notes in export")

    with _connect() as con:
        existing = con.execute(
            """SELECT (SELECT COUNT(*) FROM forecasts WHERE project_id=?) +
                      (SELECT COUNT(*) FROM actuals WHERE project_id=?) +
                      (SELECT COUNT(*) FROM agent_runs WHERE project_id=?)""",
            (project_id, project_id, project_id),
        ).fetchone()[0]
        if existing and not replace_existing:
            raise ValueError(
                "Project already has records; set replace_existing=true to replace them"
            )
        if replace_existing:
            con.execute("DELETE FROM task_claims WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM agent_runs WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM actuals WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM forecasts WHERE project_id=?", (project_id,))
            con.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
        forecast_id_map: dict[int, int] = {}
        for item in forecasts:
            source_id = item.get("source_id")
            if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id < 1:
                raise ValueError("Each forecast requires a positive integer source_id")
            if source_id in forecast_id_map:
                raise ValueError("Duplicate forecast source_id in export")
            cur = con.execute(
                """INSERT INTO forecasts(project_id,tasks_json,estimate_json,created_at)
                   VALUES(?,?,?,?)""",
                (project_id, json.dumps(item["tasks"], allow_nan=False),
                 json.dumps(item["estimate"], allow_nan=False), item["created_at"]),
            )
            forecast_id_map[source_id] = int(cur.lastrowid)
        for item in actuals:
            source_forecast_id = item.get("forecast_id") if export_version >= 2 else None
            if source_forecast_id is not None and (
                    isinstance(source_forecast_id, bool)
                    or not isinstance(source_forecast_id, int)
                    or source_forecast_id not in forecast_id_map):
                raise ValueError("Actual references an invalid or missing forecast")
            con.execute(
                """INSERT INTO actuals(
                       project_id, task_name, actual_hours, evidence_ref, notes,
                       recorded_at, forecast_id
                   ) VALUES(?,?,?,?,?,?,?)""",
                (project_id, item["task_name"], float(item["actual_hours"]),
                 item.get("evidence_ref"), item.get("notes"), item["recorded_at"],
                 forecast_id_map.get(source_forecast_id)),
            )
        run_id_map: dict[str, str] = {}
        for item in agent_runs:
            if not isinstance(item, dict):
                raise ValueError("Agent run entry must be an object")
            source_run_id = item.get("source_run_id")
            if (not isinstance(source_run_id, str) or not source_run_id
                    or len(source_run_id) > 120 or source_run_id in run_id_map):
                raise ValueError("Each agent run requires a unique source_run_id")
            _validate_timestamp(item.get("started_at"), "agent run started_at")
            status = item.get("status")
            valid_statuses = {"running", "completed", "failed", "cancelled", "interrupted"}
            if not isinstance(status, str) or status not in valid_statuses:
                raise ValueError("Invalid agent run status in export")
            source_forecast_id = item.get("forecast_id")
            if source_forecast_id is not None and (
                    isinstance(source_forecast_id, bool)
                    or not isinstance(source_forecast_id, int)
                    or source_forecast_id not in forecast_id_map):
                raise ValueError("Agent run references an invalid or missing forecast")
            task_name = item.get("task_name")
            agent_name = item.get("agent_name")
            summary = item.get("summary")
            invalid_task = not isinstance(task_name, str) or not task_name or len(task_name) > 120
            invalid_agent = (
                not isinstance(agent_name, str) or not agent_name or len(agent_name) > 120
            )
            invalid_summary = summary is not None and (
                not isinstance(summary, str) or len(summary) > 2000
            )
            if invalid_task or invalid_agent or invalid_summary:
                raise ValueError("Invalid agent run metadata in export")
            if source_forecast_id is not None:
                restored_forecast = con.execute(
                    "SELECT tasks_json FROM forecasts WHERE id=?",
                    (forecast_id_map[source_forecast_id],),
                ).fetchone()
                if task_name not in {task.get("name") for task in json.loads(restored_forecast[0])}:
                    raise ValueError("Agent run task_name is not present in its forecast")
            new_run_id = str(uuid.uuid4())
            run_id_map[source_run_id] = new_run_id
            finished_at = item.get("finished_at")
            if finished_at is not None:
                _validate_timestamp(finished_at, "agent run finished_at")
            imported_status = "interrupted" if status == "running" else status
            if status == "running":
                finished_at = _now()
                summary = "Imported from an active run; original lease was not restored."
            con.execute(
                """INSERT INTO agent_runs(
                       run_id, project_id, forecast_id, task_name, agent_name, status,
                       started_at, finished_at, summary
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (new_run_id, project_id, forecast_id_map.get(source_forecast_id),
                 task_name, agent_name, imported_status, item["started_at"],
                 finished_at, summary),
            )
        usage_ids = set()
        for item in agent_events:
            if not isinstance(item, dict):
                raise ValueError("Agent event entry must be an object")
            source_run_id = item.get("source_run_id")
            if not isinstance(source_run_id, str) or source_run_id not in run_id_map:
                raise ValueError("Agent event references a run missing from this export")
            event_type = item.get("event_type")
            event_payload = item.get("payload")
            allowed_events = {
                "progress", "tool_call", "tool_result", "decision", "checkpoint",
                "approval_requested", "approval_resolved", "error", "note",
                "task_claimed", "lease_expired", "lease_renewed", "run_finished",
                "wait_started", "wait_ended", "token_usage",
            }
            if (not isinstance(event_type, str) or event_type not in allowed_events
                    or not isinstance(event_payload, dict)):
                raise ValueError("Invalid agent event in export")
            if event_type == "token_usage":
                validate_usage(event_payload)
                key = (source_run_id, event_payload["request_id"])
                if key in usage_ids:
                    raise ValueError("Duplicate token usage")
                usage_ids.add(key)
            encoded = json.dumps(event_payload, allow_nan=False)
            if len(encoded.encode("utf-8")) > 16384:
                raise ValueError("Imported agent event exceeds 16 KB")
            _validate_timestamp(item.get("occurred_at"), "agent event occurred_at")
            _append_agent_event(
                con, run_id_map[source_run_id], event_type, event_payload, item["occurred_at"]
            )

        timestamps = [x["created_at"] for x in forecasts] + [
            x["recorded_at"] for x in actuals
        ] + [x["started_at"] for x in agent_runs]
        if timestamps:
            normalized = [
                datetime.fromisoformat(value).astimezone(timezone.utc)
                for value in timestamps
            ]
            _touch_project(con, project_id, min(normalized).isoformat(),
                           max(normalized).isoformat())
    return {
        "forecasts_imported": len(forecasts),
        "actuals_imported": len(actuals),
        "agent_runs_imported": len(agent_runs),
        "agent_events_imported": len(agent_events),
    }


def delete_project_history(project_id: str) -> dict[str, int]:
    """Permanently delete every forecast and actual for one project."""
    initialize()
    with _connect() as con:
        forecasts = con.execute(
            "SELECT COUNT(*) FROM forecasts WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        actuals = con.execute(
            "SELECT COUNT(*) FROM actuals WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        agent_runs = con.execute(
            "SELECT COUNT(*) FROM agent_runs WHERE project_id=?", (project_id,)
        ).fetchone()[0]
        con.execute("DELETE FROM task_claims WHERE project_id=?", (project_id,))
        con.execute("DELETE FROM agent_runs WHERE project_id=?", (project_id,))
        con.execute("DELETE FROM actuals WHERE project_id=?", (project_id,))
        con.execute("DELETE FROM forecasts WHERE project_id=?", (project_id,))
        con.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
    return {"forecasts_deleted": forecasts, "actuals_deleted": actuals,
            "agent_runs_deleted": agent_runs}


def retention_preview(project_id: str, older_than_days: int) -> dict[str, Any]:
    """Count records older than a cutoff without modifying any data."""
    initialize()
    cutoff = _retention_cutoff(older_than_days)
    with _connect() as con:
        forecasts = con.execute(
            """SELECT COUNT(*) FROM forecasts
               WHERE project_id=? AND julianday(created_at)<julianday(?)""",
            (project_id, cutoff),
        ).fetchone()[0]
        actuals = con.execute(
            """SELECT COUNT(*) FROM actuals a
               WHERE a.project_id=? AND (
                   julianday(a.recorded_at)<julianday(?) OR a.forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        ).fetchone()[0]
        runs = con.execute(
            """SELECT COUNT(*) FROM agent_runs r
               WHERE r.project_id=? AND (
                   julianday(r.started_at)<julianday(?) OR r.forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        ).fetchone()[0]
    return {"project_id": project_id, "cutoff": cutoff,
            "forecasts_eligible": forecasts, "actuals_eligible": actuals,
            "agent_runs_eligible": runs}


def retention_cleanup(project_id: str, older_than_days: int) -> dict[str, int]:
    """Delete records older than a validated cutoff atomically for one project."""
    initialize()
    cutoff = _retention_cutoff(older_than_days)
    with _connect() as con:
        forecasts = con.execute(
            """SELECT COUNT(*) FROM forecasts
               WHERE project_id=? AND julianday(created_at)<julianday(?)""",
            (project_id, cutoff),
        ).fetchone()[0]
        actuals = con.execute(
            """SELECT COUNT(*) FROM actuals a
               WHERE a.project_id=? AND (
                   julianday(a.recorded_at)<julianday(?) OR a.forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        ).fetchone()[0]
        runs = con.execute(
            """SELECT COUNT(*) FROM agent_runs r
               WHERE r.project_id=? AND (
                   julianday(r.started_at)<julianday(?) OR r.forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        ).fetchone()[0]
        con.execute(
            """DELETE FROM task_claims WHERE run_id IN (
                   SELECT run_id FROM agent_runs r
                   WHERE r.project_id=? AND (
                       julianday(r.started_at)<julianday(?) OR r.forecast_id IN (
                           SELECT id FROM forecasts
                           WHERE project_id=? AND julianday(created_at)<julianday(?)
                       )
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        )
        con.execute(
            """DELETE FROM agent_runs WHERE project_id=? AND (
                   julianday(started_at)<julianday(?) OR forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        )
        con.execute(
            """DELETE FROM actuals
               WHERE project_id=? AND (
                   julianday(recorded_at)<julianday(?) OR forecast_id IN (
                       SELECT id FROM forecasts
                       WHERE project_id=? AND julianday(created_at)<julianday(?)
                   )
               )""",
            (project_id, cutoff, project_id, cutoff),
        )
        con.execute(
            """DELETE FROM forecasts
               WHERE project_id=? AND julianday(created_at)<julianday(?)""",
            (project_id, cutoff),
        )
        remaining = con.execute(
            """SELECT (SELECT COUNT(*) FROM forecasts WHERE project_id=?) +
                      (SELECT COUNT(*) FROM actuals WHERE project_id=?) +
                      (SELECT COUNT(*) FROM agent_runs WHERE project_id=?)""",
            (project_id, project_id, project_id),
        ).fetchone()[0]
        if not remaining:
            con.execute("DELETE FROM projects WHERE project_id=?", (project_id,))
        else:
            forecast_time = con.execute(
                """SELECT created_at FROM forecasts WHERE project_id=?
                   ORDER BY julianday(created_at) DESC LIMIT 1""",
                (project_id,),
            ).fetchone()
            actual_time = con.execute(
                """SELECT recorded_at FROM actuals WHERE project_id=?
                   ORDER BY julianday(recorded_at) DESC LIMIT 1""",
                (project_id,),
            ).fetchone()
            run_time = con.execute(
                """SELECT COALESCE(finished_at, started_at) FROM agent_runs
                   WHERE project_id=?
                   ORDER BY julianday(COALESCE(finished_at, started_at)) DESC LIMIT 1""",
                (project_id,),
            ).fetchone()
            timestamps = [
                row[0] for row in (forecast_time, actual_time, run_time)
                if row is not None
            ]
            latest = max(
                datetime.fromisoformat(value).astimezone(timezone.utc)
                for value in timestamps
            ).isoformat()
            con.execute(
                "UPDATE projects SET updated_at=? WHERE project_id=?",
                (latest, project_id),
            )
    return {"forecasts_deleted": forecasts, "actuals_deleted": actuals,
            "agent_runs_deleted": runs}


def list_projects() -> list[dict[str, Any]]:
    """List known local projects and their record counts without exposing notes."""
    initialize()
    with _connect() as con:
        rows = con.execute("""
            SELECT p.project_id, p.created_at, p.updated_at,
                   (SELECT COUNT(*) FROM forecasts f
                    WHERE f.project_id=p.project_id) AS forecast_count,
                   (SELECT COUNT(*) FROM actuals a
                    WHERE a.project_id=p.project_id) AS actual_count,
                   (SELECT COUNT(*) FROM agent_runs r
                    WHERE r.project_id=p.project_id) AS agent_run_count
            FROM projects p
            ORDER BY p.updated_at DESC, p.project_id
        """).fetchall()
    return [dict(row) for row in rows]


def _append_agent_event(
    con: sqlite3.Connection, run_id: str, event_type: str, payload: dict[str, Any],
    occurred_at: str,
) -> int:
    cur = con.execute(
        """INSERT INTO agent_events(run_id,event_type,payload_json,occurred_at)
           VALUES(?,?,?,?)""",
        (run_id, event_type, json.dumps(payload, allow_nan=False), occurred_at),
    )
    return int(cur.lastrowid)


def claim_agent_task(
    project_id: str, forecast_id: int, task_name: str, agent_name: str,
    lease_minutes: int,
) -> dict[str, Any]:
    """Atomically claim a forecast task with a renewable lease and create a run trace."""
    initialize()
    if isinstance(lease_minutes, bool) or not isinstance(lease_minutes, int):
        raise ValueError("lease_minutes must be an integer")
    if lease_minutes < 1 or lease_minutes > 1440:
        raise ValueError("lease_minutes must be between 1 and 1440")
    now = datetime.now(timezone.utc)
    timestamp = now.isoformat()
    lease_until = (now + timedelta(minutes=lease_minutes)).isoformat()
    run_id = str(uuid.uuid4())
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        forecast = con.execute(
            "SELECT project_id, tasks_json FROM forecasts WHERE id=?", (forecast_id,)
        ).fetchone()
        if forecast is None or forecast["project_id"] != project_id:
            raise ValueError("forecast_id must identify a forecast in this project")
        tasks = json.loads(forecast["tasks_json"])
        if task_name not in {task.get("name") for task in tasks}:
            raise ValueError("task_name must exist in the selected forecast")
        existing = con.execute(
            """SELECT * FROM task_claims
               WHERE project_id=? AND forecast_id=? AND task_name=?""",
            (project_id, forecast_id, task_name),
        ).fetchone()
        if (existing is not None and existing["status"] == "active"
                and datetime.fromisoformat(existing["lease_until"]) > now):
            return {
                "claimed": False,
                "project_id": project_id,
                "forecast_id": forecast_id,
                "task_name": task_name,
                "claimed_by": existing["agent_name"],
                "run_id": existing["run_id"],
                "lease_until": existing["lease_until"],
            }
        if existing is not None and existing["status"] == "active":
            old_run = existing["run_id"]
            con.execute(
                "UPDATE task_claims SET status='expired' WHERE run_id=?", (old_run,)
            )
            con.execute(
                """UPDATE agent_runs SET status='interrupted', finished_at=?
                   WHERE run_id=? AND status='running'""",
                (timestamp, old_run),
            )
            _append_agent_event(
                con, old_run, "lease_expired", {"task_name": task_name}, timestamp
            )
        con.execute(
            """INSERT INTO agent_runs(
                   run_id, project_id, forecast_id, task_name, agent_name, status, started_at
               ) VALUES(?,?,?,?,?,'running',?)""",
            (run_id, project_id, forecast_id, task_name, agent_name, timestamp),
        )
        con.execute(
            """INSERT INTO task_claims(
                   project_id, forecast_id, task_name, run_id, agent_name,
                   claimed_at, lease_until, status
               ) VALUES(?,?,?,?,?,?,?,'active')
               ON CONFLICT(project_id,forecast_id,task_name) DO UPDATE SET
                   run_id=excluded.run_id, agent_name=excluded.agent_name,
                   claimed_at=excluded.claimed_at, lease_until=excluded.lease_until,
                   status='active'""",
            (project_id, forecast_id, task_name, run_id, agent_name, timestamp, lease_until),
        )
        _append_agent_event(
            con, run_id, "task_claimed",
            {"task_name": task_name, "agent_name": agent_name, "lease_until": lease_until},
            timestamp,
        )
        _touch_project(con, project_id, timestamp)
    return {
        "claimed": True, "project_id": project_id, "forecast_id": forecast_id,
        "task_name": task_name, "agent_name": agent_name, "run_id": run_id,
        "lease_until": lease_until,
    }


def renew_agent_task_claim(run_id: str, lease_minutes: int) -> dict[str, Any]:
    """Renew an active task lease; expired claims cannot be revived."""
    initialize()
    if isinstance(lease_minutes, bool) or not isinstance(lease_minutes, int):
        raise ValueError("lease_minutes must be an integer")
    if lease_minutes < 1 or lease_minutes > 1440:
        raise ValueError("lease_minutes must be between 1 and 1440")
    now = datetime.now(timezone.utc)
    timestamp = now.isoformat()
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        claim = con.execute(
            "SELECT * FROM task_claims WHERE run_id=?", (run_id,)
        ).fetchone()
        if claim is None or claim["status"] != "active":
            return {"renewed": False, "reason": "claim-not-active"}
        if datetime.fromisoformat(claim["lease_until"]) <= now:
            con.execute(
                "UPDATE task_claims SET status='expired' WHERE run_id=?", (run_id,)
            )
            con.execute(
                """UPDATE agent_runs SET status='interrupted', finished_at=?
                   WHERE run_id=? AND status='running'""",
                (timestamp, run_id),
            )
            _append_agent_event(
                con, run_id, "lease_expired", {"task_name": claim["task_name"]}, timestamp
            )
            return {"renewed": False, "reason": "lease-expired"}
        lease_until = (now + timedelta(minutes=lease_minutes)).isoformat()
        con.execute(
            "UPDATE task_claims SET lease_until=? WHERE run_id=?",
            (lease_until, run_id),
        )
        _append_agent_event(
            con, run_id, "lease_renewed", {"lease_until": lease_until}, timestamp
        )
    return {"renewed": True, "run_id": run_id, "lease_until": lease_until}


def record_agent_event(
    run_id: str, event_type: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Append one bounded structured event to a running agent trace."""
    initialize()
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    encoded = json.dumps(payload, allow_nan=False)
    if len(encoded.encode("utf-8")) > 16384:
        raise ValueError("event payload exceeds 16 KB")
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        timestamp = _now()
        run = con.execute(
            "SELECT status, project_id FROM agent_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if run is None:
            raise ValueError("Unknown agent run")
        if event_type == "token_usage":
            validate_usage(payload)
            request_id = payload["request_id"]
            # Older SQLite JSON extraction truncates text at embedded NUL.
            # Find either representation, then compare the full decoded ID so
            # existing histories remain readable without prefix collisions.
            candidates = con.execute(
                """SELECT event_id,payload_json,occurred_at FROM agent_events
                   WHERE run_id=? AND event_type='token_usage'
                   AND json_extract(payload_json,'$.request_id') IN (?,?)
                   ORDER BY event_id""",
                (run_id, request_id, request_id.split("\0", 1)[0]),
            )
            for prior in candidates:
                previous = json.loads(prior["payload_json"])
                if previous["request_id"] != request_id:
                    continue
                if previous != payload:
                    raise ValueError("Conflicting usage for this request")
                return dict(event_id=prior["event_id"], run_id=run_id,
                            occurred_at=prior["occurred_at"])
        if run["status"] != "running":
            raise ValueError("Events can only be appended to a running agent run")
        event_id = _append_agent_event(con, run_id, event_type, payload, timestamp)
        _touch_project(con, run["project_id"], timestamp)
    return {"event_id": event_id, "run_id": run_id, "occurred_at": timestamp}


def finish_agent_run(run_id: str, status: str, summary: str = "") -> dict[str, Any]:
    """Finish a run and release its task claim."""
    initialize()
    if not isinstance(status, str) or status not in {"completed", "failed", "cancelled"}:
        raise ValueError("status must be completed, failed, or cancelled")
    if len(summary) > 2000:
        raise ValueError("summary exceeds 2000 characters")
    with _connect() as con:
        con.execute("BEGIN IMMEDIATE")
        timestamp = _now()
        run = con.execute(
            "SELECT * FROM agent_runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if run is None:
            raise ValueError("Unknown agent run")
        if run["status"] != "running":
            raise ValueError("Agent run is already finished")
        con.execute(
            """UPDATE agent_runs SET status=?, finished_at=?, summary=?
               WHERE run_id=?""",
            (status, timestamp, summary or None, run_id),
        )
        events = con.execute(
            """SELECT event_type, occurred_at FROM agent_events WHERE run_id=?
               AND event_type IN ('wait_started','wait_ended','approval_requested',
                                  'approval_resolved') ORDER BY event_id""", (run_id,)
        )
        timing = measure(run["started_at"], timestamp, events)
        claim = con.execute(
            "SELECT lease_until FROM task_claims WHERE run_id=? AND status='active'", (run_id,)
        ).fetchone()
        timing["eligible"] = bool(
            status == "completed" and timing["valid"] and timing["active_seconds"] > 0
            and claim and datetime.fromisoformat(claim[0]) > datetime.fromisoformat(timestamp)
        )
        claim_status = "completed" if status == "completed" else "released"
        con.execute(
            "UPDATE task_claims SET status=? WHERE run_id=? AND status='active'",
            (claim_status, run_id),
        )
        _append_agent_event(
            con, run_id, "run_finished",
            {"status": status, "summary": summary, "timing": timing}, timestamp,
        )
        _touch_project(con, run["project_id"], timestamp)
    return {"run_id": run_id, "status": status, "finished_at": timestamp, "timing": timing}


def get_agent_run_trace(run_id: str) -> dict[str, Any] | None:
    initialize()
    with _connect() as con:
        run = con.execute("SELECT * FROM agent_runs WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            return None
        events = con.execute(
            """SELECT event_id, event_type, payload_json, occurred_at
               FROM agent_events WHERE run_id=? ORDER BY event_id""",
            (run_id,),
        ).fetchall()
    result = dict(run)
    result["events"] = [
        {**dict(event), "payload": json.loads(event["payload_json"])}
        for event in events
    ]
    result.pop("project_id", None)
    return result


def list_agent_runs(project_id: str) -> list[dict[str, Any]]:
    initialize()
    with _connect() as con:
        rows = con.execute(
            """SELECT run_id, forecast_id, task_name, agent_name, status,
                      started_at, finished_at, summary
               FROM agent_runs WHERE project_id=?
               ORDER BY started_at DESC""",
            (project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def suggest_duration(project_id: str, task_name: str, agent_name: str,
                     pert_hours: float) -> dict[str, Any]:
    """Only local, completed single attempts with a matching claim can contribute."""
    if not math.isfinite(pert_hours) or not 0 < pert_hours <= 1_000_000:
        raise ValueError("pert_hours must be positive and at most 1,000,000")
    history = active_history(project_id, agent_name, task_name, limit=100)
    return recommend([row[:3] for row in history], pert_hours)


def active_history(project_id: str, agent_name: str | None = None,
                   task_name: str | None = None, limit: int = 250) -> list:
    """Recent eligible local timings with the original forecast and task label."""
    initialize()
    with _connect() as con:
        rows = con.execute(
            """SELECT r.finished_at, f.tasks_json, e.payload_json, r.task_name
               FROM agent_runs r JOIN forecasts f ON f.id=r.forecast_id
               JOIN task_claims c ON c.run_id=r.run_id
               JOIN agent_events e ON e.run_id=r.run_id
               WHERE r.project_id=? AND f.project_id=? AND (? IS NULL OR r.task_name=?)
                 AND (? IS NULL OR r.agent_name=?)
                 AND r.status='completed' AND c.status='completed' AND e.event_type='run_finished'
                 AND NOT EXISTS (SELECT 1 FROM agent_runs other
                                 WHERE other.forecast_id=r.forecast_id
                                   AND other.task_name=r.task_name AND other.run_id!=r.run_id)
               ORDER BY r.finished_at DESC, r.run_id DESC LIMIT ?""",
            (project_id, project_id, task_name, task_name, agent_name, agent_name, limit),
        ).fetchall()
    samples = []
    for finished, raw, event, name in rows:
        timing = json.loads(event).get("timing", {})
        if not timing.get("eligible"):
            continue
        task = next(t for t in json.loads(raw) if t["name"] == name)
        pert = (task["optimistic_hours"] + 4 * task["likely_hours"]
                + task["pessimistic_hours"]) / 6
        if 0 < pert <= 1_000_000:
            samples.append((finished, pert, timing["active_seconds"] / 3600, name))
    return samples


def remaining_time(run_id: str) -> dict[str, Any]:
    """Read one consistent snapshot of a local run and its original PERT task."""
    initialize()
    with _connect() as con:
        con.execute("BEGIN")
        run = con.execute(
            """SELECT r.*, f.tasks_json, c.lease_until FROM agent_runs r
               JOIN forecasts f ON f.id=r.forecast_id AND f.project_id=r.project_id
               LEFT JOIN task_claims c ON c.run_id=r.run_id WHERE r.run_id=?""", (run_id,)
        ).fetchone()
        if not run:
            raise ValueError("Unknown run or missing forecast")
        now = _now()
        if run["status"] != "running":
            result = dict(status=run["status"],
                          remaining_seconds=0 if run["status"] == "completed" else None)
            # Read the terminal status and its recorded timing in the same snapshot.
            finish = con.execute(
                "SELECT payload_json FROM agent_events "
                "WHERE run_id=? AND event_type='run_finished'",
                (run_id,),
            ).fetchone()
            if finish:
                timing = json.loads(finish["payload_json"]).get("timing")
                if isinstance(timing, dict):
                    result["timing"] = timing
            return result
        if not run["lease_until"] or datetime.fromisoformat(run["lease_until"]) <= (
            datetime.fromisoformat(now)
        ):
            return dict(status="expired", remaining_seconds=None)
        events = con.execute(
            """SELECT event_type, occurred_at, payload_json FROM agent_events
               WHERE run_id=? AND event_type IN ('progress','wait_started','wait_ended',
               'approval_requested','approval_resolved') ORDER BY event_id""", (run_id,)
        ).fetchall()
    task = next(t for t in json.loads(run["tasks_json"]) if t["name"] == run["task_name"])
    baseline = 600 * (task["optimistic_hours"] + 4 * task["likely_hours"]
                      + task["pessimistic_hours"])
    stamps = [(kind, stamp) for kind, stamp, _ in events]
    timing = measure(run["started_at"], now, stamps, live=True)
    if not timing["valid"] or not math.isfinite(baseline):
        return dict(status="invalid_timing", remaining_seconds=None)
    active = timing["active_seconds"]
    total = baseline
    basis = "pert"
    percent = None
    for i in reversed(range(len(events))):
        if events[i][0] != "progress":
            continue
        value = json.loads(events[i][2]).get("percent")
        if type(value) not in (int, float) or not 0 <= value <= 100:
            continue
        percent = value
        at_report = measure(run["started_at"], events[i][1], stamps[:i], live=True)
        if 0 < percent < 100 and at_report["active_seconds"] > 0:
            total = at_report["active_seconds"] * 100 / percent
            basis = "reported_pace"
        break
    status = "waiting" if timing["waiting"] else "running"
    remaining = total - active
    if percent == 100:
        status, remaining = "awaiting_finish", None
    elif remaining <= 0 or not math.isfinite(remaining):
        status, remaining = "needs_progress", None
    return dict(status=status, basis=basis, percent=percent, baseline_seconds=baseline,
                remaining_seconds=remaining, timing=timing, as_of=now)


def validate_usage(payload):
    if set(payload) != {"request_id", "model", "input_tokens", "output_tokens",
                        "input_per_million", "output_per_million", "currency"}:
        raise ValueError("Invalid token usage fields")
    for key in ("request_id", "model", "currency"):
        value = payload[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 120:
            raise ValueError("Invalid usage identifier")
    currency = payload["currency"]
    if not (len(currency) == 3 and currency.isascii() and currency.isalpha()
            and currency.isupper()):
        raise ValueError("Expected three uppercase currency letters")
    for direction in ("input", "output"):
        count = payload[direction + "_tokens"]
        rate = payload[direction + "_per_million"]
        if type(count) is not int or not 0 <= count <= 10**10:
            raise ValueError("Invalid token count")
        if type(rate) not in (float, int) or not 0 <= rate <= 10**8:
            raise ValueError("Invalid rate per million")
