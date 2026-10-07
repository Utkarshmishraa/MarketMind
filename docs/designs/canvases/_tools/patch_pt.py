from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\personal_trades.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


# ── event types ──
rep('''EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED", "PERSONAL_CLOSED",
               "DAILY_LIMIT_REACHED")
RETIRED_EVENT_TYPES = ("LIMIT_STOP_ADVISED", "LIMIT_LOSS_EXIT")''',
    '''EVENT_TYPES = ("PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT", "TARGET_n_HIT", "TRAIL_MOVED", "PERSONAL_CLOSED",
               "DAILY_BUDGET_LOW", "DAILY_BUDGET_USED", "POSITION_ADDED", "PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED",
               "USER_STOP_MOVED")
# T-400: DAILY_LIMIT_REACHED (the guardrail rupee test value) is replaced by DAILY_BUDGET_USED. Stored events keep their
# type and the UI still labels them; no new one is produced.
LEGACY_EVENT_TYPES = ("DAILY_LIMIT_REACHED",)
RETIRED_EVENT_TYPES = ("LIMIT_STOP_ADVISED", "LIMIT_LOSS_EXIT")
# T-400 alert classes (design 7): only STOP_HIT, DAILY_BUDGET_USED and PLAN_EXIT_REACHED interrupt (CRITICAL).
ALERT_CLASS = {"STOP_HIT": "CRITICAL", "DAILY_BUDGET_USED": "CRITICAL", "PLAN_EXIT_REACHED": "CRITICAL",
               "STOP_NEAR": "ACTION", "DAILY_BUDGET_LOW": "ACTION", "PLAN_EXIT_NEAR": "ACTION",
               "POSITION_ADDED": "INFO", "USER_STOP_MOVED": "INFO"}''')

# ── config ──
rep('''    stop_near_pct_of_risk: float = field(default_factory=lambda: _float_env("PERSONAL_STOP_NEAR_PCT_OF_RISK", 25))
''', '''    # T-400 (design H1, review M2): STOP_NEAR is one ATR of the setup timeframe from the stop, in the SAME units (the
    # underlying ATR against the underlying distance). The underlying LTP and ATR come from the signal engine
    # (`/indicators/{symbol}`, loopback). PERSONAL_STOP_NEAR_PCT_OF_RISK (25 % of the initial risk) is removed.
    signal_engine_base: str = field(default_factory=lambda: _env("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005").rstrip("/"))
    # 1R and the daily budget setting come from the Orchestrator's risk budget (Kite start-of-day cash), re-read at most
    # this often (a load control, not a market number).
    budget_refresh_seconds: float = field(default_factory=lambda: _float_env("PERSONAL_BUDGET_REFRESH_SECONDS", 60))
    plan_exit_alerts: bool = field(
        default_factory=lambda: _env("PERSONAL_PLAN_EXIT_ALERTS", "true").lower() in {"1", "true", "yes"})
''')
rep('''    # Standard circuit-breaker convention (trading-domain decision 2): ONE information alert when the day's realised
    # loss reaches the configured daily limit (T-362 / D-006: the OPTIONAL advisory guardrails.yaml daily_loss_rupees,
    # via the levels payload; no limit and no alert while the guardrails are off). Switchable.
    daily_limit_alert''', '''    # T-400 (design H3 / H4, review M7): DAILY_BUDGET_LOW (ACTION) once a day when the budget left is below 1R (open
    # risk included); DAILY_BUDGET_USED (CRITICAL) once a day when the REALISED net loss reaches the daily budget. The
    # budget is computed (daily R x 1R); information only, nothing is blocked. Switchable (env name kept).
    daily_limit_alert''')

