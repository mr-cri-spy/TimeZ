import json
import os
import unittest
from unittest.mock import patch

from timez import insights


class TestInsights(unittest.TestCase):
    def test_matching_and_validation(self):
        rows = [(i, 1, 1.5, "build login form") for i in range(12)]
        rows += [(13, 1, 10, "build logout form"), (14, 10, 1, "build login form")]
        with patch.object(insights.store, "active_history", return_value=rows) as history:
            result = insights.similar("client", "build login form UI", "worker", 1)
            history.assert_called_once_with("client", "worker")
            self.assertEqual(result["similar_count"], 12)
            self.assertEqual(result["recommended_hours"], 1.5)
            rows[8:12] = [(i, 1, 1, "build login form") for i in range(8, 12)]
            result = insights.similar("client", "build login form UI", "worker", 1)
            self.assertEqual(result["recommended_hours"], 1)
            self.assertEqual(result["reason"], "no_clear_improvement")
            self.assertEqual(insights.similar("p", "unrelated", "w", 1)["sample_count"], 0)
            with self.assertRaises(ValueError):
                insights.similar("p", "task", "w", float("nan"))

    def test_monthly_and_escaping(self):
        rows = [("2026-12-01", 1, 2, "hidden"), ("2026-11-01", 2, 1, "hidden")]
        with patch.object(insights.store, "active_history", return_value=rows):
            data = insights.dashboard("<script>")
            self.assertEqual(data["overall"]["mae_seconds"], 3600)
            self.assertEqual(data["overall"]["bias_seconds"], 0)
            self.assertEqual(data["monthly"]["2026-12"]["median_error_pct"], 50)
            page = insights.render(data)
            self.assertNotIn("<script>", page)
            self.assertNotIn("hidden", page)
            rows.clear()
            self.assertIn("No eligible runs", insights.render(insights.dashboard("empty")))

    @patch.dict(os.environ, TIMEZ_GITHUB_REPOSITORY="owner/sample", TIMEZ_GITHUB_PROJECT="p",
                TIMEZ_GITHUB_TOKEN="fixture")
    @patch("timez.insights.http.client.HTTPSConnection")
    def test_github_scope_and_retries(self, client):
        self.assertEqual(insights.github("other")["status"], "disabled")
        with patch.dict(os.environ, TIMEZ_GITHUB_REPOSITORY="x/../evil"):
            self.assertEqual(insights.github("p")["status"], "invalid_repository")
        client.assert_not_called()
        response = client.return_value.getresponse.return_value
        response.status = 200
        row = dict(status="completed", conclusion="success", id=1,
                   run_started_at="2026-01-01T12:00:00Z", updated_at="2026-01-01T12:02:00Z")
        runs = [row, row, {}, dict(row, id=2, status="queued"), dict(row, id=3, updated_at="bad")]
        response.read.return_value = json.dumps({"workflow_runs": runs}).encode()
        result = insights.github("p")
        client.assert_called_once_with("api.github.com", timeout=5)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(result["median_elapsed_seconds"], 120)
        self.assertNotIn("fixture", str(result))
        response.status = 302
        self.assertEqual(insights.github("p")["status"], "unavailable")
        client.return_value.request.side_effect = TimeoutError()
        self.assertEqual(insights.github("p")["status"], "unavailable")
