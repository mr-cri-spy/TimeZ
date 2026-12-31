"""Recompute execution plans without overwriting saved forecasts or billing records."""
import argparse
import json
import re
import time
from collections import Counter
from dataclasses import asdict, replace
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from timez import insights, store
from timez.estimator import Task, estimate
from timez.scheduler import schedule

TEMPLATES = {
    "feature": [("Specify acceptance criteria", 15), ("Implement", 55),
                ("Test integration", 20), ("Review and document", 10)],
    "bug": [("Reproduce failure", 20), ("Isolate cause", 25), ("Fix", 30),
            ("Verify regression", 25)],
    "migration": [("Map data and dependencies", 20), ("Prepare rollback", 15),
                  ("Implement migration", 35), ("Rehearse and verify", 30)],
}


def decompose(goal, optimistic, likely, pessimistic, kind="auto"):
    if not goal.strip() or len(goal) > 80 or any(ord(c) < 32 for c in goal):
        raise ValueError("Use a printable goal of 1 to 80 characters")
    goal = goal.strip()
    hours = (optimistic, likely, pessimistic)
    Task(goal, *hours).validate()
    if not 0 < likely <= pessimistic <= 1_000_000:
        raise ValueError("Use positive likely hours and at most 1,000,000 pessimistic hours")
    if kind == "auto":
        words = set(re.findall(r"[a-z]+", goal.lower()))
        kind = "feature"
        if words & {"fix", "bug", "crash", "regression", "repair"}:
            kind = "bug"
        elif words & {"migrate", "migration", "backfill"}:
            kind = "migration"
    if kind not in TEMPLATES:
        raise ValueError("Choose auto, feature, bug or migration")
    tasks = []
    for phase, percent in TEMPLATES[kind]:
        dependencies = (tasks[-1].name,) if tasks else ()
        tasks.append(Task(f"{phase} — {goal}", *(h * percent / 100 for h in hours),
                          dependencies=dependencies))
    return dict(template=kind, tasks=[asdict(task) for task in tasks],
                expected_hours=estimate(tasks).expected_hours,
                basis="Heuristic phase allocation of the supplied effort range")


def profile(project, agent):
    rows = store.active_history(project, agent)
    counts = Counter(row["status"] for row in store.list_agent_runs(project)
                     if row["agent_name"] == agent)
    return dict(agent_name=agent, project_id=project, run_counts=dict(counts),
                recent_accuracy=insights.metrics(rows),
                active_hours=sum(row[2] for row in rows),
                scope="All run statuses, accuracy and hours from recent eligible runs only")


def expected(task):
    return (task.optimistic_hours + 4 * task.likely_hours + task.pessimistic_hours) / 6


def money(value):
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def valid_new_task_name(name):
    return (isinstance(name, str) and 1 <= len(name) <= 120
            and name == name.strip() and all(ord(c) >= 32 for c in name))


def validate(tasks, *, saved=False, existing_names=frozenset()):
    # Keep legacy task keys intact: dependencies and recorded runs refer to them.
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 500:
        raise ValueError("Supply 1 to 500 tasks")
    result = []
    for item in tasks:
        if not isinstance(item, dict):
            raise ValueError("Each task must be an object")
        try:
            task = Task(**item)
        except TypeError as exc:
            raise ValueError("Invalid task fields") from exc
        deps = task.dependencies
        if (not isinstance(task.name, str)
                or (not saved and task.name not in existing_names
                    and not valid_new_task_name(task.name))
                or not isinstance(deps, (tuple, list))
                or not all(isinstance(d, str) for d in deps) or len(set(deps)) != len(deps)):
            raise ValueError("Invalid task name or dependencies")
        values = (task.optimistic_hours, task.likely_hours, task.pessimistic_hours,
                  task.risk, task.uncertainty)
        if any(type(v) not in (int, float) or not 0 <= v <= 1_000_000 for v in values):
            raise ValueError("Invalid task values")
        result.append(replace(task, dependencies=tuple(deps)))
    estimate(result)
    return result


