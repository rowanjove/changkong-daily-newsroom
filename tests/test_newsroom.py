from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from audits.check_publish_gates import audit_report
from scripts.pipeline.pipeline_runner import run_pipeline
from scripts.pipeline.policy_loader import load_policy
from scripts.pipeline.editorial import finalize_edition, calculate_content_hash


class Newsroom(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.policy = load_policy()

    def run_inbox(self, value):
        path = self.folder / "inbox.json"
        path.write_text(json.dumps(value), encoding="utf8")
        return run_pipeline(path, self.folder)["final_report"]

    def test_mock_edition(self):
        path = Path(__file__).resolve().parents[1] / "fixtures/mock_inbox.json"
        data = run_pipeline(path, self.folder)
        self.assertTrue(audit_report(data["final_report"], self.policy))
        verified = {r["event_id"]: r["raw_event"] for r in data["verified_results"] if r["status"] == "VERIFIED"}
        public = data["final_report"]["public_data"]
        stories = [s for group in public["desks"].values() for s in group]
        self.assertTrue(stories)
        for story in stories + [public["lead_story"]] + public["side_stories"]:
            original = verified[story["event_id"]]
            for key in ("title", "summary", "desk"):
                self.assertEqual(story[key], original[key])
            self.assertNotIn("raw_event", story)

    def test_empty_inbox_does_not_invent_stories_or_trends(self):
        for inbox in ([], {"candidates": []}):
            public = self.run_inbox(inbox)["public_data"]
            self.assertIsNone(public["lead_story"])
            for key in ("trends", "tomorrow", "forecast_summary", "side_stories"):
                self.assertFalse(public[key])

    def test_non_verified_claims_never_become_headlines(self):
        for state in ("REJECTED", "WATCHLIST"):
            report = finalize_edition([{"status": state, "news_importance": 100,
                                       "raw_event": {"title": "unverified"}}],
                                      self.policy, "2026-01-01", "demo")
            self.assertIsNone(report["public_data"]["lead_story"])
            self.assertFalse(any(report["public_data"]["desks"].values()))

    def test_invalid_input(self):
        for value in (None, {}, {"candidates": {}}, [None], [{}], [{"event_id": 1}]):
            with self.assertRaises(ValueError):
                self.run_inbox(value)

    def test_audit_detects_edits_even_with_original_hash(self):
        report = self.run_inbox([])
        report["public_data"]["forecast_summary"] = "changed after review"
        self.assertFalse(audit_report(report, self.policy))

    def test_wrong_schema_and_internal_fields(self):
        report = self.run_inbox([])
        self.assertFalse(audit_report(dict(report, schema_version=1), self.policy))
        public = report["public_data"]
        public.pop("content_hash")
        public["agent_note"] = "internal"
        report["content_hash"] = public["content_hash"] = calculate_content_hash(public)
        self.assertFalse(audit_report(report, self.policy))