# ── sizing_for: budget = 1R ──
start = t.index("def sizing_for(p: dict) -> dict:")
end = t.index("def _local(base: str) -> None:")
t = t[:start] + '''def sizing_for(p: dict) -> dict:
    """R-083 / T-400: the held size against 1R as SIZE information only (never a stop or an exit instruction).
    risk_at_stop = held quantity x |average - rule stop|; lots_that_fit = floor(1R / one-lot risk); OVER_BUDGET when
    more lots are held than fit 1R, SKIP_SIZE when even one lot is above 1R. 1R unknown -> no lot count (never a guess)."""
    lv, risk = p.get("levels") or {}, p.get("risk") or {}
    budget, stop, avg = _num(risk.get("one_r")), _num(lv.get("stop")), _num(p.get("avg_price"))
    qty = abs(_num(p.get("quantity")) or 0) or None
    lot = _num(p.get("lot_size")) or (1.0 if p.get("kind") == "EQUITY" else None)
    out = {"budget": budget, "budget_label": "1R (Kite start-of-day cash x your risk_pct)", "risk_at_stop": None,
           "one_lot_risk": None, "lots_that_fit": None, "flag": None, "text": None,
           "reason": None if budget is not None else "1R unavailable"}
    if None in (stop, avg, qty, lot):
        return out
    per_unit = abs(avg - stop)
    out["risk_at_stop"] = round(per_unit * qty, 2)
    out["one_lot_risk"] = round(per_unit * lot, 2)
    if budget is None or out["one_lot_risk"] <= 0:
        return out
    fit = int(budget // out["one_lot_risk"])
    out["lots_that_fit"] = fit
    if fit < 1:
        out["flag"], out["text"] = "SKIP_SIZE", "skip: one lot is above 1R"
    elif qty > fit * lot:
        out["flag"], out["text"] = "OVER_BUDGET", f"over 1R: {fit} lots fit"
    return out


def stop_for_risk(pos: dict) -> tuple[float | None, str | None]:
    """The stop that defines the money at risk on an OPEN leg: the farther from price of the MIA rule stop (with its
    trail) and the user's own current stop (conservative); (None, None) when neither exists."""
    side = 1 if pos.get("side") == "BUY" else -1
    rule = _num(pos.get("current_stop"))
    user = _num((pos.get("user_plan") or {}).get("stop"))
    known = [(s, src) for s, src in ((rule, "MIA_RULE"), (user, "USER")) if s is not None]
    if not known:
        return None, None
    return min(known, key=lambda x: side * x[0])


''' + t[end:]

# ── overlay leg: keep the split order values for the open leg (daily budget, review M1) ──
rep('''            pos.update(leg_no=leg["leg_no"], avg_price=leg["open_avg"], avg_basis=fills_basis.BASIS,
                       entry_price=leg["entry_avg"], max_quantity=leg["max_quantity"], realised=pnl["realised"],
                       unrealised=pnl["unrealised"], carry_basis=leg.get("carry_basis"),
                       leg_fills=leg["fills"], pnl_basis=fills_basis.BASIS)''',
    '''            pos.update(leg_no=leg["leg_no"], avg_price=leg["open_avg"], avg_basis=fills_basis.BASIS,
                       entry_price=leg["entry_avg"], max_quantity=leg["max_quantity"], realised=pnl["realised"],
                       unrealised=pnl["unrealised"], carry_basis=leg.get("carry_basis"),
                       leg_fills=leg["fills"], pnl_basis=fills_basis.BASIS,
                       entry_order_values=leg.get("entry_order_values"),
                       entry_value_today=leg.get("entry_value_today"),
                       exit_order_values=leg.get("exit_order_values"), exit_value=leg.get("exit_value"))''')
rep('''            pos.update(realised=None, pnl_basis="KITE_NET_AVERAGE_NO_FILLS", unrealised=None)''',
    '''            pos.update(realised=None, pnl_basis="KITE_NET_AVERAGE_NO_FILLS", unrealised=None,
                       entry_order_values=None, entry_value_today=None, exit_order_values=None, exit_value=None)''')

# ── sync: budget read ──
rep('''                fills = await self._fetch_fills(client)
                quote_at = _parse(body.get("as_of"))''', '''                fills = await self._fetch_fills(client)
                await self._refresh_budget(client, now)
                quote_at = _parse(body.get("as_of"))''')
