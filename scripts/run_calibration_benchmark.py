"""Run deterministic calibration-metric checks against a synthetic fixture."""
from __future__ import annotations

import json
from pathlib import Path

from timez.calibration import evaluate_calibration

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    fixture = json.loads(
        (ROOT / "benchmarks" / "calibration_synthetic_v1.json").read_text(encoding="utf-8")
    )
    result = evaluate_calibration(fixture["samples"])
    print(json.dumps({
        "dataset": fixture["dataset"],
        "description": fixture["description"],
        "metrics": result,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
