"""Dependency-aware critical-path forecasts using PERT task-hour inputs."""
from __future__ import annotations

from math import sqrt
from typing import Any, Iterable

from timez.estimator import Task, estimate


def schedule(tasks: Iterable[Task]) -> dict[str, Any]:
    """Calculate earliest/latest task windows and an approximate critical path.

    PERT task hours are used as elapsed-duration proxies. The model assumes
    unlimited parallel capacity and does not perform resource leveling.
    """
    items = tuple(tasks)
    estimate(items)  # Shared validation: unique names, bounds, and acyclic dependencies.
    by_name = {task.name: task for task in items}
    order = {task.name: index for index, task in enumerate(items)}
    successors: dict[str, list[str]] = {task.name: [] for task in items}
    indegree = {task.name: len(task.dependencies) for task in items}
    for task in items:
        for dependency in task.dependencies:
            successors[dependency].append(task.name)

    ready = [task.name for task in items if indegree[task.name] == 0]
    topological: list[str] = []
    while ready:
        ready.sort(key=order.__getitem__)
        name = ready.pop(0)
        topological.append(name)
        for successor in successors[name]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                ready.append(successor)

    expected: dict[str, float] = {}
    variance: dict[str, float] = {}
    earliest_start: dict[str, float] = {}
    earliest_finish: dict[str, float] = {}
    predecessor: dict[str, str | None] = {}

    for name in topological:
        task = by_name[name]
        expected[name] = (
            task.optimistic_hours + 4 * task.likely_hours + task.pessimistic_hours
        ) / 6
        variance[name] = ((task.pessimistic_hours - task.optimistic_hours) / 6) ** 2
        if task.dependencies:
            parent = max(
                task.dependencies,
                key=lambda dep: (earliest_finish[dep], -order[dep]),
            )
            predecessor[name] = parent
            earliest_start[name] = earliest_finish[parent]
        else:
            predecessor[name] = None
            earliest_start[name] = 0.0
        earliest_finish[name] = earliest_start[name] + expected[name]

    terminal = max(
        topological,
        key=lambda name: (earliest_finish[name], -order[name]),
    )
    project_duration = earliest_finish[terminal]
    critical_path: list[str] = []
    cursor: str | None = terminal
    while cursor is not None:
        critical_path.append(cursor)
        cursor = predecessor[cursor]
    critical_path.reverse()

    latest_start: dict[str, float] = {}
    latest_finish: dict[str, float] = {}
    for name in reversed(topological):
        if successors[name]:
            latest_finish[name] = min(latest_start[child] for child in successors[name])
        else:
            latest_finish[name] = project_duration
        latest_start[name] = latest_finish[name] - expected[name]

    rows = []
    for name in topological:
        slack = max(0.0, latest_start[name] - earliest_start[name])
        rows.append({
            "task_name": name,
            "expected_hours": round(expected[name], 2),
            "earliest_start_hours": round(earliest_start[name], 2),
            "earliest_finish_hours": round(earliest_finish[name], 2),
            "latest_start_hours": round(latest_start[name], 2),
            "latest_finish_hours": round(latest_finish[name], 2),
            "slack_hours": round(slack, 2),
            "critical": name in critical_path,
            "dependencies": list(by_name[name].dependencies),
        })

    path_variance = sum(variance[name] for name in critical_path)
    standard_deviation = sqrt(path_variance)
    return {
        "task_count": len(items),
        "expected_effort_hours": round(sum(expected.values()), 2),
        "expected_critical_path_hours": round(project_duration, 2),
        "critical_path": critical_path,
        "critical_path_standard_deviation_hours": round(standard_deviation, 2),
        "critical_path_confidence_90_hours": {
            "low": round(max(0.0, project_duration - 1.645 * standard_deviation), 2),
            "high": round(project_duration + 1.645 * standard_deviation, 2),
        },
        "tasks": rows,
        "assumptions": [
            "PERT task effort hours are used as elapsed-duration proxies.",
            "Independent branches may run in parallel with unlimited capacity.",
            "No resource leveling, staffing limits, calendars, or holidays are modeled.",
            "The 90% interval uses variance on the expected critical path only.",
            "Uncertainty can change which path is critical; this interval is approximate.",
        ],
    }