rep('''    async def _levels(self, client: httpx.AsyncClient, pos: dict, trail_state: dict | None = None) -> dict:''',
    '''    async def _refresh_budget(self, client: httpx.AsyncClient, now: datetime) -> None:
        """1R and the daily R setting from the Orchestrator's risk budget (loopback). Unknown stays unknown."""
        last = _parse(self.state.get("budget_read_at"))
        if last is not None and (now - last).total_seconds() < self.cfg.budget_refresh_seconds:
            return
        budget, reason = None, None
        try:
            _local(self.cfg.orchestrator_base)
            response = await client.get(self.cfg.orchestrator_base + "/api/orchestrator/risk-budget")
            body = response.json() if response.status_code == 200 else None
            if isinstance(body, dict):
                budget = {k: body.get(k) for k in ("one_r", "daily_limit_r", "daily_budget_rupees", "equity",
                                                    "equity_source", "equity_as_of", "unavailable")}
            else:
                reason = f"Orchestrator risk budget HTTP {response.status_code}"
        except (httpx.HTTPError, ValueError) as exc:
            reason = f"Orchestrator risk budget unreachable ({type(exc).__name__})"
        self.state.update(budget=budget, budget_reason=reason, budget_read_at=_iso(now))

    def _one_r(self) -> float | None:
        value = _num((self.state.get("budget") or {}).get("one_r"))
        return value if value is not None and value > 0 else None

    async def _underlying(self, client: httpx.AsyncClient, symbol: str | None, now: datetime) -> dict | None:
        """Underlying LTP and ATR(14) per timeframe from the signal engine (loopback). None when unknown or stale."""
        if not symbol:
            return None
        try:
            _local(self.cfg.signal_engine_base)
            response = await client.get(f"{self.cfg.signal_engine_base}/indicators/{symbol}")
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(body, dict):
            return None
        as_of = _parse(body.get("as_of")) if isinstance(body.get("as_of"), str) else None
        if as_of is None or abs((now - as_of).total_seconds()) > self.cfg.quote_max_age_seconds:
            return None
        ltp = _num((body.get("price") or {}).get("ltp"))
        tfs = body.get("tf") if isinstance(body.get("tf"), dict) else {}
        return {"ltp": ltp, "as_of": body.get("as_of"),
                "atr": {tf: _num((v or {}).get("atr14")) for tf, v in tfs.items() if isinstance(v, dict)}}

    async def _levels(self, client: httpx.AsyncClient, pos: dict, trail_state: dict | None = None) -> dict:''')

# ── apply: POSITION_ADDED and the new day checks ──
rep('''                # Adding or reducing size changes the average and quantity only; the levels stay anchored to the
                # leg's first entry (T-253, trade-analysis F5): no re-request, no moved stop or target.
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"])''', '''                # Adding or reducing size changes the average and quantity only; the levels stay anchored to the
                # leg's first entry (T-253, trade-analysis F5): no re-request, no moved stop or target.
                old_qty, old_avg = abs(pos.get("quantity") or 0), _num(pos.get("avg_price"))
                pos.update(fresh)
                self._overlay_leg(pos, leg, fresh["ltp"])
                self._position_added(pos, old_qty, old_avg, now)''')
rep('''        self._daily_limit_check(now, today)
        return {"open_positions": len(current), "opened": opened, "closed": closed}''',
    '''        self._daily_budget_check(now, today)
        return {"open_positions": len(current), "opened": opened, "closed": closed}''')
rep('''            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)''', '''            if price_alerts and self._quote_ok(quote_at, now):
                await self._check(client, pos, now)
                self._time_check(pos, now)''')

