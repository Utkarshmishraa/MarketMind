from pathlib import Path


def patch(path, reps):
    p = Path(path)
    t = p.read_text(encoding="utf-8")
    for a, b in reps:
        assert t.count(a) == 1, (path, t.count(a), a[:100])
        t = t.replace(a, b)
    p.write_text(t, encoding="utf-8", newline="\n")


patch(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\tests\test_position_verdict.py", [
    ('''    s = sizing_for({**BASE, "risk": {"per_trade_limit": 1500}, "kind": "OPTION"})
    assert s["one_lot_risk"] == round(46.75 * 65, 2) and s["lots_that_fit"] == 0 and s["flag"] == "SKIP_SIZE"
    assert s["text"] == "skip: one lot exceeds the budget"
    big = sizing_for({**BASE, "avg_price": 110.0, "quantity": 650, "risk": {"per_trade_limit": 1000}, "kind": "OPTION"})
    assert big["lots_that_fit"] == 3 and big["flag"] == "OVER_BUDGET" and big["text"] == "over budget: 3 lots fit"
    assert big["risk_at_stop"] == round(4 * 650, 2)
    ok = sizing_for({**BASE, "avg_price": 110.0, "quantity": 65, "risk": {"per_trade_limit": 1000}, "kind": "OPTION"})
    assert ok["flag"] is None and ok["lots_that_fit"] == 3
    assert sizing_for({**BASE, "risk": {}})["lots_that_fit"] is None''',
     '''    # T-400: the budget is 1R (design example 1: 3,000), never a guardrail rupee test value
    s = sizing_for({**BASE, "risk": {"one_r": 3000.0}, "kind": "OPTION"})
    assert s["one_lot_risk"] == round(46.75 * 65, 2) and s["lots_that_fit"] == 0 and s["flag"] == "SKIP_SIZE"
    assert s["text"] == "skip: one lot is above 1R"
    big = sizing_for({**BASE, "avg_price": 110.0, "quantity": 650, "risk": {"one_r": 1000.0}, "kind": "OPTION"})
    assert big["lots_that_fit"] == 3 and big["flag"] == "OVER_BUDGET" and big["text"] == "over 1R: 3 lots fit"
    assert big["risk_at_stop"] == round(4 * 650, 2)
    ok = sizing_for({**BASE, "avg_price": 110.0, "quantity": 65, "risk": {"one_r": 1000.0}, "kind": "OPTION"})
    assert ok["flag"] is None and ok["lots_that_fit"] == 3
    unknown = sizing_for({**BASE, "risk": {"per_trade_limit": 999}})       # a stale key revives nothing
    assert unknown["lots_that_fit"] is None and unknown["reason"] == "1R unavailable"'''),
    ('''    a = verdict_for({**BASE, "risk": {"per_trade_limit": 1500, "within_limit": False}})''',
     '''    a = verdict_for({**BASE, "risk": {"one_r": 3000.0}})'''),
    ('''        a = verdict_for({**at(ltp), "risk": {"per_trade_limit": 100, "within_limit": False}})''',
     '''        a = verdict_for({**at(ltp), "risk": {"one_r": 100.0}})'''),
])

patch(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\tests\test_personal_net_and_analytics.py", [
    ('''    assert row["stop_source"] == "USER" and row["r_multiple"] == 0.25 and row["outcome"] == "NEITHER"''',
     '''    assert row["stop_source"] == "USER_AT_ENTRY" and row["r_multiple"] == 0.25 and row["outcome"] == "NEITHER"


def test_r_uses_the_user_stop_recorded_first_and_a_move_is_an_event(tracker):
    """Trader review (T-400): R was measured against the LATEST user stop (personal_trades.py _closed_view). It must
    use the stop recorded at entry; the current stop is a separate field and every move is an event."""
    open_pos = {"id": "m", "position_key": "|".join(KEY), "status": "OPEN", "first_seen": "2026-10-06T04:00:00+00:00",
                "tradingsymbol": KEY[1], "exchange": KEY[0], "product": KEY[2], "kind": "OPTION", "side": "BUY",
                "anchor_entry": 100.0, "avg_price": 100.0, "quantity": 150}
    _store(tracker, open_pos)
    first = tracker.set_plan("m", 90.0)["user_plan"]
    assert first["initial_stop"] == 90.0 and first["moves"] == []
    moved = tracker.set_plan("m", 95.0)["user_plan"]
    assert moved["stop"] == 95.0 and moved["initial_stop"] == 90.0
    assert moved["moves"][0]["from"] == 90.0 and moved["moves"][0]["to"] == 95.0
    assert [e["event_type"] for e in tracker.events_for("m")] == ["USER_STOP_MOVED"]
    closed = _closed_pos("m", user_plan=moved, anchor_entry=100.0)
    _store(tracker, closed)
    row = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    # R = (exit avg 102.5 - 100) / (100 - 90) = 0.25 from the FIRST stop (the latest, 95, would give 0.5)
    assert row["stop"] == 90.0 and row["r_multiple"] == 0.25 and row["user_stop_moves"][0]["to"] == 95.0
    assert "not 1R" in row["r_basis"]'''),
])

