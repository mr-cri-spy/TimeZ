"""Local, opt-in SQLite storage for forecast and actual-effort records."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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
    with _connect() as con:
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


def save_forecast(project_id: str, tasks: list[dict[str, Any]],
                  estimate: dict[str, Any]) -> int:
    initialize()
    with _connect() as con:
        cur = con.execute(
            "INSERT INTO forecasts(project_id,tasks_json,estimate_json,created_at) VALUES(?,?,?,?)",
            (project_id, json.dumps(tasks), json.dumps(estimate),
             datetime.now(timezone.utc).isoformat()),
        )
        return int(cur.lastrowid)


def latest_forecast(project_id: str) -> dict[str, Any] | None:
    initialize()
    with _connect() as con:
        row = con.execute(
            "SELECT * FROM forecasts WHERE project_id=? ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    return {"id": row["id"], "project_id": row["project_id"],
            "tasks": json.loads(row["tasks_json"]),
            "estimate": json.loads(row["estimate_json"]),
            "created_at": row["created_at"]}


def record_actual(project_id: str, task_name: str, actual_hours: float,
                  evidence_ref: str | None, notes: str | None) -> int:
    initialize()
    with _connect() as con:
        cur = con.execute(
            """INSERT INTO actuals(project_id,task_name,actual_hours,evidence_ref,notes,recorded_at)
               VALUES(?,?,?,?,?,?)""",
            (project_id, task_name, actual_hours, evidence_ref, notes,
             datetime.now(timezone.utc).isoformat()),
        )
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