# ── _check: STOP_NEAR (ATR, same units), STOP_HIT on the invalidation too ──
start = t.index("    async def _check(self, client, pos: dict, now: datetime) -> None:")
end = t.index("        trailing = levels.get(\"trailing\") or {}\n        if stop_hit or pos.get(\"kind\") != \"OPTION\"")
t = t[:start] + '''    async def _check(self, client, pos: dict, now: datetime) -> None:
        """STOP_HIT / STOP_NEAR / TARGET_n_HIT / TRAIL_MOVED against the leg's own anchor entry and current stop.
        Each at most once per leg per level (event_id = leg id + type + level). Only the technical rule stop and its
        trail are ever alerted (R-083). T-400: STOP_HIT also fires when the underlying invalidation breaks first
        (should-fix 4; the premium check keeps working after 15:15 when spot-based checks are UNAVAILABLE); STOP_NEAR
        is one ATR of the setup timeframe from the stop in the same units (review M2), never a percent of the risk."""
        levels, ltp = pos.get("levels") or {}, pos.get("ltp")
        stop, targets = pos.get("current_stop"), levels.get("targets") or []
        entry, initial = pos.get("anchor_entry"), levels.get("stop")
        if levels.get("status") != "AVAILABLE" or ltp is None or stop is None or entry is None or initial is None:
            with self.repo.connect() as conn:
                self._save(conn, pos, now)
            return
        sign = 1 if pos["side"] == "BUY" else -1
        risk = abs(entry - initial)
        name = pos["tradingsymbol"]
        near = await self._stop_near_inputs(client, pos, now)
        with self.repo.connect() as conn:
            stop_hit = any(e == "STOP_HIT" for e in pos.get("events_seen", []))
            for n, target in enumerate(targets, start=1):
                if n > pos.get("targets_hit", 0) and sign * (ltp - target) >= 0 and not stop_hit:
                    pos["targets_hit"] = n
                    if self._emit(conn, pos, f"TARGET_{n}_HIT", str(target), ltp, now,
                                  f"{name} traded {ltp} — MIA rule target {n} ({target}) reached."):
                        pos["events_seen"].append(f"TARGET_{n}_HIT")
            loss = self._loss_text(pos, stop)
            if not stop_hit and sign * (ltp - stop) <= 0:
                if self._emit(conn, pos, "STOP_HIT", "", ltp, now,
                              f"{name} traded {ltp} — at or through the MIA rule stop {stop}.{loss} No SL-M on "
                              f"options: exit with a limit order."):
                    pos["events_seen"].append("STOP_HIT")
                stop_hit = True
            elif not stop_hit and near and near.get("broken"):
                if self._emit(conn, pos, "STOP_HIT", "INVALIDATION", ltp, now,
                              f"{name}: {near['symbol']} {near['spot']:,.2f} is at or through the underlying "
                              f"invalidation {near['level']:,.2f} before the premium stop {stop}.{loss} No SL-M on "
                              f"options: exit with a limit order."):
                    pos["events_seen"].append("STOP_HIT")
                stop_hit = True
            elif not stop_hit and near and near.get("near"):
                self._emit(conn, pos, "STOP_NEAR", f"{near['path']}|{near['level']}", ltp, now,
                           f"{name}: {near['symbol']} {near['spot']:,.2f} is {near['distance']:g} pts "
                           f"({near['distance_atr']:.1f} ATR {near['timeframe']}) from the invalidation "
                           f"{near['level']:,.2f}: one average bar from your stop.{loss}")
            self._save(conn, pos, now)
''' + t[end:]

