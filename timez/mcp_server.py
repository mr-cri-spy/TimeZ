"""TimeZ MCP tools: deterministic forecasts and transparent outcome records."""
from __future__ import annotations

import json
from math import isfinite
from typing import Any

from mcp.server.fastmcp import FastMCP

from timez.estimator import Task, estimate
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
                            evidence_ref: str = "", notes: str = "") -> dict[str, Any]:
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
    record_id = store.record_actual(project_id, task_name, actual_hours,
                                    evidence_ref or None, notes or None)
    return {"record_id": record_id, "project_id": project_id, "task_name": task_name,
            "actual_hours": actual_hours, "evidence_attached": bool(evidence_ref)}


@mcp.tool()
def compare_forecast_actual(project_id: str) -> dict[str, Any]:
    """Compare the latest saved forecast with accumulated actual effort by task."""
    project_id = _identifier(project_id, "project_id")
    forecast = store.latest_forecast(project_id)
    if forecast is None:
        return {"project_id": project_id, "found": False,
                "message": "No forecast exists. Call estimate_project first."}
    actuals = {row["task_name"]: row for row in store.actuals_for_project(project_id)}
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
            "interpretation": "Positive variance means actual effort exceeded forecast. "
                              "Only recorded tasks are compared; this is not a calibrated model."}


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


if __name__ == "__main__":
    mcp.run()
