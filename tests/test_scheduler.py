import pytest

from timez.estimator import Task
from timez.scheduler import schedule


def test_critical_path_finds_longest_dependency_chain():
    tasks = [
        Task("deploy", 1, 1, 1, dependencies=("api", "docs")),
        Task("api", 2, 2, 2, dependencies=("plan",)),
        Task("docs", 2, 2, 2, dependencies=("plan",)),
        Task("plan", 1, 2, 3),
    ]
    result = schedule(tasks)
    assert result["expected_effort_hours"] == 7.0
    assert result["expected_critical_path_hours"] == 5.0
    assert result["critical_path"] == ["plan", "api", "deploy"]
    rows = {row["task_name"]: row for row in result["tasks"]}
    assert rows["docs"]["slack_hours"] == 0.0
    assert rows["docs"]["critical"] is True
    assert rows["api"]["critical"] is True


def test_parallel_branches_have_slack():
    result = schedule([
        Task("finish", 1, 1, 1, dependencies=("short", "long")),
        Task("short", 2, 2, 2, dependencies=("start",)),
        Task("long", 4, 4, 4, dependencies=("start",)),
        Task("start", 1, 2, 3),
    ])
    rows = {row["task_name"]: row for row in result["tasks"]}
    assert result["expected_critical_path_hours"] == 7.0
    assert rows["short"]["slack_hours"] == 2.0
    assert rows["long"]["slack_hours"] == 0.0


def test_schedule_rejects_cycles_and_missing_dependencies():
    with pytest.raises(ValueError, match="cycle"):
        schedule([
            Task("a", 1, 1, 1, dependencies=("b",)),
            Task("b", 1, 1, 1, dependencies=("a",)),
        ])
    with pytest.raises(ValueError, match="Unknown dependencies"):
        schedule([Task("a", 1, 1, 1, dependencies=("missing",))])