# helpers inserted before _daily_limit_check, which is replaced
start = t.index("    def _daily_limit_check(self, now: datetime, today: str) -> None:")
end = t.index("    def _close(self, pos: dict, leg: dict | None, now: datetime) -> None:")
t = t[:start] + '''    @staticmethod
    def _rb_cfg() -> dict:
        try:
            from orchestrator import risk_budget
            return risk_budget.load_config()
        except Exception:  # noqa: BLE001 - unknown config: the ATR checks are UNAVAILABLE
            return {}

    async def _stop_near_inputs(self, client, pos: dict, now: datetime) -> dict | None:
        """Path (a) of review M2 for a held option: the underlying invalidation in underlying points against the
        underlying's ATR(14) on the setup timeframe, while the stop is still the plan's (not trailed). Path (b)
        (premium bars' ATR) is not available to the Tracker, so a trailed or user stop gives no STOP_NEAR (UNAVAILABLE),
        never a percent-of-risk guess. None when any input is unknown or the index spot is frozen (RV-003)."""
        levels = pos.get("levels") or {}
        level, initial = _num(levels.get("underlying_invalidation")), _num(levels.get("stop"))
        if pos.get("kind") != "OPTION" or pos.get("side") != "BUY" or level is None:
            return None
        if _num(pos.get("current_stop")) != initial:
            return None   # the stop was trailed: it is a premium level now (path b), not the invalidation
        cfg = self._rb_cfg()
        timeframe = levels.get("setup_timeframe") or (cfg.get("stop_check") or {}).get("personal_setup_timeframe")
        from orchestrator import stop_check
        if not timeframe or stop_check.index_frozen(pos.get("underlying"), now):
            return None
        data = await self._underlying(client, pos.get("underlying"), now)
        if not data or data.get("ltp") is None:
            return None
        atr = (data.get("atr") or {}).get(str(timeframe))
        k = _num((cfg.get("stop_check") or {}).get("atr_multiple"))
        if atr is None or atr <= 0 or k is None:
            return None
        direction = 1 if pos.get("option_type") == "CE" else -1   # long CE: the invalidation is below the spot
        spot = data["ltp"]
        distance = round(direction * (spot - level), 2)
        entry_spot = _num((levels.get("inputs") or {}).get("spot"))
        initial_distance = None if entry_spot is None else direction * (entry_spot - level)
        suppressed = initial_distance is not None and initial_distance < k * atr   # the card said TOO_TIGHT
        return {"path": "UNDERLYING", "symbol": pos.get("underlying"), "spot": spot, "level": level,
                "timeframe": timeframe, "atr": atr, "distance": distance, "distance_atr": distance / atr,
                "broken": distance <= 0, "near": 0 < distance <= k * atr and not suppressed,
                "suppressed": suppressed}

    def _costs(self):
        return self._costs_cfg()

    def _risk_inputs(self, pos: dict, costs_cfg) -> dict:
        """The per-leg inputs of the daily budget (orchestrator/daily_budget.py, review M1)."""
        name = pos.get("display_name") or pos.get("tradingsymbol")
        if pos.get("status") == "CLOSED":
            ch = fills_basis.leg_charges(pos, costs_cfg)
            return {"status": "CLOSED", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                    "realised_gross": _num(pos.get("realised")), "charges": ch.get("total")}
        stop, source = stop_for_risk(pos)
        paid = fills_basis.open_leg_charges(pos.get("kind"), pos.get("product"), pos.get("side"),
                                            _num(pos.get("entry_value_today")), pos.get("entry_order_values"),
                                            _num(pos.get("exit_value")), pos.get("exit_order_values"), costs_cfg)
        return {"status": "OPEN", "name": name, "side": pos.get("side"), "kind": pos.get("kind"),
                "product": pos.get("product"), "realised_gross": _num(pos.get("realised")),
                "entry_charges": paid["entry"], "partial_exit_charges": paid["partial_exit"],
                "avg_entry": _num(pos.get("avg_price")), "open_quantity": abs(pos.get("quantity") or 0) or None,
                "current_stop": stop, "stop_source": source}

    def _loss_text(self, pos: dict, stop: float | None) -> str:
        """' Loss if the stop fills now: Rs x (y R).' from the average entry with all charges (review M1); '' when unknown."""
        from orchestrator import daily_budget
        inputs = self._risk_inputs({**pos, "current_stop": stop, "user_plan": None}, self._costs())
        at = daily_budget.leg_at_stop(inputs, self._costs())
        if at["pnl_at_stop"] is None:
            return ""
        loss = -at["pnl_at_stop"]
        one_r = self._one_r()
        r = f" ({loss / one_r:.2f} R)" if one_r else ""
        word = "Loss" if loss >= 0 else "Result"
        return f" {word} if the stop fills now: {_fmt_rupees(abs(loss), signed=False)}{r} net of charges and slippage."

    def _day_budget(self, records: list[dict]) -> dict:
        from orchestrator import daily_budget
        costs_cfg = self._costs()
        budget = self.state.get("budget") or {}
        legs = [self._risk_inputs(r, costs_cfg) for r in records]
        out = daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), legs, costs_cfg,
                                   None, budget.get("equity"))
        if not budget:
            out["unavailable"]["daily_budget"] = self.state.get("budget_reason") or "risk budget not read yet"
        return out

    def _daily_budget_check(self, now: datetime, today: str) -> None:
        """T-400 H3 / H4 (review M7: ONE trigger each). DAILY_BUDGET_LOW (ACTION): the budget left (open risk included)
        is below 1R, once a day. DAILY_BUDGET_USED (CRITICAL): the REALISED net loss (closed legs and partial exits,
        after actual charges) reaches the daily budget, once a day. Information only: nothing is blocked and no order
        is placed. An unknown input says UNAVAILABLE and never fires. Switchable: PERSONAL_DAILY_LIMIT_ALERT."""
        if not self.cfg.daily_limit_alert:
            return
        with self.repo.connect() as conn:
            records = self._records_today(conn, today)
        day = self._day_budget(records)
        budget, one_r = day.get("daily_budget"), _num(day.get("one_r"))
        if budget is None or one_r is None:
            return
        pseudo = {"id": f"DAY-{today}", "tradingsymbol": "ACCOUNT", "exchange": "ALL", "kind": None, "levels": {}}
        realised = day.get("realised_net")
        with self.repo.connect() as conn:
            if realised is not None and -realised >= budget:
                self._emit(conn, pseudo, "DAILY_BUDGET_USED", today, None, now,
                           f"Realised net loss today {_fmt_rupees(-realised, signed=False)} has used your daily budget "
                           f"{_fmt_rupees(budget, signed=False)} ({budget / one_r:g} R). Information only: nothing is "
                           f"blocked and no order is placed.")
            remaining = day.get("remaining")
            if remaining is not None and remaining < one_r:
                self._emit(conn, pseudo, "DAILY_BUDGET_LOW", today, None, now,
                           f"Daily budget left {_fmt_rupees(remaining, signed=False)} is less than your 1R "
                           f"{_fmt_rupees(one_r, signed=False)}: one more full loss passes your daily budget. "
                           f"Information only.")

    def _time_check(self, pos: dict, now: datetime) -> None:
        """T-400 H6 / H7 (D-001): PLAN_EXIT_NEAR (ACTION) time_stop.minutes_before the plan exit and PLAN_EXIT_REACHED
        (CRITICAL) at the plan exit while the leg is open, once each per leg. Times from early_exit.yaml (plan exit,
        policy) and broker_rules.yaml (Zerodha MIS square-off, MIS only). Unknown times never fire."""
        if not self.cfg.plan_exit_alerts or pos.get("status") != "OPEN" or not pos.get("quantity"):
            return
        facts = self._time_facts(pos, now)
        minutes, before = facts.get("minutes_to_plan_exit"), _num(facts.get("minutes_before"))
        if minutes is None or before is None:
            return
        at = (facts.get("plan_exit_at") or "")[11:16]
        name = pos.get("display_name") or pos["tradingsymbol"]
        if facts.get("mis_applies"):
            charge = facts.get("auto_square_off_charge") or {}
            tail = (f" Zerodha squares off MIS F&O at {facts.get('mis_square_off_at')}"
                    + (f" (Rs {charge.get('rupees_per_order'):g} + {charge.get('gst_pct'):g} % GST per order)."
                       if _num(charge.get("rupees_per_order")) is not None else "."))
        elif facts.get("mis_applies") is False:
            tail = f" {pos.get('product')}: not auto squared off; overnight carry (D-001)."
        else:
            tail = " Product unknown: the MIS square-off time applies to MIS positions only."
        with self.repo.connect() as conn:
            if minutes <= 0:
                self._emit(conn, pos, "PLAN_EXIT_REACHED", at, pos.get("ltp"), now,
                           f"{at} plan exit reached on {name}, still open.{tail}")
            elif minutes <= before:
                self._emit(conn, pos, "PLAN_EXIT_NEAR", at, pos.get("ltp"), now,
                           f"Plan exit {at} in {minutes} min on {name}.{tail}")

    _tf_cfg: dict | None = None

    def _time_facts(self, pos: dict, now: datetime) -> dict:
        try:
            from orchestrator import option_guide
            if PersonalTracker._tf_cfg is None:
                PersonalTracker._tf_cfg = option_guide.load_config()
            cfg = PersonalTracker._tf_cfg
            expiry = None
            try:
                expiry = date.fromisoformat(str(pos.get("expiry"))[:10]) if pos.get("expiry") else None
            except ValueError:
                expiry = None
            facts = option_guide.time_facts(expiry=expiry, now=now, cfg=cfg, product=pos.get("product"))
            facts["minutes_before"] = (cfg.get("time_stop") or {}).get("minutes_before")
            return facts
        except Exception:  # noqa: BLE001 - unknown times never raise an alert
            return {}

    def _position_added(self, pos: dict, old_qty: float, old_avg: float | None, now: datetime) -> None:
        """T-400 H5: quantity raised on an open leg (INFO fact, once per new quantity)."""
        new_qty = abs(pos.get("quantity") or 0)
        if not old_qty or new_qty <= old_qty:
            return
        lot = _num(pos.get("lot_size")) or 1.0
        added = new_qty - old_qty
        new_avg = _num(pos.get("avg_price"))
        price = (new_avg * new_qty - old_avg * old_qty) / added if new_avg is not None and old_avg is not None else None
        entry, initial = _num(pos.get("anchor_entry")), _num((pos.get("levels") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        r_at_add = (round(side * (price - entry) / abs(entry - initial), 2)
                    if None not in (price, entry, initial) and entry != initial else None)
        lots_added = added / lot
        stop, _ = stop_for_risk(pos)
        loss = self._loss_text(pos, stop).replace(" Loss if the stop fills now:", " Open risk now")
        text = (f"Added {lots_added:g} lot{'s' if lots_added != 1 else ''}"
                + (f" at {price:,.2f}" if price is not None else "")
                + (f" (R-multiple {r_at_add:+.2f} at the add)" if r_at_add is not None else "")
                + f". Now {new_qty / lot:g} lots.{loss}")
        with self.repo.connect() as conn:
            self._emit(conn, pos, "POSITION_ADDED", str(int(new_qty)), price, now, text)

''' + t[end:]

