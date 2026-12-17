import pytest
from timez.estimator import Task, estimate

def test_pert_expected_and_bounds():
    result = estimate([Task("api", 2, 4, 8)])
    assert result.expected_hours == pytest.approx(4.33, abs=.01)
    assert result.optimistic_hours == 2
    assert result.pessimistic_hours == 8

def test_risk_increases_contingency():
    low = estimate([Task("a", 1, 2, 3)])
    high = estimate([Task("a", 1, 2, 3, risk=1, uncertainty=1)])
    assert high.contingency_hours > low.contingency_hours
    assert high.risk_level == "high"

@pytest.mark.parametrize("task", [Task("x", 4, 2, 8), Task("x", -1, 2, 8)])
def test_invalid_durations(task):
    with pytest.raises(ValueError):
        estimate([task])

def test_unknown_dependency_and_duplicates():
    with pytest.raises(ValueError):
        estimate([Task("a", 1, 2, 3, dependencies=("missing",))])
    with pytest.raises(ValueError):
        estimate([Task("a", 1, 2, 3), Task("a", 1, 2, 3)])

def test_empty_and_invalid_contingency():
    with pytest.raises(ValueError):
        estimate([])
    with pytest.raises(ValueError):
        estimate([Task("a", 1, 2, 3)], 2)
\n
def test_rejects_dependency_cycles():
    with pytest.raises(ValueError, match="cycle"):
        estimate([
            Task("a", 1, 2, 3, dependencies=("b",)),
            Task("b", 1, 2, 3, dependencies=("a",)),
        ])

def test_rejects_non_finite_numbers():
    with pytest.raises(ValueError):
        estimate([Task("nan", float("nan"), 2, 3)])
