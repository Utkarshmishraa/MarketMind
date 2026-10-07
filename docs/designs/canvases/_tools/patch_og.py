from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\option_guide.py")
t = p.read_text(encoding="utf-8")


def rep(old, new):
    global t
    assert old in t, old[:100]
    t = t.replace(old, new)


rep('''    """config/option_guide.yaml over the documented defaults, plus the risk ceilings, costs and calendars."""
    loaded = _yaml("option_guide.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    # T-362 / D-006: the rupee budget is the user's OPTIONAL ADVISORY guardrails (config/guardrails.yaml), shown only
    # while enabled; risk.yaml has no personal limits any more. Information only, never a gate.
    from orchestrator import guardrails
    guard = guardrails.load()
    cfg["risk"] = ({"max_risk_per_trade_rupees": guard.get("per_trade_loss_rupees"),
                    "max_daily_loss_rupees": guard.get("daily_loss_rupees")} if guard.get("enabled") is True else {})
    cfg["option_quality"]''', '''    """config/option_guide.yaml over the documented defaults, plus costs, calendars and the broker rules. T-400: there
    is no rupee ceiling; the budget is 1R available from the daily budget (`budget(day)`), passed in by the caller."""
    loaded = _yaml("option_guide.yaml")
    cfg = {k: {**v, **(loaded.get(k) or {})} for k, v in DEFAULTS.items()}
    cfg["option_quality"]''')
