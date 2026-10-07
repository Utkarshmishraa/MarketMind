

# ── T-400.7 option time facts (design 5.8 / 6, review M4 and should-fixes 5, 9, 10) ────────────────────────────
def _minutes_until(now: datetime, day: date, at: time | None) -> int | None:
    if at is None:
        return None
    return int(round((datetime.combine(day, at, IST) - now.astimezone(IST)).total_seconds() / 60.0))


def time_facts(*, expiry: date | None, now: datetime, cfg: dict, product: str | None = None,
               strike: float | None = None, side: str | None = None, spot: float | None = None,
               iv_pct: float | None = None, premium: float | None = None, lot: float | None = None,
               one_r: float | None = None, plan_exit: datetime | None = None) -> dict:
    """Facts for one option contract: days to expiry, expiry today, minutes to the plan exit / Zerodha MIS square-off /
    F&O close, and theta to the plan exit (MODELLED, trading-time clock; the calendar-clock figure beside it). Every
    time comes from config (early_exit.yaml time_stop, broker_rules.yaml, session_schedule.yaml). A missing IV or
    leg gives UNAVAILABLE for the Greeks; the times still show."""
    local = now.astimezone(IST)
    today = local.date()
    holiday_set = cfg.get("holidays") or set()
    out: dict[str, Any] = {"information_only": True, "label": "FACT", "unavailable": {},
                           "dte_calendar": None, "dte_trading": None, "expires_today": None,
                           "plan_exit_at": None, "minutes_to_plan_exit": None, "minutes_to_mis_square_off": None,
                           "mis_square_off_at": None, "mis_applies": None, "mis_note": None,
                           "auto_square_off_charge": None, "minutes_to_fo_close": None, "fo_close_at": None,
                           "theta_per_day_points": None,
                           "theta_per_day_label": "calendar-day Black-Scholes theta (MODELLED)",
                           "theta_to_plan_exit_rupees_per_lot": None, "theta_to_plan_exit_rupees_per_lot_calendar": None,
                           "theta_to_plan_exit_r": None, "theta_to_plan_exit_pct_of_premium": None,
                           "theta_label": "MODELLED estimate: trading-time clock (variance used only in trading minutes); "
                                          "the calendar clock understates intraday decay on multi-day options. IV held "
                                          "at the current value; R-17 (IV clock) UNVERIFIED",
                           "expiry_note": None}
    if isinstance(expiry, date):
        out["dte_calendar"] = (expiry - today).days
        out["dte_trading"] = trading_days_between(today, expiry, holiday_set)
        out["expires_today"] = expiry == today
        if out["expires_today"]:
            out["expiry_note"] = ("EXPIRES TODAY: time value is zero at expiry; holding a bought option to expiry in "
                                  "the money attracts STT on the intrinsic value (costs.yaml stt.exercised_pct_of_intrinsic)")
    else:
        out["unavailable"]["expiry"] = "contract expiry unknown"
    # plan exit (policy, early_exit.yaml time_stop.last_exit_ist) unless the caller gives one
    if plan_exit is None:
        try:
            last = market_schedule.resolve_time((cfg.get("time_stop") or {}).get("last_exit_ist"), today)
        except Exception:  # noqa: BLE001
            last = None
        plan_exit = datetime.combine(today, last, IST) if last else None
    if plan_exit is not None:
        out["plan_exit_at"] = plan_exit.astimezone(IST).isoformat(timespec="minutes")
        out["minutes_to_plan_exit"] = int(round((plan_exit - now).total_seconds() / 60.0))
    else:
        out["unavailable"]["plan_exit"] = "early_exit.yaml time_stop.last_exit_ist not readable"
    rules = (cfg.get("broker_rules") or {}).get("zerodha") or {}
    try:
        mis = market_schedule.resolve_time(((rules.get("mis_square_off_ist") or {}).get("fo")), today)
    except Exception:  # noqa: BLE001
        mis = None
    prod = str(product or "").upper() or None
    out["mis_applies"] = None if prod is None else prod == "MIS"
    charge = rules.get("auto_square_off_charge") or {}
    if _num(charge.get("rupees_per_order")) is not None:
        out["auto_square_off_charge"] = {"rupees_per_order": charge["rupees_per_order"], "gst_pct": charge.get("gst_pct")}
    if mis is not None:
        out["mis_square_off_at"] = mis.strftime("%H:%M")
        out["minutes_to_mis_square_off"] = _minutes_until(now, today, mis)
        if prod not in (None, "MIS"):
            out["mis_note"] = f"{prod}: not auto squared off by Zerodha; an open position carries overnight (D-001)"
    else:
        out["unavailable"]["mis_square_off"] = "broker_rules.yaml zerodha.mis_square_off_ist.fo not readable"
    try:
        fo_close = market_schedule.load().close_time(today, "FO")
    except Exception:  # noqa: BLE001
        fo_close = None
    if fo_close is not None:
        out["fo_close_at"] = fo_close.strftime("%H:%M")
        out["minutes_to_fo_close"] = _minutes_until(now, today, fo_close)
    else:
        out["unavailable"]["fo_close"] = "session schedule has no F&O close for today"
    # Greeks (MODELLED)
    vol_ok = _num(iv_pct) is not None and cfg["model"]["iv_min_pct"] <= iv_pct <= cfg["model"]["iv_max_pct"]
    if not (isinstance(expiry, date) and vol_ok and _num(spot) and _num(strike) and side in ("CE", "PE")
            and _num(lot) and lot > 0):
        out["unavailable"]["theta"] = "IV, spot, strike or lot unavailable: Greeks not computed"
        return out
    years = years_between(now, expiry)
    if years <= 0:
        out["unavailable"]["theta"] = "contract already past its expiry instant"
        return out
    rate, vol = cfg["model"]["risk_free_rate"], iv_pct / 100.0
    out["theta_per_day_points"] = round(bs_theta_per_day(spot, strike, years, vol, rate, side), 2)
    if plan_exit is None:
        return out
    now_price = bs_price(spot, strike, years, vol, rate, side)

    def value(y: float | None) -> float | None:
        if y is None:
            return None
        if y > 0:
            return bs_price(spot, strike, y, vol, rate, side)
        return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)

    cal = value(years_between(plan_exit, expiry))
    trd = value(trading_clock_years_at(now, plan_exit, expiry, holiday_set))
    out["theta_to_plan_exit_rupees_per_lot_calendar"] = round((now_price - cal) * lot, 2)
    shown = trd if trd is not None else cal
    if trd is None:
        out["theta_label"] += "; trading clock unavailable (schedule): calendar clock shown"
    rupees = round((now_price - shown) * lot, 2)
    out["theta_to_plan_exit_rupees_per_lot"] = rupees
    out["theta_to_plan_exit_r"] = round(rupees / one_r, 2) if _num(one_r) and one_r > 0 else None
    base = _num(premium) if _num(premium) else now_price
    out["theta_to_plan_exit_pct_of_premium"] = round(100.0 * rupees / (base * lot), 1) if base else None
    out["model_premium_now"] = round(now_price, 2)
    return out
