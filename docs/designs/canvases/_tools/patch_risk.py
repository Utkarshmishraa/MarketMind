from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\risk.py")
t = p.read_text(encoding="utf-8")
old_start = t.index("    def risk_today(self) -> dict[str, Any]:")
old_end = t.index('            "guardrails_enabled": on,\n        }', old_start) + len('            "guardrails_enabled": on,\n        }')
t = t[:old_start] + '''    def risk_today(self, daily_budget_rupees: float | None = None) -> dict[str, Any]:
        """Read-only snapshot for the page's top-bar meter (no decision). T-400: there is no rupee ceiling; the meter's
        scale is the computed daily budget (daily R x 1R from Kite start-of-day cash) when the caller passes it, else
        null (the status strip reads GET /api/orchestrator/risk-day). The trades guardrail is ADVISORY (D-006).
        `available` is False until the Trade Tracker's day state was read (never shows a clean day as fact)."""
        stats = self.daily_stats()
        from orchestrator import guardrails
        guard = guardrails.load()
        on = guard.get("enabled") is True
        def limit(key):
            value = guard.get(key) if on else None
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None
        max_trades = limit("trades_per_day")
        budget = daily_budget_rupees if isinstance(daily_budget_rupees, (int, float)) and not isinstance(
            daily_budget_rupees, bool) and daily_budget_rupees > 0 else None
        available = not self._day_state_unavailable
        used = float(stats.daily_loss_rupees) if available and self._daily_rupees_reported else None
        trades = int(stats.trades_taken) if available else None
        pct = lambda a, b: round(100.0 * a / b, 1) if a is not None and b else None
        return {
            "available": available,
            "date": stats.date,
            "daily_loss_rupees": used,
            "daily_budget_rupees": budget,
            "daily_loss_pct": pct(used, budget),
            "trades_taken": trades,
            "max_trades_per_day": int(max_trades) if max_trades is not None else None,
            "enforcement": "ADVISORY",
            "guardrails_enabled": on,
        }''' + t[old_end:]
p.write_text(t, encoding="utf-8")
print("ok")
