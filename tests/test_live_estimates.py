import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from timez import repository, store


class TestLive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config = patch.dict(os.environ, TIMEZ_REPO_ROOT=tmp.name,
                            TIMEZ_DATA_DIR=tmp.name + "/.data")
        config.start()
        self.addCleanup(config.stop)

    def test_inventory(self):
        for name in ("tests/test_x.py", "src/x.py", "migrations/a.sql", ".secret/a.go",
                     "node_modules/a.js", "pyproject.toml"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.touch()
        (self.root / "linked").symlink_to(self.root / ".secret", target_is_directory=True)
        result = repository.inventory(["src/x.py", "migrations/a.sql"])
        self.assertEqual(result["languages"], {"Python": 2, "SQL": 1})
        self.assertEqual(result["test_files"], 1)
        self.assertEqual(result["complexity"], "high")
        self.assertEqual(repository.inventory(["src/x.py"])["complexity"], "low")
        self.assertEqual(repository.inventory(["missing"])["complexity"], "unknown")
        self.assertTrue(repository.inventory(limit=1)["partial"])
        for bad in ["../x", "/etc/passwd", ".secret/a.go", "C:/x"]:
            with self.assertRaises(ValueError):
                repository.inventory([bad])
        with patch.dict(os.environ, TIMEZ_REPO_ROOT=""):
            with self.assertRaises(ValueError):
                repository.inventory()

    def claim(self):
        task = dict(name="run", optimistic_hours=1, likely_hours=2, pessimistic_hours=3)
        fid = store.save_forecast("demo", [task], {})
        self.run_id = store.claim_agent_task("demo", fid, "run", "agent", 180)["run_id"]
        self.start = datetime.fromisoformat(store.get_agent_run_trace(self.run_id)["started_at"])

    def clock(self, seconds):
        return patch.object(store, "_now", return_value=(
            self.start + timedelta(seconds=seconds)).isoformat())

    def test_progress_wait_and_overrun(self):
        self.claim()
        with self.clock(60):
            self.assertEqual(store.remaining_time(self.run_id)["remaining_seconds"], 7140)
            store.record_agent_event(self.run_id, "progress", {"percent": 25})
        with self.clock(90):
            store.record_agent_event(self.run_id, "wait_started", {})
        with self.clock(190):
            result = store.remaining_time(self.run_id)
            self.assertEqual(result["remaining_seconds"], 150)
            self.assertEqual(result["status"], "waiting")
            store.record_agent_event(self.run_id, "wait_ended", {})
            store.record_agent_event(self.run_id, "progress", {"percent": True})
        with self.clock(200):
            self.assertEqual(store.remaining_time(self.run_id)["remaining_seconds"], 140)
        with self.clock(400):
            self.assertIsNone(store.remaining_time(self.run_id)["remaining_seconds"])
            store.record_agent_event(self.run_id, "progress", {"percent": 100})
            self.assertEqual(store.remaining_time(self.run_id)["status"], "awaiting_finish")
            store.finish_agent_run(self.run_id, "completed")
            self.assertEqual(store.remaining_time(self.run_id)["remaining_seconds"], 0)

    def test_expiry_and_unknown(self):
        self.claim()
        with self.clock(10800):
            self.assertEqual(store.remaining_time(self.run_id)["status"], "expired")
        with self.assertRaises(ValueError):
            store.remaining_time("unknown")