# ── view: risk inputs, risk now, sizing against 1R, time facts ──
rep('''                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "per_trade_limit": risk.get("per_trade_limit"),
                         "within_limit": risk.get("within_limit"), "reward_risk_t1": risk.get("reward_risk_t1")},''',
    '''                "risk": {"rupees_to_stop": risk.get("rupees_to_stop"), "reward_risk_t1": risk.get("reward_risk_t1"),
                         "one_r": self._one_r()},''')
rep('''        view["verdict"] = verdict_for({**view, "levels": view["levels"]}) if is_open else None
        view["sizing"] = sizing_for({**view, "risk": {"per_trade_limit": risk.get("per_trade_limit")}}) if is_open else None
        return view''', '''        view["verdict"] = verdict_for({**view, "levels": view["levels"]}) if is_open else None
        view["sizing"] = sizing_for({**view, "risk": {"one_r": self._one_r()}}) if is_open else None
        costs_cfg = self._costs()
        view["risk_inputs"] = self._risk_inputs(pos, costs_cfg)
        view["risk_now"] = self._risk_now(pos, view["risk_inputs"], costs_cfg) if is_open else None
        view["time_facts"] = self._time_facts(pos, datetime.now(timezone.utc)) if is_open else None
        return view

    def _risk_now(self, pos: dict, inputs: dict, costs_cfg) -> dict:
        """Design 9.2 for an open leg: risk at the current stop (from the average entry, all charges and the exit
        slippage, review M1) in rupees and R, the R-multiple now and the stop used. Unknown -> null + reason."""
        from orchestrator import daily_budget
        at = daily_budget.leg_at_stop(inputs, costs_cfg)
        one_r = self._one_r()
        entry, ltp = _num(pos.get("anchor_entry")), _num(pos.get("ltp"))
        initial = _num(((pos.get("levels_at_entry") or {}).get("stop")))
        if initial is None:
            initial = _num((pos.get("user_plan") or {}).get("initial_stop") or (pos.get("user_plan") or {}).get("stop"))
        side = 1 if pos.get("side") == "BUY" else -1
        risk = None if at["pnl_at_stop"] is None else round(-at["pnl_at_stop"], 2)
        return {"stop": inputs.get("current_stop"), "stop_source": inputs.get("stop_source"),
                "risk_at_stop": risk, "risk_at_stop_r": round(risk / one_r, 2) if risk is not None and one_r else None,
                "exit_charges": at["exit_charges"], "exit_slippage": at["exit_slippage"],
                "entry_charges": at["entry_charges"],
                "r_multiple_now": (round(side * (ltp - entry) / abs(entry - initial), 2)
                                   if None not in (ltp, entry, initial) and entry != initial else None),
                "r_multiple_basis": "the trade's own risk from the stop recorded at entry",
                "reason": at["reason"] if risk is None else None,
                "text": ("UNKNOWN: no stop set" if inputs.get("current_stop") is None else None)}''')

