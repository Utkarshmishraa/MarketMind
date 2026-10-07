from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\premarket_plan.py")
t = p.read_text(encoding="utf-8")
start = t.index("def risk_block(risk: dict | None, budget: dict | None, guard: dict | None = None) -> dict:")
end = t.index("# -- (c) calendar flags")
t = t[:start] + '''def risk_block(risk: dict | None, budget: dict | None, guard: dict | None = None) -> dict:
    """T-400: the risk budget in words. 1R and the daily budget are COMPUTED (Kite start-of-day cash x your settings);
    there is no rupee ceiling. The trades-per-day and cooldown guardrails (config/guardrails.yaml, default off) are
    ADVISORY only and shown only when on (D-006). Unknown -> null with a reason, never a number."""
    if guard is None:
        from orchestrator import guardrails
        guard = guardrails.load()
    on = isinstance(guard, dict) and guard.get("enabled") is True
    g = guard if on else {}
    allowed = g.get("trades_per_day")
    cooldown = _num(g.get("cooldown_after_loss_minutes"))
    b = budget or {}
    equity, one_r, daily = _num(b.get("equity")), _num(b.get("one_r")), _num(b.get("daily_budget_rupees"))
    unavailable = b.get("unavailable") if isinstance(b.get("unavailable"), dict) else {}
    off = "personal guardrails are off (config/guardrails.yaml; ADVISORY only, never a gate)"
    out = {"trades_allowed_per_day": allowed if isinstance(allowed, int) and not isinstance(allowed, bool) else None,
           "max_open_trades": None, "max_consecutive_losses": None, "guardrails_enabled": on,
           "equity": equity, "equity_source": b.get("equity_source") if equity else None,
           "risk_pct": _num(b.get("risk_pct")) if equity else None, "one_r_rupees": one_r,
           "daily_limit_r": _num(b.get("daily_limit_r")), "daily_budget_rupees": daily,
           "risk_pct_confirmed": b.get("confirmed") if b else None,
           "your_setting": b.get("your_setting") if b else None}
    why_base = unavailable.get("base") or "Kite margins not read yet"
    out = _reasoned(out, {
        "trades_allowed_per_day": off, "max_open_trades": "not a rule (D-006)",
        "max_consecutive_losses": "not a rule (D-006)", "equity": why_base, "equity_source": why_base,
        "risk_pct": unavailable.get("risk_pct") or why_base, "one_r_rupees": unavailable.get("one_r") or why_base,
        "daily_limit_r": unavailable.get("daily_limit_r") or "daily_limit_r not set",
        "daily_budget_rupees": unavailable.get("daily_budget_rupees") or why_base,
        "risk_pct_confirmed": "risk budget not available", "your_setting": "risk budget not available"})
    parts = []
    if one_r is not None and out["risk_pct"] is not None:
        parts.append(f"1R {_rs(one_r)} ({out['risk_pct']:g} % of Kite start-of-day cash {_rs(equity)}).")
    else:
        parts.append(f"1R: UNAVAILABLE ({out['reasons'].get('one_r_rupees')}).")
    if daily is not None and out["daily_limit_r"] is not None:
        parts.append(f"Daily budget {_rs(daily)} ({out['daily_limit_r']:g} R); advisory, nothing is blocked.")
    else:
        parts.append(f"Daily budget: UNAVAILABLE ({out['reasons'].get('daily_budget_rupees')}).")
    advisory = []
    if out["trades_allowed_per_day"] is not None:
        advisory.append(f"{out['trades_allowed_per_day']} trades in a day")
    if cooldown is not None:
        advisory.append(f"a new trade within {cooldown:g} min of a loss")
    if advisory:
        parts.append("Advisory guardrails (warn only, never block): " + "; ".join(advisory) + ".")
    out["words"] = " ".join(parts)
    return out


''' + t[end:]
p.write_text(t, encoding="utf-8")
print("ok")
