import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from timez import store
from timez.timing import measure, recommend


class TimingTests(unittest.TestCase):
    def test_nested_wait_and_approval(self):
        def stamp(n):
            return f"2026-01-01T00:00:{n:02d}+00:00"

        result = measure(stamp(0), stamp(50), [
            ("wait_started", stamp(5)), ("approval_requested", stamp(10)),
            ("approval_resolved", stamp(20)), ("wait_ended", stamp(30)),
        ])
        self.assertEqual(result, dict(active_seconds=25, wait_seconds=15,
                                      approval_seconds=10, elapsed_seconds=50, valid=True))
        for kind in ["wait_started", "approval_resolved"]:
            self.assertFalse(measure(stamp(0), stamp(30), [(kind, stamp(5))])["valid"])
        self.assertFalse(measure(stamp(5), stamp(0), [])["valid"])

    def test_validation_and_caps(self):
        rows = [(i, 1, 3) for i in range(12)]
        self.assertEqual(recommend(rows[:11], 1)["factor"], 1)
        self.assertEqual(recommend(rows, 1)["factor"], 2)
        changed = rows[:8] + [(i, 1, 1) for i in range(8, 12)]
        self.assertEqual(recommend(changed[::-1], 1)["factor"], 1)
        self.assertEqual(recommend([(i, 1, 0.1) for i in range(12)], 1)["factor"], 0.5)

    def test_local_history_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, TIMEZ_DATA_DIR=tmp):
            task = dict(name="build", optimistic_hours=1, likely_hours=1, pessimistic_hours=1)
            for i in range(12):
                forecast = store.save_forecast("p", [task], {})
                run = store.claim_agent_task("p", forecast, "build", "a", 180)["run_id"]
                start = datetime.fromisoformat(store.get_agent_run_trace(run)["started_at"])
                with patch.object(store, "_now", return_value=(
                    start + timedelta(minutes=90, seconds=i)
                ).isoformat()):
                    result = store.finish_agent_run(run, "completed")
                self.assertTrue(result["timing"]["eligible"])
                with self.assertRaises(ValueError):
                    store.finish_agent_run(run, "completed")
            report = store.suggest_duration("p", "build", "a", 1)
            self.assertEqual(report["validation_count"], 4)
            self.assertAlmostEqual(report["factor"], 1.5, places=2)
            self.assertFalse(store.actuals_for_project("p"))
            for args in [("q", "build", "a"), ("p", "test", "a"), ("p", "build", "b")]:
                self.assertEqual(store.suggest_duration(*args, 1)["sample_count"], 0)
            with self.assertRaises(ValueError):
                store.suggest_duration("p", "build", "a", float("nan"))
            self.assertIn("timing", json.dumps(store.project_history("p")))
            retry = store.claim_agent_task("p", forecast, "build", "a", 30)["run_id"]
            self.assertFalse(store.finish_agent_run(retry, "failed")["timing"]["eligible"])
            self.assertEqual(store.suggest_duration("p", "build", "a", 1)["sample_count"], 11)

    def test_expired_run(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, TIMEZ_DATA_DIR=tmp):
            task = dict(name="build", optimistic_hours=1, likely_hours=1, pessimistic_hours=1)
            fid = store.save_forecast("p", [task], {})
            run = store.claim_agent_task("p", fid, "build", "a", 1)["run_id"]
            later = datetime.now(timezone.utc) + timedelta(minutes=5)
            with patch.object(store, "_now", return_value=later.isoformat()):
                self.assertFalse(store.finish_agent_run(run, "completed")["timing"]["eligible"])
