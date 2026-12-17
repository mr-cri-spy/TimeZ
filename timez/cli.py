"""CLI for TimeZ PERT estimates."""
import argparse
import json
from pathlib import Path
from .estimator import Task, estimate

def main():
    parser = argparse.ArgumentParser(description="Estimate project effort using PERT.")
    parser.add_argument("input", type=Path, help="JSON file with a tasks array")
    parser.add_argument("--contingency", type=float, default=0.15)
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding="utf-8"))
    tasks = [Task(name=row["name"], optimistic_hours=float(row["optimistic_hours"]),
        likely_hours=float(row["likely_hours"]), pessimistic_hours=float(row["pessimistic_hours"]),
        risk=float(row.get("risk", 0)), uncertainty=float(row.get("uncertainty", 0)),
        dependencies=tuple(row.get("dependencies", []))) for row in data["tasks"]]
    print(json.dumps(estimate(tasks, args.contingency).to_dict(), indent=2))

if __name__ == "__main__":
    main()
