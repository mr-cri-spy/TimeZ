"""TimeZ MCP tools: deterministic forecasts and transparent outcome records."""
from __future__ import annotations

import json
from math import isfinite
from typing import Any

from mcp.server.fastmcp import FastMCP

from timez.estimator import Task, estimate
from timez.calibration import evaluate_calibration
from timez.scheduler import schedule as schedule_tasks
from timez import store

mcp = FastMCP("TimeZ Agent Intelligence")


def _identifier(value: str, label: str) -> str:
    value = value.strip()
    if not value or len(value) > 120 or any(ord(c) < 32 for c in value):
        raise ValueError(f"{label} must be 1-120 printable characters")
    return value


def _tasks_from_json(tasks_json: str) -> tuple[list[dict[str, Any]], list[Task]]:
    raw = json.loads(tasks_json)
    if not isinstance(raw, list) or not raw or len(raw) > 500:
        raise ValueError("tasks_json must encode an array containing 1-500 tasks")
    normalized: list[dict[str, Any]] = []
    tasks: list[Task] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each task must be a JSON object")
        task = Task(
            name=str(item.get("name", "")),
            optimistic_hours=float(item["optimistic_hours"]),
            likely_hours=float(item["likely_hours"]),
            pessimistic_hours=float(item["pessimistic_hours"]),
            risk=float(item.get("risk", 0)),
            uncertainty=float(item.get("uncertainty", 0)),
            dependencies=tuple(item.get("dependencies", ())),
        )
        task.validate()
        tasks.append(task)
        normalized.append({
            "name": task.name, "optimistic_hours": task.optimistic_hours,
            "likely_hours": task.likely_hours, "pessimistic_hours": task.pessimistic_hours,
            "risk": task.risk, "uncertainty": task.uncertainty,
            "dependencies": list(task.dependencies),
        })
    return normalized, tasks


@mcp.tool()
def estimate_project(project_id: str, tasks_json: str,
                     contingency_rate: float = 0.15) -> dict[str, Any]:
    """Estimate a project's task effort with PERT; save the forecast for later comparison.

    tasks_json is a JSON array. Each task needs name, optimistic_hours, likely_hours,
    pessimistic_hours; risk and uncertainty (0..1) and dependencies are optional.
    """
    project_id = _identifier(project_id, "project_id")
    records, tasks = _tasks_from_json(tasks_json)
    result = estimate(tasks, contingency_rate).to_dict()
    forecast_id = store.save_forecast(project_id, records, result)
    return {"forecast_id": forecast_id, "project_id": project_id,
            "estimate": result, "stored": True,
            "note": "Effort hours are not calendar duration; forecasts are not calibrated yet."}


@mcp.tool()
def record_execution_actual(project_id: str, task_name: str, actual_hours: float,
                            evidence_ref: str = "", notes: str = "",
                            forecast_id: int | None = None) -> dict[str, Any]:
    """Record observed effort for a completed or partially completed task.

    Use evidence_ref for a commit, PR, issue, time log, or other verifiable reference.
    Do not include credentials, secrets, or personal data in notes.
    """
    project_id = _identifier(project_id, "project_id")
    task_name = _identifier(task_name, "task_name")
    if not isfinite(actual_hours) or actual_hours < 0 or actual_hours > 1_000_000:
        raise ValueError("actual_hours must be finite and between 0 and 1,000,000")
    if len(evidence_ref) > 500 or len(notes) > 2000:
        raise ValueError("evidence_ref or notes exceeds its length limit")
    if forecast_id is not None and (
            isinstance(forecast_id, bool) or not isinstance(forecast_id, int)
            or forecast_id < 1):
        raise ValueError("forecast_id must be a positive integer")
    record_id = store.record_actual(
        project_id, task_name, actual_hours, evidence_ref or None, notes or None,
        forecast_id=forecast_id,
    )
    return {"record_id": record_id, "project_id": project_id, "task_name": task_name,
            "actual_hours": actual_hours, "forecast_id": forecast_id,
            "evidence_attached": bool(evidence_ref)}


@mcp.tool()
def compare_forecast_actual(project_id: str) -> dict[str, Any]:
    """Compare the latest saved forecast with accumulated actual effort by task."""
    project_id = _identifier(project_id, "project_id")
    forecast = store.latest_forecast(project_id)
    if forecast is None:
        return {"project_id": project_id, "found": False,
                "message": "No forecast exists. Call estimate_project first."}
    actuals = {
        row["task_name"]: row
        for row in store.actuals_for_forecast(project_id, forecast["id"])
    }
    rows = []
    for task in forecast["tasks"]:
        expected = (task["optimistic_hours"] + 4 * task["likely_hours"]
                    + task["pessimistic_hours"]) / 6
        actual = actuals.get(task["name"])
        rows.append({
            "task_name": task["name"], "forecast_hours": round(expected, 2),
            "actual_hours": round(actual["actual_hours"], 2) if actual else None,
            "variance_hours": round(actual["actual_hours"] - expected, 2) if actual else None,
            "evidence_records": actual["evidenced_records"] if actual else 0,
            "status": "actual-recorded" if actual else "awaiting-actual",
        })
    return {"project_id": project_id, "found": True, "forecast_id": forecast["id"],
            "tasks": rows, "actual_task_count": sum(r["actual_hours"] is not None for r in rows),
            "forecast_task_count": len(rows),
            "unlinked_legacy_actual_count": store.unlinked_actual_count(project_id),
            "interpretation": "Positive variance means actual effort exceeded forecast. "
                              "Only actuals explicitly linked to this forecast are compared. "
                              "Legacy unlinked actuals are excluded to avoid false matching."}


