import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from timez import operations, store


class TestOperations(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = patch.dict(os.environ, TIMEZ_DATA_DIR=tmp.name)
        config.start()
        self.addCleanup(config.stop)
        self.tasks = [dict(name=name, optimistic_hours=n, likely_hours=n, pessimistic_hours=n,
                           dependencies=deps) for name, n, deps in [
            ("api", 4, []), ("ui", 3, []), ("test", 2, ["api", "ui"])]]
        self.fid = store.save_forecast("p", self.tasks, {})
        self.deadline = datetime.now(timezone.utc) + timedelta(hours=7)

    def view(self, agents=("A", "B"), deadline=None):
        return operations.overview("p", self.fid, agents, 10, "USD",
                                   (deadline or self.deadline).isoformat())

    def test_capacity(self):
        parallel = self.view()
        self.assertEqual(parallel["risk"], "on_track")
        self.assertEqual(parallel["allocation"]["duration"], 6)
        self.assertEqual(parallel["allocation"]["assignments"][-1]["start"], 4)
        self.assertEqual(self.view(["A"])["risk"], "late")
        self.assertEqual(self.view(["A"])["allocation"]["duration"], 9)
        self.assertEqual(self.view(deadline=self.deadline - timedelta(minutes=45))["risk"],
                         "at_risk")
        for agents in [[], ["a", "a"]]:
            with self.assertRaises(ValueError):
                self.view(agents)
        with self.assertRaises(ValueError):
            self.view(deadline=self.deadline.replace(tzinfo=None))
        page = operations.render(self.view(["<script>", "b"]))
        self.assertNotIn("<script>", page)

    def test_usage_and_restore(self):
        run = store.claim_agent_task("p", self.fid, "api", "B", 120)["run_id"]
        self.assertEqual(self.view()["allocation"]["assignments"][0]["agent"], "B")
        with self.assertRaises(ValueError):
            self.view(["A"])
        payload = dict(request_id="1", model="demo", input_tokens=1000, output_tokens=500,
                       input_per_million=2, output_per_million=4, currency="USD")

        def record(**changes):
            return store.record_agent_event(run, "token_usage", dict(payload, **changes))

        self.assertEqual(record(), record())
        with self.assertRaises(ValueError):
            record(input_tokens=1001)
        with self.assertRaises(ValueError):
            record(request_id="2", input_tokens=-1)
        record(request_id="2", currency="INR")
        store.finish_agent_run(run, "failed")
        self.assertEqual(self.view()["usage"]["costs"], {"USD": "0.004", "INR": "0.004"})
        self.assertEqual(operations.usage("other", self.fid)["requests"], 0)
        backup = store.project_history("p")
        store.import_project_history("copy", backup)
        copy = store.latest_forecast("copy")
        self.assertEqual(operations.usage("copy", copy["id"])["requests"], 2)
        backup["agent_events"].append(
            next(e for e in backup["agent_events"] if e["event_type"] == "token_usage")
        )
        with self.assertRaises(ValueError):
            store.import_project_history("bad", backup)
        self.assertIsNone(store.latest_forecast("bad"))

    def test_usage_request_id_with_nul_on_legacy_sqlite(self):
        # SQLite 3.40's json_extract truncates strings at embedded NUL.
        # Emulate that extraction on newer SQLite to keep the regression portable.
        import json
        from unittest.mock import patch

        connect = store._connect

        def legacy_connect():
            con = connect()
            con.create_function(
                "json_extract", 2,
                lambda payload, path: json.loads(payload)["request_id"].split("\0", 1)[0],
            )
            return con

        with patch.object(store, "_connect", legacy_connect):
            self.check_usage_request_id_with_nul()

    def test_usage_request_id_with_nul_on_native_sqlite(self):
        self.check_usage_request_id_with_nul()

    def check_usage_request_id_with_nul(self):
        run = store.claim_agent_task("p", self.fid, "api", "B", 120)["run_id"]
        payload = dict(model="demo", input_tokens=1000, output_tokens=500,
                       input_per_million=2, output_per_million=4, currency="USD")

        def record(request_id, **changes):
            return store.record_agent_event(
                run, "token_usage", dict(payload, request_id=request_id, **changes)
            )

        first = record("a\0b")
        self.assertEqual(first, record("a\0b"))
        with self.assertRaisesRegex(ValueError, "Conflicting usage"):
            record("a\0b", input_tokens=1001)
        prefix = record("a")
        other = record("a\0c")
        self.assertEqual(len({first["event_id"], prefix["event_id"], other["event_id"]}), 3)
        self.assertEqual(prefix, record("a"))
        self.assertEqual(other, record("a\0c"))
        self.assertEqual(self.view()["usage"]["costs"], {"USD": "0.012"})
        store.import_project_history("copy", store.project_history("p"))
        copy = store.latest_forecast("copy")
        self.assertEqual(operations.usage("copy", copy["id"])["requests"], 3)