rep('''    cfg["holidays"] = holidays()
    return cfg
''', '''    cfg["holidays"] = holidays()
    cfg["broker_rules"] = _yaml("broker_rules.yaml")
    cfg["time_stop"] = (_yaml("early_exit.yaml").get("time_stop") or {})
    return cfg
''')
start = t.index("def round_trip_costs(buy: float, sell: float, qty: float, costs: dict) -> float:")
end = t.index("# ── IV percentile (T-320)")
t = t[:start] + '''def round_trip_costs(buy: float, sell: float, qty: float, costs: dict) -> float | None:
    """Zerodha index/stock option charges for buying at ``buy`` and selling at ``sell`` (premium per unit), in rupees.

    Rates come from config/costs.yaml (brokerage per order, STT on the sell side, exchange, SEBI, IPFT, stamp on the
    buy side, GST on brokerage + exchange + SEBI + IPFT). A leg that is sold first uses the same arithmetic.
    T-400 (review M3): an unreadable or incomplete costs table gives None, never 0."""
    if not costs:
        return None
    try:
        buy_t, sell_t = max(buy, 0.0) * qty, max(sell, 0.0) * qty
        total_t = buy_t + sell_t
        brokerage = float(costs["brokerage"]["per_executed_order_rupees"]) * \\
            float(costs["brokerage"]["orders_per_round_trip"])
        stt = float(costs["stt"]["sell_side_pct_of_premium"]) / 100.0 * sell_t
        exchange = float(costs["exchange"]["nse_txn_pct_of_premium"]) / 100.0 * total_t
        ipft = float(costs["exchange"]["ipft_rupees_per_crore"]) / 1e7 * total_t
        sebi = float(costs["sebi"]["turnover_fee_rupees_per_crore"]) / 1e7 * total_t
        stamp = float(costs["stamp_duty"]["buy_side_pct"]) / 100.0 * buy_t
        gst = float(costs["gst"]["pct"]) / 100.0 * (brokerage + exchange + sebi + ipft)
    except (KeyError, TypeError, ValueError):
        return None
    return brokerage + stt + exchange + ipft + sebi + stamp + gst


def budget(day: dict | None) -> dict:
    """T-400: the per-trade budget is 1R AVAILABLE = min(1R, daily remaining) from the daily budget block
    (orchestrator/daily_budget.compute, design 5.6 / review M1). There is no ceiling and no fallback: without the
    block the budget is UNAVAILABLE and no row can claim FITS."""
    given = isinstance(day, dict)
    day = day if given else {}
    effective = _num(day.get("one_r_available"))
    if effective is not None and effective < 0:
        effective = None
    reasons = list((day.get("unavailable") or {}).values()) if given else ["daily budget not computed"]
    return {"one_r": _num(day.get("one_r")), "daily_budget": _num(day.get("daily_budget")),
            "realised_net": _num(day.get("realised_net")), "open_risk": _num(day.get("open_risk")),
            "remaining": _num(day.get("remaining")), "effective": effective,
            "reason": None if effective is not None else ("; ".join(str(r) for r in reasons) or "1R available unknown"),
            "note": "1R available = min(1R, daily budget remaining); realised net and open risk from your tracked "
                    "trades (review M1). Information only (D-006)."}


# ── trading-time clock (review M4) ───────────────────────────────────────────
def trading_minutes(start: datetime, end: datetime, holiday_set: set[str], schedule=None) -> float | None:
    """Minutes of the option variance clock between two instants: on each trading day, the F&O continuous open to the
    index-option expiry instant (config/session_schedule.yaml; 09:15-15:30 in the CAS era). None when a day in the span
    has no schedule row (callers fall back to the calendar clock and say so)."""
    sched = schedule or market_schedule.load()
    s, e = start.astimezone(IST), end.astimezone(IST)
    if e <= s:
        return 0.0
    total, day = 0.0, s.date()
    while day <= e.date():
        if is_trading_day(day, holiday_set):
            opens, ends = sched.open_time(day, "FO"), sched.index_option_expiry_instant(day)
            if opens is None or ends is None:
                return None
            lo = max(s, datetime.combine(day, opens, IST))
            hi = min(e, datetime.combine(day, ends, IST))
            if hi > lo:
                total += (hi - lo).total_seconds() / 60.0
        day += timedelta(days=1)
    return total


def trading_clock_years_at(now: datetime, later: datetime, expiry: date, holiday_set: set[str]) -> float | None:
    """Remaining calendar-convention years at ``later`` if variance is consumed only in trading minutes: the total
    variance time of the chain IV convention (R-17, calendar, UNVERIFIED) is kept and the passage of time from ``now``
    uses up the trading-minute share of it. None when the schedule cannot measure the span. MODELLED estimate."""
    years_now = years_between(now, expiry)
    try:
        end = market_schedule.option_expiry_at(expiry)
        left_now, left_later = trading_minutes(now, end, holiday_set), trading_minutes(later, end, holiday_set)
    except Exception:  # noqa: BLE001 - no schedule row: the trading clock is unknown, never guessed
        return None
    if left_now is None or left_later is None or left_now <= 0:
        return None
    return years_now * left_later / left_now


''' + t[end:]
rep('''    years, years_exit = years_between(now, expiry), years_between(exit_at, expiry)
    if not leg["iv_ok"] or not leg["two_sided"] or years <= 0 or lot <= 0:
        return empty
    rate, vol = cfg["model"]["risk_free_rate"], leg["iv_pct"] / 100.0
    delta = bs_delta(spot, strike, years, vol, rate, side)
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    move = abs(entry - stop)
    ask, mid = leg["ask"], leg["mid"]
    risk_delta = abs(delta) * move * lot                       # underlying move x delta (the linear estimate)
    # Reprice at the stop level AT the planned exit time: includes gamma and the time already lost. The larger of the
    # two estimates is used so a fit is never claimed on the optimistic one.
    if years_exit > 0:
        at_stop = bs_price(stop, strike, years_exit, vol, rate, side)
        theta_cost = (bs_price(spot, strike, years, vol, rate, side) - bs_price(spot, strike, years_exit, vol, rate, side)) * lot
    else:                                                      # exit planned at or after expiry close: intrinsic value
        def intrinsic(x: float) -> float:
            return max(0.0, x - strike) if side == "CE" else max(0.0, strike - x)
        at_stop = intrinsic(stop)
        theta_cost = (bs_price(spot, strike, years, vol, rate, side) - intrinsic(spot)) * lot
    risk_reprice = max(0.0, ask - at_stop) * lot
    slippage = max((leg["ask"] - leg["bid"]) / 2.0, float((cfg["costs"].get("slippage") or {}).get("min_rupees_per_unit_per_side", 0.0))) * lot
    costs = round_trip_costs(ask, max(at_stop, 0.0), lot, cfg["costs"])
    base = max(risk_delta, risk_reprice)
    return {"delta": delta, "theta_day": theta, "risk_delta_only": risk_delta, "risk_reprice": risk_reprice,
            "exit_slippage_lot": slippage, "costs_lot": costs, "risk_per_lot_at_stop": base + costs + slippage,
            "theta_to_exit_rupees": theta_cost, "modelled_exit_premium": at_stop,
            "theta_to_exit_pct_of_premium": (100.0 * theta_cost / (mid * lot)) if mid else None}''', '''    years, years_exit = years_between(now, expiry), years_between(exit_at, expiry)
    if not leg["iv_ok"] or not leg["two_sided"] or years <= 0 or lot <= 0:
        return empty
    rate, vol = cfg["model"]["risk_free_rate"], leg["iv_pct"] / 100.0
    delta = bs_delta(spot, strike, years, vol, rate, side)
    theta = bs_theta_per_day(spot, strike, years, vol, rate, side)
    move = abs(entry - stop)
    ask, mid = leg["ask"], leg["mid"]
    risk_delta = abs(delta) * move * lot                       # underlying move x delta (the linear estimate)

    def intrinsic(x: float) -> float:
        return max(0.0, x - strike) if side == "CE" else max(0.0, strike - x)

    def value(x: float, y: float) -> float:
        return bs_price(x, strike, y, vol, rate, side) if y > 0 else intrinsic(x)

    # Reprice at the stop level AT the planned exit time: includes gamma and the time already lost. The larger of the
    # two estimates is used so a fit is never claimed on the optimistic one. Review M4: the exit time is measured on
    # BOTH clocks (calendar and trading-time); the reprice that loses more is used (conservative). IV held at entry.
    years_trading = trading_clock_years_at(now, exit_at, expiry, cfg.get("holidays") or set())
    at_stop = min(value(stop, y) for y in (years_exit, years_trading) if y is not None)
    now_price = bs_price(spot, strike, years, vol, rate, side)
    theta_cal = (now_price - value(spot, years_exit)) * lot
    theta_trd = None if years_trading is None else (now_price - value(spot, years_trading)) * lot
    theta_cost = theta_trd if theta_trd is not None else theta_cal
    risk_reprice = max(0.0, ask - at_stop) * lot
    slip_floor = _num((cfg["costs"].get("slippage") or {}).get("min_rupees_per_unit_per_side"))
    slippage = None if slip_floor is None else max((leg["ask"] - leg["bid"]) / 2.0, slip_floor) * lot
    costs = round_trip_costs(ask, max(at_stop, 0.0), lot, cfg["costs"])
    base = max(risk_delta, risk_reprice)
    # T-400 (review M3): unknown costs or slippage leave the risk per lot unknown (no row can claim FITS)
    total = None if costs is None or slippage is None else base + costs + slippage
    return {"delta": delta, "theta_day": theta, "risk_delta_only": risk_delta, "risk_reprice": risk_reprice,
            "exit_slippage_lot": slippage, "costs_lot": costs, "risk_per_lot_at_stop": total,
            "theta_to_exit_rupees": theta_cost, "theta_to_exit_rupees_calendar": theta_cal,
            "theta_to_exit_rupees_trading": theta_trd, "modelled_exit_premium": at_stop,
            "theta_to_exit_pct_of_premium": (100.0 * theta_cost / (mid * lot)) if mid else None}''')
