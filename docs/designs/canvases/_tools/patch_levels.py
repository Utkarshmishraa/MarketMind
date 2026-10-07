from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\ideas\levels.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


start = t.index("def risk_block(entry: float, stop: float, targets: list[float], quantity: int, lot_size: int, risk: dict,")
end = t.index("def compute(req: dict, *, ctx: DailyContext | None, spot: float | None, spot_source: str | None,")
t = t[:start] + '''def risk_block(entry: float, stop: float, targets: list[float], quantity: int, lot_size: int, risk: dict,
               version: str | None, one_r: float | None = None, one_r_reason: str | None = None) -> dict:
    """The idea gate's reward:risk check for the whole position and the size against 1R (T-400: the guardrail rupee
    test values are removed; the per-trade figure is the computed 1R, Kite start-of-day cash x your risk_pct)."""
    lots = quantity / lot_size
    subject = {"entry": entry, "stop": stop, "targets": targets, "contract": {"lot_size": lot_size}}
    context = {"day_state": None,
               "day_state_reason": "personal trades are not part of MIA's daily risk state (evidence only)"}
    checks = [risk_gate._run("risk_reward", subject, context, risk, {"lots": lots})]
    from orchestrator import guardrails
    guard = guardrails.load()
    trading = {"max_trades_per_day": guard.get("trades_per_day") if guard.get("enabled") is True else None}
    rupees = round(abs(entry - stop) * quantity, 2)
    rr = round(abs(targets[0] - entry) / abs(entry - stop), 2) if targets and entry != stop else None
    # R-083 (user, 5 Oct: "don't tighten anything for me - it should be all market standard"): 1R is SIZING
    # information only. Standard answer = fewer lots, or skip when even one lot is above 1R. It never produces a stop
    # or an exit (docs/reviews/2026-10/05-trading-domain.md decision 3).
    one_lot = abs(entry - stop) * lot_size
    budget = _num(one_r) if _num(one_r) is not None and one_r > 0 else None
    fit = None if budget is None or one_lot <= 0 else int(budget // one_lot)
    size_flag = None if fit is None else "SKIP_SIZE" if fit < 1 else ("OVER_BUDGET" if lots > fit else None)
    sizing = {"budget": budget, "budget_label": "1R (Kite start-of-day cash x your risk_pct)",
              "budget_reason": None if budget is not None else (one_r_reason or "1R unavailable"),
              "risk_at_stop": rupees, "one_lot_risk": round(one_lot, 2), "lots_that_fit": fit,
              "size_flag": size_flag,
              "size_text": None if size_flag is None else (
                  "skip: one lot is above 1R" if size_flag == "SKIP_SIZE" else f"over 1R: {fit} lots fit")}
    return {**sizing, "max_trades_per_day": _num(trading.get("max_trades_per_day")),
            "rupees_to_stop": rupees, "rupees_to_stop_per_lot": round(abs(entry - stop) * lot_size, 2),
            "lots": round(lots, 4), "one_r": budget,
            "risk_at_stop_r": round(rupees / budget, 2) if budget else None,
            "reward_risk_t1": rr, "min_reward_risk": _num((risk.get("entry") or {}).get("min_risk_reward")),
            "checks": checks, "config": {"file": "config/risk.yaml", "version": version},
            "note": "Whole-position rupees (quantity x points) to the rule stop, gross; the daily budget (realised "
                    "net + open risk from your tracked trades) is computed by the Tracker and the Orchestrator."}


''' + t[end:]
rep('''def compute(req: dict, *, ctx: DailyContext | None, spot: float | None, spot_source: str | None,
            params: dict | None = None, risk: tuple[dict, str | None] | None = None,
            now: datetime | None = None) -> dict:''', '''def compute(req: dict, *, ctx: DailyContext | None, spot: float | None, spot_source: str | None,
            params: dict | None = None, risk: tuple[dict, str | None] | None = None,
            now: datetime | None = None, one_r: float | None = None, one_r_reason: str | None = None,
            setup_timeframe: str | None = None) -> dict:''')
rep('''            "config_version": params.get("config_version"), "risk": None, "reasons": reasons,''',
    '''            "config_version": params.get("config_version"), "risk": None, "reasons": reasons,
            # T-400 (review M2): the bar timeframe the STOP_NEAR / stop-check ATR is read on (never defaulted to 15m)
            "setup_timeframe": setup_timeframe,''')
rep('''    base["risk"] = risk_block(entry, base["stop"], targets, norm["quantity"], norm["lot_size"], risk_cfg,
                              risk_version)''', '''    base["risk"] = risk_block(entry, base["stop"], targets, norm["quantity"], norm["lot_size"], risk_cfg,
                              risk_version, one_r, one_r_reason)''')
rep('''    out = compute(req, ctx=ctx, spot=spot, spot_source=source, now=now)
    out["notes"] = notes
    return out''', '''    one_r, one_r_reason, timeframe = None, None, None
    try:   # T-400: 1R from the risk budget (Kite start-of-day cash); unknown stays unknown
        from orchestrator import risk_budget_router
        cfg, budget = await risk_budget_router.current_budget(now)
        one_r = budget.get("one_r")
        one_r_reason = (budget.get("unavailable") or {}).get("one_r")
        timeframe = (cfg.get("stop_check") or {}).get("personal_setup_timeframe")
    except Exception as exc:  # noqa: BLE001
        one_r_reason = f"risk budget unavailable ({type(exc).__name__})"
    out = compute(req, ctx=ctx, spot=spot, spot_source=source, now=now, one_r=one_r, one_r_reason=one_r_reason,
                  setup_timeframe=timeframe)
    out["notes"] = notes
    return out''')
p.write_text(t, encoding="utf-8")
print("ok")
