"""Unit tests for TrialDiff snapshot diffing, clinical impact rules, sponsor filtering, and budget caps."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from clinical_analyzer import analyze_snapshot_diff
from database import Database
from tickers import UNIVERSE_BY_TICKER, sponsor_matches_company


class TestTrialDiffEngine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(db_path=Path(self._tmp.name) / "test.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_detects_delay_enrollment_cut_status_halt_and_endpoint_change(self) -> None:
        old_trial = {
            "nct_id": "NCT99999999",
            "ticker": "VKTX",
            "phase": "PHASE3",
            "overall_status": "RECRUITING",
            "enrollment_count": 400,
            "primary_completion_date": "2027-03-01",
            "last_update_post_date": "2026-11-01",
            "conditions": ["MASH"],
            "interventions": [{"name": "VK2809"}],
            "primary_outcomes": [{"measure": "Histologic resolution of MASH at 52 weeks"}],
            "why_stopped": None,
        }
        new_trial = {
            **old_trial,
            "overall_status": "SUSPENDED",
            "enrollment_count": 280,
            "primary_completion_date": "2027-09-15",
            "last_update_post_date": "2026-12-28",
            "primary_outcomes": [{"measure": "Liver fat reduction by MRI-PDFF at 24 weeks"}],
            "why_stopped": "Pending DSMB safety review",
        }
        diffs = analyze_snapshot_diff(old_trial, new_trial, db=self.db)
        types = {d["diff_type"] for d in diffs}
        self.assertIn("STATUS_CHANGE", types)
        self.assertIn("PRIMARY_COMPLETION_SHIFT", types)
        self.assertIn("ENROLLMENT_REVISION", types)
        self.assertIn("PRIMARY_ENDPOINT_AMENDMENT", types)

        status_diff = next(d for d in diffs if d["diff_type"] == "STATUS_CHANGE")
        self.assertEqual(status_diff["severity"], "CRITICAL")
        self.assertEqual(status_diff["catalyst_direction"], "BEARISH_RISK")
        self.assertIn("DSMB", status_diff["clinical_summary"])

    def test_hard_spend_guardrail_blocks_over_budget(self) -> None:
        self.assertTrue(self.db.can_spend_llm(0.002))
        # Record spend up to daily cap ($0.25 default)
        self.db.record_llm_spend("google-genai", "gemini-3.5-flash-lite", 100000, 100000, 0.25)
        self.assertFalse(self.db.can_spend_llm(0.001))
        summary = self.db.get_spend_summary()
        self.assertTrue(summary["budget_locked"])

    def test_strict_sponsor_matching_blocks_academic_noise(self) -> None:
        moderna = UNIVERSE_BY_TICKER["MRNA"]
        self.assertTrue(sponsor_matches_company("ModernaTX, Inc.", moderna))
        self.assertFalse(sponsor_matches_company("Harvard Medical School", moderna))

    def test_watchlist_create_and_self_serve_cancel(self) -> None:
        sub = self.db.upsert_watchlist("trader@example.com", ["MRNA", "VKTX"], plan="pro")
        self.assertTrue(sub["active"])
        self.assertEqual(len(self.db.get_active_watchlists()), 1)
        cancelled = self.db.cancel_watchlist(sub["cancel_token"])
        self.assertTrue(cancelled)
        self.assertEqual(len(self.db.get_active_watchlists()), 0)


if __name__ == "__main__":
    unittest.main()