rep('''                iv_history: list[float] | None = None) -> dict:''', '''                iv_history: list[float] | None = None, day: dict | None = None) -> dict:''')
rep('''                hold_trading_days: int = 0, realised_loss: float = 0.0, open_risk: float = 0.0,
''', '''                hold_trading_days: int = 0,
''')
rep('''    bud = budget(cfg, realised_loss, open_risk)''', '''    bud = budget(day)''')
rep('''                "theta_to_exit_rupees": _round(m["theta_to_exit_rupees"], 0),''', '''                "theta_to_exit_rupees": _round(m["theta_to_exit_rupees"], 0),
                "theta_to_exit_rupees_calendar": _round(m.get("theta_to_exit_rupees_calendar"), 0),
                "theta_to_exit_label": "MODELLED estimate on the trading-time clock (variance used only in trading "
                                       "minutes); the calendar clock understates intraday decay on multi-day options",''')
rep('''    costs = (round_trip_costs(long_leg["ask"], bs_price(stop, atm, years_exit, lv, rate, side), lot, cfg["costs"])
             + round_trip_costs(bs_price(stop, short_strike, years_exit, sv, rate, side), short_leg["bid"], lot, cfg["costs"]))
    slippage''', '''    c_long = round_trip_costs(long_leg["ask"], bs_price(stop, atm, years_exit, lv, rate, side), lot, cfg["costs"])
    c_short = round_trip_costs(bs_price(stop, short_strike, years_exit, sv, rate, side), short_leg["bid"], lot, cfg["costs"])
    if c_long is None or c_short is None:   # T-400 (review M3): unknown costs, unknown risk
        return [{**base, "available": False, "reason": "COSTS_UNAVAILABLE"}]
    costs = c_long + c_short
    slippage''')
rep('''    if all(r["fit_status"] == "DOES_NOT_FIT" for r in out_rows):''', '''    if bud["effective"] is None:
        out["notes"].append(f"Lots that fit: UNAVAILABLE ({bud['reason']}).")
    if all(r["fit_status"] == "DOES_NOT_FIT" for r in out_rows):''')
p.write_text(t, encoding="utf-8")
print("ok")