patch(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\tests\test_personal_trades.py", [
    ('''        self.limit = 7000  # per-trade limit above the 6,300 rule risk, so only the limit test sees LIMIT_* events
''', '''        # T-400: 1R and the daily R come from the Orchestrator risk budget (Kite start-of-day cash); None = 404
        self.budget: dict | None = {"one_r": 7000.0, "daily_limit_r": 3, "equity": 350000.0}
        # the underlying's LTP and ATR(14) per timeframe from the signal engine (None = unavailable)
        self.underlying: dict | None = None
'''),
    ('''        self.daily_limit, self.max_trades = 2500, 2
''', '''        self.max_trades = 2
'''),
    ('''        if request.url.path == "/api/orchestrator/inbox/personal-events":''',
     '''        if request.url.path == "/api/orchestrator/risk-budget":
            return httpx.Response(200, json=self.budget) if self.budget is not None else httpx.Response(503)
        if request.url.path.startswith("/indicators/"):
            if self.underlying is None:
                return httpx.Response(404)
            as_of = (self.clock or datetime.now(timezone.utc)).astimezone(IST).isoformat()
            return httpx.Response(200, json={"as_of": as_of, "price": {"ltp": self.underlying["ltp"]},
                                             "tf": {tf: {"atr14": v} for tf, v in self.underlying["atr"].items()}})
        if request.url.path == "/api/orchestrator/inbox/personal-events":'''),
    ('''                "risk": {"rupees_to_stop": 6300.0, "per_trade_limit": self.limit, "within_limit": 6300.0 <= self.limit,
                         "daily_limit": self.daily_limit, "max_trades_per_day": self.max_trades,
                         "reward_risk_t1": 1.0}})''', '''                "risk": {"rupees_to_stop": 6300.0, "max_trades_per_day": self.max_trades, "reward_risk_t1": 1.0}})'''),
    ('''    cfg.inbox_path, cfg.stop_near_pct_of_risk, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 25, 0''',
     '''    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0'''),
    ('''    assert view["risk"]["rupees_to_stop"] == 6300.0 and view["risk"]["within_limit"] is True''',
     '''    assert view["risk"]["rupees_to_stop"] == 6300.0 and view["risk"]["one_r"] == 7000.0
    assert "within_limit" not in view["risk"] and "per_trade_limit" not in view["risk"]'''),
    ('''def test_stop_near_then_stop_hit_once_each(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 44.0  # 2 points above the stop = 22% of the 9-point risk (threshold 25%)
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))''', '''def test_stop_near_then_stop_hit_once_each(setup):
    """T-400 (review M2): STOP_NEAR is one ATR(5m) of the UNDERLYING from the invalidation (2178, a long PE), in
    underlying points; the old 25 %-of-risk premium threshold is gone."""
    tracker, upstream, _ = setup
    upstream.underlying = {"ltp": 2160.0, "atr": {"5m": 10.0}}      # 18 points = 1.8 ATR away: no alert
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 44.0                                              # premium near the stop: no longer an alert by itself
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert types(tracker) == ["PERSONAL_OPENED"]
    upstream.underlying = {"ltp": 2170.0, "atr": {"5m": 10.0}}      # 8 points = 0.8 ATR: one STOP_NEAR
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))'''),
    ('''    tracker.transport = httpx.MockTransport(handler)
    upstream.ltp = 44.0
    run(sync(upstream, tracker, NOW))''', '''    tracker.transport = httpx.MockTransport(handler)
    upstream.ltp = 44.0
    upstream.underlying = {"ltp": 2170.0, "atr": {"5m": 10.0}}      # within one ATR(5m) of the invalidation 2178
    run(sync(upstream, tracker, NOW))'''),
    ('''    # 2 lots held, stop risk per lot = (55.5-42) x 350 = 4,725 > the 3,500 budget -> over budget (information only)
    assert after["sizing"]["lots_that_fit"] == 1 and after["sizing"]["flag"] == "OVER_BUDGET"
    assert after["sizing"]["text"] == "over budget: 1 lots fit"''', '''    # 2 lots held, stop risk per lot = (55.5-42) x 350 = 4,725; 1R 7,000 -> 1 lot fits -> over 1R (information only)
    assert after["sizing"]["lots_that_fit"] == 1 and after["sizing"]["flag"] == "OVER_BUDGET"
    assert after["sizing"]["text"] == "over 1R: 1 lots fit"
    added = [e for e in upstream.inbox if e["event_type"] == "POSITION_ADDED"]
    assert len(added) == 1 and "Added 1 lot at 60.00" in added[0]["message"]      # T-400 H5 (INFO fact)'''),
    ('''def test_limit_stop_alerts_are_retired_and_budget_is_sizing_only(setup):
    """R-083: the rule stop risks 6,300 against a 1,500 budget -> NO LIMIT_* event, no tighter stop; sizing says skip."""
    tracker, upstream, _ = setup
    upstream.limit = 1500''', '''def test_limit_stop_alerts_are_retired_and_budget_is_sizing_only(setup):
    """R-083: one lot risks 3,150 at the rule stop against 1R 3,000 -> NO LIMIT_* event, no tighter stop; sizing
    says skip (T-400: the budget is 1R, not a guardrail rupee test value)."""
    tracker, upstream, _ = setup
    upstream.budget = {"one_r": 3000.0, "daily_limit_r": 3, "equity": 150000.0}'''),
    ('''    assert item["sizing"]["text"] == "skip: one lot exceeds the budget"''',
     '''    assert item["sizing"]["text"] == "skip: one lot is above 1R"'''),
    ('''def test_daily_limit_reached_alert_is_raised_once_and_is_switchable(setup):
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5)]
    scenario(upstream, [kite_row(350, 51.0, 52.0)], [fill("BUY", 350, 51.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))                    # levels now known (daily limit 2,500)''',
     '''def test_daily_budget_used_alert_is_raised_once_on_the_realised_net_loss(setup):
    """T-400 H4 / review M7: DAILY_BUDGET_USED (CRITICAL) once a day when the REALISED net loss reaches the computed
    daily budget (daily R x 1R = 2 x 1,000); it replaces the guardrail DAILY_LIMIT_REACHED."""
    tracker, upstream, _ = setup
    upstream.budget = {"one_r": 1000.0, "daily_limit_r": 2, "equity": 100000.0}
    t = [NOW + timedelta(minutes=m) for m in (0, 5)]
    scenario(upstream, [kite_row(350, 51.0, 52.0)], [fill("BUY", 350, 51.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))
    assert not [e for e in upstream.inbox if e["event_type"] == "DAILY_BUDGET_USED"]   # open risk alone never fires H4'''),
    ('''    alerts = [e for e in upstream.inbox if e["event_type"] == "DAILY_LIMIT_REACHED"]
    assert len(alerts) == 1 and "daily limit" in alerts[0]["message"]
    assert tracker.positions(NOW)["day"]["realised"] == -2800.0''', '''    alerts = [e for e in upstream.inbox if e["event_type"] == "DAILY_BUDGET_USED"]
    assert len(alerts) == 1 and "has used your daily budget" in alerts[0]["message"]
    assert "nothing is blocked and no order is placed" in alerts[0]["message"]
    assert not [e for e in upstream.inbox if e["event_type"] == "DAILY_LIMIT_REACHED"]
    day = tracker.positions(NOW)["day"]
    assert day["realised"] == -2800.0 and day["budget"]["realised_net"] < -2800.0 and day["budget"]["daily_budget"] == 2000.0'''),
    ('''    tracker.cfg.daily_limit_alert = False''', '''    tracker.cfg.daily_limit_alert = False
    upstream.budget = {"one_r": 1000.0, "daily_limit_r": 2, "equity": 100000.0}'''),
    ('''    assert not [e for e in upstream.inbox if e["event_type"] == "DAILY_LIMIT_REACHED"]''',
     '''    assert not [e for e in upstream.inbox if e["event_type"] in ("DAILY_LIMIT_REACHED", "DAILY_BUDGET_USED",
                                                                  "DAILY_BUDGET_LOW")]'''),
])
print("ok")