# ── day block: computed budget + discipline facts ──
rep('''        return fills_basis.day_summary(items, today, int(limit) if limit else None)

    @staticmethod
    def _costs_cfg():''', '''        out = fills_basis.day_summary(items, today, int(limit) if limit else None)
        out["budget"] = self._day_budget(records)
        losses = [_parse(r.get("closed_at")) for r in records if r.get("status") == "CLOSED"
                  and _num(r.get("realised")) is not None and r["realised"] < 0 and r.get("closed_at")]
        last = max(losses) if losses else None
        out["last_loss_closed_at"] = _iso(last)
        out["minutes_since_last_loss"] = (round((datetime.now(timezone.utc) - last).total_seconds() / 60, 1)
                                          if last else None)
        return out

    @staticmethod
    def _costs_cfg():''')

# ── user plan: the stop recorded at entry is kept; moves are events (trader review bug) ──
rep('''            pos["user_plan"] = {"stop": stop, "targets": clean, "set_at": _iso(now), "entry_at_set": entry,
                                "source": "USER"}
            self._save(conn, pos, now)
        return {"id": position_id, "user_plan": pos["user_plan"]}''', '''            prior = pos.get("user_plan") or {}
            # Trader review (T-400): R is measured against the stop recorded FIRST (at entry, or the first time the user
            # recorded one), never the latest; the current stop is a separate field and every move is an event.
            initial = _num(prior.get("initial_stop")) if prior else None
            if initial is None:
                initial = _num(prior.get("stop")) if prior else None
            first = initial is None
            moves = list(prior.get("moves") or [])
            if not first and _num(prior.get("stop")) != stop:
                moves.append({"from": prior.get("stop"), "to": stop, "at": _iso(now)})
            pos["user_plan"] = {"stop": stop, "targets": clean, "set_at": _iso(now), "entry_at_set": entry,
                                "source": "USER", "initial_stop": stop if first else initial,
                                "initial_set_at": _iso(now) if first else prior.get("initial_set_at") or prior.get("set_at"),
                                "moves": moves}
            if not first and _num(prior.get("stop")) != stop:
                self._emit(conn, pos, "USER_STOP_MOVED", f"{len(moves)}|{stop}", stop, now,
                           f"{pos['tradingsymbol']}: your stop moved from {prior.get('stop')} to {stop} "
                           f"(R stays measured from the stop recorded first, {initial}).")
            self._save(conn, pos, now)
        return {"id": position_id, "user_plan": pos["user_plan"]}''')