def project_plan(project, forecast_id, hourly_rate, currency, revised_tasks=None):
    """Project active-time cost, including measured attempts and remaining work."""
    if type(forecast_id) is not int or not 0 < forecast_id < 2**63:
        raise ValueError("Invalid forecast ID")
    if type(hourly_rate) not in (int, float) or not 0 <= hourly_rate <= 1_000_000:
        raise ValueError("Invalid hourly rate")
    if not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("Use a three-letter uppercase currency code")
    saved = store.get_forecast(project, forecast_id)
    if not saved:
        raise ValueError("Unknown project forecast")
    originals = {t.name: t for t in validate(saved["tasks"], saved=True)}
    tasks = (list(originals.values()) if revised_tasks is None
             else validate(revised_tasks, existing_names=frozenset(originals)))
    with store._connect() as con:
        runs = con.execute(
            """SELECT r.run_id,r.task_name,r.status,e.payload_json
               FROM agent_runs r LEFT JOIN agent_events e
               ON r.run_id=e.run_id AND e.event_type='run_finished'
               WHERE r.project_id=? AND r.forecast_id=?
               ORDER BY r.started_at,r.rowid""", (project, forecast_id)
        ).fetchall()
    latest = {}
    spent = failed = 0.0
    missing = 0
    for run_id, name, status, payload in runs:
        live = {}
        timing = {}
        if status == "running":
            live = store.remaining_time(run_id)
            timing = live.get("timing", {})
            # A run may have finished since the initial SELECT. Use its newer
            # persisted status together with the corresponding terminal timing.
            if live["status"] in {"completed", "failed", "cancelled", "interrupted"}:
                status = live["status"]
        elif payload:
            timing = json.loads(payload).get("timing", {})
        seconds = timing.get("active_seconds") if isinstance(timing, dict) else None
        if (type(seconds) in (int, float) and 0 <= seconds <= 3_600_000_000
                and timing.get("valid") is True):
            spent += seconds / 3600
            if status == "failed":
                failed += seconds / 3600
        else:
            missing += 1
        latest[name] = (status, live)
    rows = []
    remaining = []
    for task in tasks:
        status, live = latest.get(task.name, ("pending", {}))
        hours = expected(task)
        original = originals.get(task.name)
        if original is None:
            status = "added"
        elif (set(task.dependencies) != set(original.dependencies)
              or replace(task, dependencies=original.dependencies) != original):
            status = "changed"
        elif status == "completed":
            hours = 0
        elif status == "running":
            status = live["status"]
            if (live["remaining_seconds"] is not None
                    and live["remaining_seconds"] <= 3_600_000_000):
                hours = live["remaining_seconds"] / 3600
            else:
                status += "_fallback"
        elif status in {"failed", "cancelled", "interrupted"}:
            status += "_retry"
        rows.append(dict(task=task.name, status=status, remaining_hours=hours))
        remaining.append(Task(task.name, hours, hours, hours, dependencies=task.dependencies))
    left = sum(row["remaining_hours"] for row in rows)
    rate = Decimal(str(hourly_rate))
    baseline = sum(expected(t) for t in originals.values())
    return dict(project_id=project, forecast_id=forecast_id, tasks=rows,
                removed=sorted(set(originals) - {task.name for task in tasks}),
                original_hours=baseline, measured_hours=spent, failed_hours=failed,
                unmeasured_attempts=missing, remaining_hours=left,
                critical_path_hours=schedule(remaining)["expected_critical_path_hours"],
                currency=currency, hourly_rate=hourly_rate,
                original_cost=money(rate * Decimal(str(baseline))),
                remaining_cost=money(rate * Decimal(str(left))),
                projected_cost=money(rate * Decimal(str(spent + left))) if not missing else None)


def main():
    parser = argparse.ArgumentParser(description="Watch a TimeZ forecast and optional scope file")
    parser.add_argument("project")
    parser.add_argument("forecast_id", type=int)
    parser.add_argument("hourly_rate", type=float)
    parser.add_argument("currency")
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            scope = json.loads(args.scope.read_text(encoding="utf-8")) if args.scope else None
            if args.scope and not isinstance(scope, list):
                raise ValueError("Scope file must contain a task array")
            result = project_plan(args.project, args.forecast_id, args.hourly_rate,
                                  args.currency, scope)
        except (OSError, ValueError) as exc:
            if not args.watch:
                parser.error(str(exc))
            result = {"error": str(exc)}
        print(json.dumps(result), flush=True)
        if not args.watch:
            return
        time.sleep(5)


if __name__ == "__main__":
    main()
