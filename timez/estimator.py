"""Transparent PERT-style estimation; standard-library only."""
from dataclasses import asdict, dataclass
from math import isfinite, sqrt
from typing import Iterable

@dataclass(frozen=True)
class Task:
    name: str
    optimistic_hours: float
    likely_hours: float
    pessimistic_hours: float
    risk: float = 0.0
    uncertainty: float = 0.0
    dependencies: tuple[str, ...] = ()

    def validate(self):
        values = (self.optimistic_hours, self.likely_hours, self.pessimistic_hours)
        if not self.name.strip():
            raise ValueError("Task name must not be empty")
        if any(not isfinite(v) or v < 0 for v in values):
            raise ValueError("Durations must be non-negative")
        if not self.optimistic_hours <= self.likely_hours <= self.pessimistic_hours:
            raise ValueError("Require optimistic <= likely <= pessimistic")
        if (\n            not isfinite(self.risk)\n            or not isfinite(self.uncertainty)\n            or not 0 <= self.risk <= 1\n            or not 0 <= self.uncertainty <= 1\n        ):
            raise ValueError("risk and uncertainty must be between 0 and 1")

@dataclass(frozen=True)
class Estimate:
    task_count: int
    optimistic_hours: float
    expected_hours: float
    pessimistic_hours: float
    standard_deviation_hours: float
    confidence_low_hours: float
    confidence_high_hours: float
    contingency_hours: float
    risk_level: str
    assumptions: tuple[str, ...]

    def to_dict(self):
        return asdict(self)

def estimate(tasks: Iterable[Task], contingency_rate: float = 0.15) -> Estimate:
    items = tuple(tasks)
    if not items:
        raise ValueError("At least one task is required")
    if not 0 <= contingency_rate <= 1:
        raise ValueError("contingency_rate must be between 0 and 1")
    names = [t.name for t in items]
    if len(set(names)) != len(names):
        raise ValueError("Task names must be unique")
    known = set(names)
    for task in items:
        task.validate()
        missing = set(task.dependencies) - known
        if missing:
            raise ValueError(f"Unknown dependencies for {task.name}: {sorted(missing)}")
        if task.name in task.dependencies:
            raise ValueError(f"Task {task.name} cannot depend on itself")
    visiting = set()
    visited = set()
    graph = {t.name: t.dependencies for t in items}
    def visit(name):
        if name in visiting:
            raise ValueError("Dependency cycle detected")
        if name in visited:
            return
        visiting.add(name)
        for dependency in graph[name]:
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
    for name in names:
        visit(name)
    optimistic = sum(t.optimistic_hours for t in items)
    expected = sum((t.optimistic_hours + 4*t.likely_hours + t.pessimistic_hours)/6 for t in items)
    pessimistic = sum(t.pessimistic_hours for t in items)
    variance = sum(((t.pessimistic_hours-t.optimistic_hours)/6)**2 for t in items)
    sd = sqrt(variance)
    risk = sum(t.risk*.6 + t.uncertainty*.4 for t in items)/len(items)
    contingency = expected * contingency_rate * (1 + risk)
    return Estimate(len(items), round(optimistic,2), round(expected,2), round(pessimistic,2),
        round(sd,2), round(max(0,expected-1.645*sd),2), round(expected+1.645*sd,2),
        round(contingency,2), "high" if risk >= .67 else "medium" if risk >= .34 else "low",
        ("PERT expected effort = (O + 4M + P) / 6.",
         "Approximate normal 90% interval; not statistically calibrated.",
         "Hours are additive effort, not elapsed calendar time.",
         "Dependencies are validated; critical-path scheduling is not inferred.",
         "Contingency scales with declared risk and uncertainty."))