# ── closed view: R from the stop at entry; R gross / net; exit slip ──
rep('''        if stop is None and _num(user_plan.get("stop")) is not None:   # the user's own recorded stop
            stop, stop_source = user_plan["stop"], "USER"
        anchor = pos.get("anchor_entry") or entry
        r_multiple = (round(sign * (exit_ - anchor) / abs(anchor - stop), 2)
                      if None not in (anchor, exit_, stop) and anchor != stop else None)''', '''        initial_user = _num(user_plan.get("initial_stop"))
        if initial_user is None:
            initial_user = _num(user_plan.get("stop"))
        if stop is None and initial_user is not None:   # the user's own stop as FIRST recorded (trader review, T-400)
            stop, stop_source = initial_user, "USER_AT_ENTRY"
        anchor = pos.get("anchor_entry") or entry
        r_multiple = (round(sign * (exit_ - anchor) / abs(anchor - stop), 2)
                      if None not in (anchor, exit_, stop) and anchor != stop else None)
        trade_risk = (abs(anchor - stop) * quantity) if None not in (anchor, stop, quantity) and anchor != stop else None
        r_net = round(net / trade_risk, 2) if net is not None and trade_risk else None
        last_stop = _num(pos.get("current_stop")) if pos.get("current_stop") is not None else _num(user_plan.get("stop"))
        slip = None
        if None not in (last_stop, exit_, quantity) and sign * (exit_ - last_stop) < 0 and "STOP_HIT" in \\
                [e["event_type"] for e in self.events_for(pos["id"])]:
            slip_rs = round(abs(last_stop - exit_) * quantity, 2)
            one_r = self._one_r()
            slip = {"points": round(abs(last_stop - exit_), 2), "rupees": slip_rs, "stop": last_stop,
                    "of_trade_risk": round(slip_rs / trade_risk, 3) if trade_risk else None,
                    "r": round(slip_rs / one_r, 3) if one_r else None,
                    "text": f"Exit {exit_:g} was {abs(last_stop - exit_):.2f} beyond the stop {last_stop:g}: "
                            f"{_fmt_rupees(slip_rs, signed=False)} slip"
                            + (f" ({slip_rs / trade_risk:.2f} of the trade's risk)" if trade_risk else "")}''')
rep('''                "r_multiple": r_multiple,''', '''                "r_multiple": r_multiple, "r_gross": r_multiple, "r_net": r_net,
                "r_basis": "R-multiple of the trade's own risk |entry - stop recorded at entry| (not 1R)",
                "exit_slip": slip, "user_stop_moves": (user_plan.get("moves") or []) if user_plan else [],''')
p.write_text(t, encoding="utf-8")
print("ok")
