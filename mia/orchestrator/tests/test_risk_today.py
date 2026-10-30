"""Polish (6 Oct): the additive `risk_today` block that feeds the top-bar loss / trades meter."""
from __future__ import annotations

import unittest
from datetime import datetime

from orchestrator.ideas.risk_gate import DayRiskMeter


class RiskTodayTests(unittest.TestCase):
    def test_unavailable_until_tracker_state_is_read(self) -> None:
        block = DayRiskMeter().risk_today()
        self.assertFalse(block["available"])
        self.assertIsNone(block["daily_loss_rupees"])
        self.assertIsNone(block["trades_taken"])
        # T-400: no guardrail rupee limit; the meter scale is the computed daily budget when passed, else null
        self.assertIsNone(block["daily_budget_rupees"])
        self.assertNotIn("daily_loss_limit_rupees", block)
        # D-32 (user, 9 Oct 2026): guardrails on, so the advisory trades-per-day limit is shown (still never a gate)
        from orchestrator import guardrails
        cfg = guardrails.load()
        self.assertEqual(block["max_trades_per_day"], cfg["trades_per_day"] if cfg["enabled"] else None)
        self.assertEqual(block["enforcement"], "ADVISORY")

    def test_reports_counters_and_percentage(self) -> None:
        engine = DayRiskMeter()
        engine.sync_daily_state({
            "trade_date": engine.daily_stats().date, "trades_taken": 3, "consecutive_losses": 1,
            "daily_loss_premium_points": 10.0, "daily_loss_rupees": 1500.0})
        block = engine.risk_today()
        self.assertTrue(block["available"])
        self.assertEqual(block["daily_loss_rupees"], 1500.0)
        self.assertIsNone(block["daily_loss_pct"])         # no daily budget passed: no percentage
        self.assertEqual(engine.risk_today(daily_budget_rupees=9000.0)["daily_loss_pct"], 16.7)
        self.assertEqual(block["trades_taken"], 3)


if __name__ == "__main__":
    unittest.main()


class StatusPayloadTests(unittest.TestCase):
    def test_status_carries_risk_today_additively(self) -> None:
        import tempfile
        from pathlib import Path
        from fastapi.testclient import TestClient
        from orchestrator.api import create_app
        from orchestrator.storage import Repository
        from orchestrator.tests.test_runtime import make_settings
        with tempfile.TemporaryDirectory() as directory:
            settings = make_settings(Path(directory) / "risk-today.sqlite3")
            repository = Repository(settings.database_path)
            repository.initialize()
            with TestClient(create_app(settings, repository)) as client:
                body = client.get("/api/orchestrator/status").json()
        self.assertIn("nifty_context", body)                  # T-2144: the provider rows retired with the engine
        block = body["risk_today"]
        self.assertEqual(set(block), {"available", "date", "daily_loss_rupees", "daily_budget_rupees", "daily_loss_pct",
                                      "trades_taken", "max_trades_per_day", "enforcement", "guardrails_enabled"})
