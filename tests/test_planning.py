import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from timez import planning, store


class TestPlanning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = patch.dict(os.environ, TIMEZ_DATA_DIR=tmp.name)
        config.start()
        self.addCleanup(config.stop)
        self.tasks = planning.decompose("Fix login", 2, 4, 6)["tasks"]
        self.fid = store.save_forecast("p", self.tasks, {})

    def plan(self, scope=None):
        return planning.project_plan("p", self.fid, 100, "INR", scope)

    def attempt(self, status, minutes):
        name = self.tasks[0]["name"]
        rid = store.claim_agent_task("p", self.fid, name, "dev", 120)["run_id"]
        start = datetime.fromisoformat(store.get_agent_run_trace(rid)["started_at"])
        with patch.object(store, "_now", return_value=(
            start + timedelta(minutes=minutes)
        ).isoformat()):
            store.finish_agent_run(rid, status)

    def test_phase_conservation(self):
        for goal, kind in [("Build search", "feature"), ("Fix X", "bug"),
                           ("Migrate data", "migration")]:
            result = planning.decompose(goal, 2, 4, 6)
            self.assertEqual(result["template"], kind)
            self.assertEqual(result["expected_hours"], 4)
            self.assertEqual(len(planning.validate(result["tasks"])), 4)
            for key, total in zip(("optimistic_hours", "likely_hours",
                                   "pessimistic_hours"), (2, 4, 6)):
                self.assertAlmostEqual(sum(row[key] for row in result["tasks"]), total)
        with self.assertRaises(ValueError):
            planning.decompose("x", 5, 1, 3)

    def test_retry_and_revision(self):
        self.assertEqual(self.plan()["projected_cost"], "400.00")
        self.attempt("failed", 15)
        failed = self.plan()
        self.assertEqual(failed["failed_hours"], 0.25)
        self.assertEqual(failed["tasks"][0]["status"], "failed_retry")
        self.assertEqual(failed["projected_cost"], "425.00")
        self.attempt("completed", 30)
        completed = self.plan()
        self.assertAlmostEqual(completed["remaining_hours"], 3.2)
        self.assertEqual(completed["projected_cost"], "395.00")
        revision = self.tasks + [dict(name="extra", optimistic_hours=1, likely_hours=1,
                                     pessimistic_hours=1)]
        revised = self.plan(revision)
        self.assertEqual(revised["projected_cost"], "495.00")
        self.assertEqual(revised["critical_path_hours"], 3.2)
        self.assertEqual(self.plan()["projected_cost"], "395.00")
        self.assertEqual(len(store.project_history("p")["forecasts"]), 1)
        self.assertEqual(planning.profile("p", "dev")["run_counts"], {"completed": 1, "failed": 1})
        self.assertFalse(planning.profile("other", "dev")["run_counts"])
        self.assertFalse(planning.profile("p", "other")["run_counts"])

    def test_validation(self):
        for key in ("other", "p"):
            with self.assertRaises(ValueError):
                planning.project_plan(key, self.fid, 100 if key == "other" else -1, "USD")
        with self.assertRaises(ValueError):
            self.plan(self.tasks[1:])
        with self.assertRaises(ValueError):
            self.plan([dict(self.tasks[0], likely_hours=float("nan"))])
        with self.assertRaises(ValueError):
            self.plan([])

    def test_expired_and_changed(self):
        rid = store.claim_agent_task("p", self.fid, self.tasks[0]["name"], "dev", 10)["run_id"]
        start = datetime.fromisoformat(store.get_agent_run_trace(rid)["started_at"])
        with patch.object(store, "_now", return_value=(start + timedelta(minutes=12)).isoformat()):
            self.assertIsNone(self.plan()["projected_cost"])
            self.assertEqual(self.plan()["unmeasured_attempts"], 1)
        store.finish_agent_run(rid, "completed")
        changed = [dict(self.tasks[0], likely_hours=1)] + self.tasks[1:]
        self.assertEqual(self.plan(changed)["tasks"][0]["status"], "changed")
        self.assertEqual(self.plan(self.tasks[:-1])["removed"], [self.tasks[-1]["name"]])

    def test_revised_scope_preserves_existing_legacy_keys(self):
        for name in ("old api ", "x" * 121):
            with self.subTest(name=name):
                tasks = [
                    dict(name=name, optimistic_hours=1, likely_hours=2, pessimistic_hours=3),
                    dict(name="dependent", optimistic_hours=1, likely_hours=1,
                         pessimistic_hours=1, dependencies=[name]),
                ]
                fid = store.save_forecast("legacy", tasks, {})
                run = store.claim_agent_task("legacy", fid, name, "dev", 30)["run_id"]
                store.finish_agent_run(run, "completed")
                revised = tasks + [
                    dict(name="new task", optimistic_hours=1, likely_hours=1, pessimistic_hours=1,
                         dependencies=[name]),
                ]
                plan = planning.project_plan("legacy", fid, 100, "INR", revised)
                self.assertEqual(plan["tasks"][0],
                                 dict(task=name, status="completed", remaining_hours=0))
                self.assertEqual(plan["tasks"][-1]["status"], "added")
                for invalid in ("another ", "y" * 121):
                    with self.assertRaisesRegex(ValueError, "Invalid task name"):
                        planning.project_plan("legacy", fid, 100, "INR",
                                              tasks + [dict(revised[-1], name=invalid)])
                self.assertEqual(store.get_forecast("legacy", fid)["tasks"], tasks)

    def test_dependency_reorder_does_not_restore_completed_effort(self):
        def task(name, dependencies=()):
            return dict(name=name, optimistic_hours=1, likely_hours=1, pessimistic_hours=1,
                        dependencies=list(dependencies))

        tasks = [task("A"), task("B"), task("C", ("A", "B"))]
        fid = store.save_forecast("order", tasks, {})
        rid = store.claim_agent_task("order", fid, "C", "dev", 30)["run_id"]
        start = datetime.fromisoformat(store.get_agent_run_trace(rid)["started_at"])
        with patch.object(store, "_now", return_value=(start + timedelta(minutes=10)).isoformat()):
            store.finish_agent_run(rid, "completed")

        def plan(scope):
            return planning.project_plan("order", fid, 100, "USD", scope)

        baseline = plan(tasks)
        reordered = plan(tasks[:2] + [task("C", ("B", "A"))])
        changed = plan(tasks[:2] + [task("C", ("A",))])
        self.assertEqual(baseline["projected_cost"], "216.67")
        self.assertEqual(reordered["projected_cost"], baseline["projected_cost"])
        self.assertEqual(reordered["tasks"][-1],
                         dict(task="C", status="completed", remaining_hours=0))
        self.assertEqual(changed["projected_cost"], "316.67")
        self.assertEqual(changed["tasks"][-1],
                         dict(task="C", status="changed", remaining_hours=1))
        longer = dict(task("C", ("B", "A")), pessimistic_hours=2)
        self.assertEqual(plan(tasks[:2] + [longer])["tasks"][-1]["status"], "changed")
        self.assertEqual(store.get_forecast("order", fid)["tasks"], tasks)

    def test_finish_during_live_read_has_consistent_status_and_cost(self):
        for status, missing, row_status, remaining, cost in [
            ("completed", False, "completed", 0, "16.67"),
            ("failed", False, "failed_retry", 1, "116.67"),
            ("completed", True, "completed", 0, None),
        ]:
            with self.subTest(status=status, missing=missing):
                task = dict(name="work", optimistic_hours=1, likely_hours=1, pessimistic_hours=1)
                fid = store.save_forecast("race", [task], {})
                rid = store.claim_agent_task("race", fid, "work", "dev", 30)["run_id"]
                start = datetime.fromisoformat(store.get_agent_run_trace(rid)["started_at"])
                read = store.remaining_time

                def finish_then_read(run_id):
                    if missing:
                        with patch.object(store, "_now", return_value=(
                            start + timedelta(minutes=5)
                        ).isoformat()):
                            store.record_agent_event(run_id, "wait_started", {})
                    with patch.object(store, "_now", return_value=(
                        start + timedelta(minutes=10)
                    ).isoformat()):
                        store.finish_agent_run(run_id, status)
                    return read(run_id)

                with patch.object(store, "remaining_time", side_effect=finish_then_read):
                    first = planning.project_plan("race", fid, 100, "USD")
                second = planning.project_plan("race", fid, 100, "USD")
                self.assertEqual(first, second)
                self.assertEqual(first["tasks"],
                                 [dict(task="work", status=row_status, remaining_hours=remaining)])
                self.assertEqual(first["projected_cost"], cost)
                self.assertEqual(first["unmeasured_attempts"], int(missing))
                self.assertAlmostEqual(first["failed_hours"], 1 / 6 if status == "failed" else 0)