@mcp.tool()
def calibration_report(project_id: str) -> dict[str, Any]:
    """Summarize forecast accuracy from the latest forecast and recorded task actuals."""
    comparison = compare_forecast_actual(project_id)
    if not comparison.get("found"):
        return comparison
    measured = [r for r in comparison["tasks"]
                if r["actual_hours"] is not None and r["forecast_hours"] > 0]
    if not measured:
        return {"project_id": project_id, "sample_count": 0,
                "message": "Record actual task effort before calibration can be assessed."}
    errors = [(r["actual_hours"] - r["forecast_hours"]) / r["forecast_hours"]
              for r in measured]
    return {
        "project_id": project_id, "sample_count": len(measured),
        "mean_absolute_percentage_error": round(sum(abs(e) for e in errors) / len(errors), 4),
        "mean_signed_percentage_error": round(sum(errors) / len(errors), 4),
        "evidence_backed_samples": sum(r["evidence_records"] > 0 for r in measured),
        "warning": "Descriptive metrics only. Small or non-comparable samples are not "
                   "a reliable basis for changing the estimation model.",
    }


@mcp.tool()
def export_project_history(project_id: str) -> dict[str, Any]:
    """Export a complete project's forecast and actual records as versioned JSON data."""
    project_id = _identifier(project_id, "project_id")
    return store.project_history(project_id)


@mcp.tool()
def import_project_history(project_id: str, export_json: str,
                           replace_existing: bool = False) -> dict[str, Any]:
    """Import a TimeZ project export atomically; existing records are protected by default.

    Set replace_existing=true only when intentionally replacing all records for this project.
    The project_id argument selects the destination; exports can be restored under a new ID.
    """
    project_id = _identifier(project_id, "project_id")
    if len(export_json.encode("utf-8")) > 10_000_000:
        raise ValueError("Export exceeds the 10 MB import limit")
    payload = json.loads(export_json)
    return store.import_project_history(project_id, payload, replace_existing)


@mcp.tool()
def delete_project_history(project_id: str, confirm: bool = False) -> dict[str, int]:
    """Permanently delete all local forecast and actual records for a project.

    This destructive action requires confirm=true. It cannot be undone; export first if needed.
    """
    project_id = _identifier(project_id, "project_id")
    if confirm is not True:
        raise ValueError("Deletion requires explicit confirm=true")
    return store.delete_project_history(project_id)


@mcp.tool()
def manage_project_retention(project_id: str, older_than_days: int,
                             dry_run: bool = True) -> dict[str, Any]:
    """Preview or delete project records older than N days; preview is the safe default.

    Set dry_run=false to permanently delete the eligible forecast and actual records.
    """
    project_id = _identifier(project_id, "project_id")
    if isinstance(older_than_days, bool) or not isinstance(older_than_days, int):
        raise ValueError("older_than_days must be an integer")
    if older_than_days < 1 or older_than_days > 36500:
        raise ValueError("older_than_days must be between 1 and 36500")
    if dry_run:
        return {"dry_run": True, **store.retention_preview(project_id, older_than_days)}
    return {"dry_run": False, **store.retention_cleanup(project_id, older_than_days)}


@mcp.tool()
def schedule_project(project_id: str, tasks_json: str) -> dict[str, Any]:
    """Forecast dependency-aware critical path, task windows, slack, and uncertainty.

    Task O/M/P hours are effort-based duration proxies. The model assumes unlimited
    parallel capacity; it does not model staffing, work calendars, or resource leveling.
    """
    project_id = _identifier(project_id, "project_id")
    records, tasks = _tasks_from_json(tasks_json)
    effort = estimate(tasks).to_dict()
    schedule_result = schedule_tasks(tasks)
    effort["schedule"] = schedule_result
    forecast_id = store.save_forecast(project_id, records, effort)
    return {
        "project_id": project_id,
        "forecast_id": forecast_id,
        "effort_estimate": {key: value for key, value in effort.items()
                            if key != "schedule"},
        "schedule": schedule_result,
        "stored": True,
    }


if __name__ == "__main__":
    mcp.run()
