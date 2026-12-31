"""TimeZ MCP tools: deterministic forecasts and transparent outcome records."""
from __future__ import annotations

import json
from math import isfinite
from typing import Any

from mcp.server.fastmcp import FastMCP

from timez.estimator import Task, estimate
from timez.calibration import evaluate_calibration
from timez.scheduler import schedule as schedule_tasks
from timez import insights, operations, planning, repository, store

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
        name = item.get("name")
        if not planning.valid_new_task_name(name):
            raise ValueError("Task name must be 1-120 printable characters without edge spaces")
        task = Task(
            name=name,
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

    Pass the original forecast_id and exact saved task_name for comparisons.
    Omitted IDs remain unlinked.
    Use evidence_ref for a commit, PR, issue, time log, or other verifiable reference.
    Do not include credentials, secrets, or personal data in notes.
    """
    project_id = _identifier(project_id, "project_id")
    if not isfinite(actual_hours) or actual_hours < 0 or actual_hours > 1_000_000:
        raise ValueError("actual_hours must be finite and between 0 and 1,000,000")
    if len(evidence_ref) > 500 or len(notes) > 2000:
        raise ValueError("evidence_ref or notes exceeds its length limit")
    if forecast_id is not None and (
            isinstance(forecast_id, bool) or not isinstance(forecast_id, int)
            or forecast_id < 1):
        raise ValueError("forecast_id must be a positive integer")
    if forecast_id is None:
        task_name = _identifier(task_name, "task_name")
    else:
        forecast = store.get_forecast(project_id, forecast_id)
        if forecast is None:
            raise ValueError("forecast_id must identify a forecast in this project")
        # Do not trim old forecast keys into a different task. Linked actuals
        # must be attributable to one exact saved task.
        if (not isinstance(task_name, str) or not task_name.strip()
                or task_name not in {task.get("name") for task in forecast["tasks"]}):
            raise ValueError("task_name must exist in the selected forecast")
    record_id = store.record_actual(
        project_id, task_name, actual_hours, evidence_ref or None, notes or None,
        forecast_id=forecast_id,
    )
    return {"record_id": record_id, "project_id": project_id, "task_name": task_name,
            "actual_hours": actual_hours, "forecast_id": forecast_id,
            "evidence_attached": bool(evidence_ref)}


@mcp.tool()
def list_projects() -> list[dict[str, Any]]:
    """List local project IDs, timestamps and counts without task notes."""
    return store.list_projects()


@mcp.tool()
def compare_forecast_actual(
    project_id: str, forecast_id: int | None = None,
) -> dict[str, Any]:
    """Compare accumulated hours against a specific forecast or the latest by default."""
    project_id = _identifier(project_id, "project_id")
    if forecast_id is not None and not 1 <= forecast_id <= 2**63 - 1:
        raise ValueError("forecast_id must be a positive SQLite integer")
    forecast = store.get_forecast(project_id, forecast_id)
    if forecast is None:
        if forecast_id is not None:
            return {"project_id": project_id, "found": False,
                    "message": "No matching forecast in this project."}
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
            "evidence_records": actual["evidence_ref_count"] if actual else 0,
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
    """Evaluate all forecast-linked task outcomes and produce exploratory calibration bins."""
    project_id = _identifier(project_id, "project_id")
    metrics = evaluate_calibration(store.calibration_samples(project_id))
    return {"project_id": project_id, **metrics}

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

    Scheduling saves a new forecast. Use its ID to track work against this schedule.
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


@mcp.tool()
def claim_agent_task(project_id: str, forecast_id: int, task_name: str,
                     agent_name: str, lease_minutes: int = 30) -> dict[str, Any]:
    """Atomically claim a forecast task for one agent and create a trace run.

    Pass task_name exactly as stored in the selected forecast.
    A second agent cannot claim the same task while the current lease is active.
    Leases expire automatically; use renew_agent_task_claim to extend the lease.
    """
    project_id = _identifier(project_id, "project_id")
    # A claim references an existing forecast key, not a new name. The store
    # checks exact membership and must not receive a trimmed or renamed key.
    if not isinstance(task_name, str) or not task_name.strip():
        raise ValueError("task_name must be a nonempty saved task name")
    agent_name = _identifier(agent_name, "agent_name")
    if isinstance(forecast_id, bool) or not isinstance(forecast_id, int) or forecast_id < 1:
        raise ValueError("forecast_id must be a positive integer")
    return store.claim_agent_task(
        project_id, forecast_id, task_name, agent_name, lease_minutes
    )


@mcp.tool()
def renew_agent_task_claim(run_id: str, lease_minutes: int = 30) -> dict[str, Any]:
    """Renew a still-active task lease. An expired lease cannot be revived."""
    run_id = _identifier(run_id, "run_id")
    return store.renew_agent_task_claim(run_id, lease_minutes)


@mcp.tool()
def record_agent_event(run_id: str, event_type: str,
                       payload_json: str) -> dict[str, Any]:
    """Append a small structured event to a running agent trace.

    Allowed event types: progress, tool_call, tool_result, decision, checkpoint,
    approval_requested, approval_resolved, error, note, wait_started, wait_ended.
    Do not send secrets, credentials, personal data, or large raw tool outputs.
    """
    run_id = _identifier(run_id, "run_id")
    allowed = {
        "progress", "tool_call", "tool_result", "decision", "checkpoint",
        "approval_requested", "approval_resolved", "error", "note", "wait_started", "wait_ended",
    }
    if not isinstance(event_type, str) or event_type not in allowed:
        raise ValueError("Unsupported agent event_type")
    if len(payload_json.encode("utf-8")) > 16384:
        raise ValueError("event payload exceeds 16 KB")
    payload = json.loads(payload_json)
    return store.record_agent_event(run_id, event_type, payload)


@mcp.tool()
def finish_agent_run(run_id: str, status: str, summary: str = "") -> dict[str, Any]:
    """Finish an agent run and release its task claim.

    status must be completed, failed, or cancelled.
    """
    run_id = _identifier(run_id, "run_id")
    if not isinstance(summary, str) or len(summary) > 2000:
        raise ValueError("summary must be a string of at most 2000 characters")
    return store.finish_agent_run(run_id, status, summary)


@mcp.tool()
def get_agent_run_trace(run_id: str) -> dict[str, Any]:
    """Retrieve one run's metadata and ordered structured event history."""
    run_id = _identifier(run_id, "run_id")
    trace = store.get_agent_run_trace(run_id)
    if trace is None:
        return {"found": False, "run_id": run_id}
    return {"found": True, **trace}


@mcp.tool()
def list_agent_runs(project_id: str) -> list[dict[str, Any]]:
    """List agent run summaries for a project without returning event payloads."""
    project_id = _identifier(project_id, "project_id")
    return store.list_agent_runs(project_id)


@mcp.tool()
def suggest_task_duration(project_id: str, task_name: str, agent_name: str,
                          pert_hours: float) -> dict[str, Any]:
    """Preview a historical adjustment before work starts. Keeps the PERT baseline intact."""
    return store.suggest_duration(
        _identifier(project_id, "project_id"), _identifier(task_name, "task_name"),
        _identifier(agent_name, "agent_name"), pert_hours,
    )


@mcp.tool()
def analyze_repository(task_files: list[str] | None = None) -> dict[str, Any]:
    """Inventory TIMEZ_REPO_ROOT. Supply relative existing task files for complexity signals."""
    return repository.inventory(task_files)


@mcp.tool()
def estimate_remaining_time(run_id: str) -> dict[str, Any]:
    """Estimate active seconds left. Report progress with a numeric percent from 0 to 100."""
    return store.remaining_time(_identifier(run_id, "run_id"))


@mcp.tool()
def accuracy_dashboard(project_id: str) -> dict[str, Any]:
    """Report monthly active-time errors and refresh configured GitHub Actions statistics."""
    return insights.dashboard(_identifier(project_id, "project_id"))


@mcp.tool()
def estimate_similar_tasks(project_id: str, task_name: str, agent_name: str,
                           pert_hours: float) -> dict[str, Any]:
    """Check similar completed tasks for a validated adjustment to original PERT hours."""
    return insights.similar(_identifier(project_id, "project_id"),
                            _identifier(task_name, "task_name"),
                            _identifier(agent_name, "agent_name"), pert_hours)


@mcp.tool()
def decompose_task(goal: str, optimistic_hours: float, likely_hours: float,
                   pessimistic_hours: float, kind: str = "auto") -> dict[str, Any]:
    """Split effort into dependent phases for a feature, bug or migration. Review before saving."""
    return planning.decompose(goal, optimistic_hours, likely_hours, pessimistic_hours, kind)


@mcp.tool()
def agent_profile(project_id: str, agent_name: str) -> dict[str, Any]:
    """Return project-specific run counts, measured time and forecast errors for one agent."""
    return planning.profile(_identifier(project_id, "project_id"),
                            _identifier(agent_name, "agent_name"))


@mcp.tool()
def execution_plan(project_id: str, forecast_id: int, hourly_rate: float, currency: str,
                   revised_tasks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Recalculate time and cost. Optional full replacement scope is a read-only preview."""
    return planning.project_plan(_identifier(project_id, "project_id"), forecast_id,
                                 hourly_rate, currency, revised_tasks)


@mcp.tool()
def record_token_usage(run_id: str, request_id: str, model: str, input_tokens: int,
                       output_tokens: int, input_per_million: float,
                       output_per_million: float, currency: str) -> dict[str, Any]:
    """Record a request once per running task. Supply actual token counts and unit prices."""
    payload = dict(request_id=_identifier(request_id, "request_id"),
                   model=_identifier(model, "model"), input_tokens=input_tokens,
                   output_tokens=output_tokens, input_per_million=input_per_million,
                   output_per_million=output_per_million, currency=currency)
    return store.record_agent_event(_identifier(run_id, "run_id"), "token_usage", payload)


@mcp.tool()
def execution_dashboard(project_id: str, forecast_id: int, agents: list[str],
                        hourly_rate: float, currency: str, deadline: str) -> dict[str, Any]:
    """Suggest agent assignments and deadline risk. Use ISO 8601 with an explicit UTC offset."""
    return operations.overview(_identifier(project_id, "project_id"), forecast_id,
                               agents, hourly_rate, currency, deadline)


if __name__ == "__main__":
    mcp.run()
