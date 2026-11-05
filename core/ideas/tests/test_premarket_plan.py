"""T-337: the game-plan read model. Pure build_plan with fixtures; no Kite, no network, no engine."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from pathlib import Path

from ideas import premarket_plan as pp

NOW = datetime(2026, 10, 6, 3, 40, tzinfo=timezone.utc)   # 09:10 IST


def _all_null(block, keys):
    return all(block[k] is None and k in block["reasons"] for k in keys)


def test_all_unknown_is_null_with_reasons_and_never_raises():
    plan = pp.build_plan({}, NOW)
    assert plan["schema"] == "premarket_plan/1" and plan["label"] == "Decision support - not orders"
    for sym in pp.INDICES:
        d = plan["backdrop"]["indices"][sym]
        assert _all_null(d, ["spot", "pdc", "pdh", "pdl", "gap_pct", "pcr", "max_pain", "support_wall", "resistance_wall"])
    assert plan["backdrop"]["regime"]["canonical"] is None and plan["backdrop"]["regime"]["reasons"]["canonical"]
    assert plan["backdrop"]["india_vix"]["value"] is None and plan["backdrop"]["india_vix"]["reasons"]["value"]
    assert plan["risk"]["equity"] is None and "Kite margins not read yet" in plan["risk"]["reasons"]["one_r_rupees"]
    # T-882: no 1R or daily budget sentence; the unknown Kite cash is a word with its reason, never a number
    assert "Kite start-of-day cash: UNAVAILABLE (Kite margins not read yet" in plan["risk"]["words"]
    assert "1R" not in plan["risk"]["words"] and "Daily budget" not in plan["risk"]["words"]
    assert plan["calendar"]["fno_ban"] is None and plan["calendar"]["reasons"]["fno_ban"]
    assert plan["calendar"]["holiday_adjacent"] is None and plan["calendar"]["events_today"] == []
    assert plan["watch"]["picks"] == [] and plan["watch"]["reasons"]["picks"] and plan["watch"]["reasons"]["scanner"]
    assert plan["yesterday"]["counts"] is None
    states = {c["id"]: c["state"] for c in plan["checklist"]}
    assert states["kite"] == "UNKNOWN" and states["go_no_go"] == "UNKNOWN" and states["engine"] == "UNKNOWN"


def test_full_data_plan():
    ctx = {"available": True, "spot": 24600.0, "previous_close": 24500.0, "source": "KITE_LIVE", "as_of": "2026-10-06T03:30:00+00:00",
           "stale": False, "pcr": {"value": 1.2, "band": "PUT_HEAVY"}, "max_pain": {"strike": 24500},
           "walls": {"support": {"strike": 24400}, "resistance": {"strike": 24800}}}
    scanner = {"mode": "LIVE", "stale": False,
               "context": [{"symbol": "NIFTY", "pdc": 24500, "pdh": 24650, "pdl": 24300, "gap_pct": 0.4, "ltp": 24610}],
               "rising": [{"symbol": "SBIN", "ltp": 820, "change_pct": 2.1, "pdc": 803, "pdh": 815, "pdl": 790, "tags": ["BREAKOUT_PDH"]}],
               "falling": [{"symbol": "ITC", "ltp": 400, "change_pct": -1.5, "pdc": 406, "pdh": 410, "pdl": 399, "tags": []}]}
    picks = {"picks": [{"symbol": "RELIANCE", "side": "BUY", "status": "WATCHING", "rank": 1, "tags": ["GAP_UP"],
                        "levels": {"entry": 1500.0, "stop": 1480.0, "targets": [1530.0, 1550.0], "rr_t1": 1.5}}]}
    outcomes = {"session": "2026-10-05", "summary": {"counts": {"triggered": 3, "t1_before_stop": 1, "stop_first": 1, "open": 0, "not_entered": 1}, "win_rate": 0.5},
                "items": [{"provenance": "LIVE", "r_multiple": 1.5}, {"provenance": "LIVE", "r_multiple": -1.0}, {"provenance": "DEMO", "r_multiple": 9}]}
    risk = {"trading": {"max_risk_per_trade_rupees": 999, "max_daily_loss_rupees": 999, "max_trades_per_day": 5, "max_open_trades": 1, "max_consecutive_losses": 2},
            "idea_gate": {"market_open_ist": "09:15"}}
    plan = pp.build_plan({
        "contexts": {"NIFTY": ctx}, "scanner": scanner, "picks": picks, "indices": {"vix": {"current": 13.4}},
        "regime": {"regime": "TRENDING_BULLISH", "confidence": 0.7}, "regime_at": "2026-10-05T10:00:00+05:30",
        "budget": {"equity": 500000, "one_r": 5000, "risk_pct": 1.0, "confirmed": True, "daily_limit_r": 3,
                   "daily_budget_rupees": 15000, "equity_source": "KITE_MARGINS"}, "risk": risk, "alerts": {"opening_quiet": {"minutes": 15}},
        "events": [{"date": date(2026, 10, 6), "kind": "RBI_POLICY", "label": "RBI policy", "symbols": [], "source": "rbi"}],
        "banned": ["IDEA"], "holidays": {"2026-10-07"}, "outcomes": outcomes, "outcomes_date": date(2026, 10, 5),
        "kite_state": "VALID", "go_no_go": {"verdict": "GO", "at": "06/10 08:30"}, "mode": {"mode": "PRE_OPEN", "label": "Pre-open"},
        "calendar": {"state": "OK", "detail": "holiday calendar verified through 2026-12-31"}}, NOW)
    nifty = plan["backdrop"]["indices"]["NIFTY"]
    assert nifty["pdc"] == 24500 and nifty["pdh"] == 24650 and nifty["spot_vs_pdc_pct"] == 0.41 and nifty["gap_pct"] == 0.4
    assert nifty["pcr"] == 1.2 and nifty["max_pain"] == 24500 and nifty["support_wall"]["strike"] == 24400
    assert plan["backdrop"]["indices"]["BANKNIFTY"]["spot"] is None
    assert plan["backdrop"]["regime"]["canonical"] == "TREND_UP" and plan["backdrop"]["india_vix"]["value"] == 13.4
    # T-362 / D-006: a legacy risk.yaml `trading` block is ignored; personal limits are advisory guardrails (off here)
    # T-400: 1R and the daily budget are computed from Kite start-of-day cash; a stale legacy block revives nothing
    assert "Rs 999" not in plan["risk"]["words"]
    # T-882: the plan states the Kite cash fact and what each card shows; no 1R or daily budget sentence
    assert "Kite start-of-day cash Rs 500,000." in plan["risk"]["words"]
    assert "No personal risk percent or daily budget" in plan["risk"]["words"]
    assert "1R" not in plan["risk"]["words"] and "Daily budget Rs" not in plan["risk"]["words"]
    assert plan["calendar"]["events_today"][0]["kind"] == "RBI_POLICY" and plan["calendar"]["fno_ban"] == ["IDEA"]
    assert plan["calendar"]["holiday_adjacent"] == ["Tomorrow is an exchange holiday"]
    pick = plan["watch"]["picks"][0]
    assert pick["triggers"][0].startswith("If a 5-minute bar closes above 1,500 then") and "1,480" in pick["triggers"][0]
    assert plan["watch"]["rising"][0]["triggers"][0] == "If a 5-minute bar closes above PDH 815 then it is a breakout of yesterday's high (a brief touch is not enough)."
    assert plan["yesterday"]["total_r"] == 0.5 and plan["yesterday"]["r_known"] == 2   # the DEMO row is excluded
    states = {c["id"]: c["state"] for c in plan["checklist"]}
    assert states == {"kite": "OK", "go_no_go": "OK", "engine": "OK", "session": "OK", "quiet": "INFO", "calendar": "OK"}
    assert any("09:15-09:30" in c["detail"] for c in plan["checklist"])


def test_sell_pick_triggers_use_existing_levels_only():
    lines = pp.pick_triggers({"side": "SELL", "levels": {"entry": 100, "stop": 102, "targets": [97]}})
    assert lines[0].startswith("If a 5-minute bar closes below 100 then") and "stop 102" in lines[0] and "97" in lines[0]
    assert pp.pick_triggers({"side": "BUY", "levels": {"entry": None, "stop": 1}}) == []


def test_go_no_go_file_reader(tmp_path: Path):
    assert pp.read_go_no_go(tmp_path)["verdict"] is None
    (tmp_path / "go-no-go-20261006-083000.md").write_text("# Morning go/no-go - NO-GO\n", encoding="utf-8")
    (tmp_path / "go-no-go-20261005-083000.md").write_text("# Morning go/no-go - GO\n", encoding="utf-8")
    got = pp.read_go_no_go(tmp_path)
    assert got["verdict"] == "NO-GO" and got["at"] == "06/10 08:30"
    assert pp.read_go_no_go(tmp_path / "missing")["reason"]


def test_service_survives_failing_sources_and_caches():
    calls = {"n": 0}

    async def boom():
        calls["n"] += 1
        raise RuntimeError("down")

    async def ok():
        return {"mode": "PRE_OPEN", "label": "Pre-open"}

    svc = pp.PremarketPlanService({"contexts": boom, "scanner": boom, "mode": ok}, cache_seconds=60, clock=lambda: NOW)
    first = asyncio.run(svc.plan())
    assert first["session_mode"] == "PRE_OPEN" and first["watch"]["reasons"]["scanner"]
    asyncio.run(svc.plan())
    assert calls["n"] == 2   # the second plan() is served from the cache


def test_no_order_or_kite_calls():
    base = Path(pp.__file__).parent
    text = "".join((base / n).read_text(encoding="utf-8") for n in ("premarket_plan.py", "premarket_plan_router.py"))
    for banned in ("place_order", "modify_order", "cancel_order", "kiteconnect", "api.kite.trade"):
        assert banned not in text


def test_t772_index_levels_come_from_the_scanner_rows_named_as_kite_names_them():
    """T-772 (15 Oct): the live scanner sends 'NIFTY 50' / 'NIFTY BANK' rows (now with pdh/pdl); the plan looked up
    'NIFTY' / 'BANKNIFTY', so PDH/PDL read 'not held for the index' while the chart drew them."""
    scanner = {"mode": "LIVE", "stale": False, "context": [
        {"symbol": "NIFTY 50", "pdc": 22700.0, "pdh": 22721.95, "pdl": 22610.4, "ltp": 22750.0},
        {"symbol": "NIFTY BANK", "pdc": 55300.0, "pdh": 55420.0, "pdl": 55010.0, "ltp": 55600.0}]}
    plan = pp.build_plan({"scanner": scanner}, NOW)
    nifty, bank = plan["backdrop"]["indices"]["NIFTY"], plan["backdrop"]["indices"]["BANKNIFTY"]
    assert (nifty["pdh"], nifty["pdl"], nifty["pdc"]) == (22721.95, 22610.4, 22700.0)
    assert (bank["pdh"], bank["pdl"]) == (55420.0, 55010.0)
    assert "pdh" not in nifty["reasons"] and "pdl" not in bank["reasons"]


def test_t772_recurring_index_levels_come_from_the_closed_daily_candle_without_the_scanner():
    """T-772 RECURRING (live 16-17 Oct): the scanner fills its index context only after the 08:45 warm-up on a trading
    day, so before that (and on weekends / after a restart) PDH / PDL were null. Yesterday's high and low are fixed after
    the close: they come from the stored closed daily candle (Kite daily, idea_daily_bars), as the chart does. Today's
    (unfinished) bar is never used."""
    from ideas.ideas.series import IST, Bar
    day = lambda d, o, h, l, c: Bar(datetime(2026, 10, d, tzinfo=IST), o, h, l, c, 0)
    daily = {"NIFTY": [day(2, 22500, 22650, 22480, 22600), day(3, 22600, 22721.95, 22610.4, 22700), day(6, 22700, 22800, 22690, 22790)],
             "BANKNIFTY": [day(3, 55100, 55420, 55010, 55300)]}
    plan = pp.build_plan({"scanner": {"mode": "LIVE", "stale": False, "context": []}, "daily": daily}, NOW)   # NOW = Tue 6 Oct
    nifty, bank = plan["backdrop"]["indices"]["NIFTY"], plan["backdrop"]["indices"]["BANKNIFTY"]
    assert (nifty["pdh"], nifty["pdl"], nifty["pdc"]) == (22721.95, 22610.4, 22700)
    assert (bank["pdh"], bank["pdl"], bank["pdc"]) == (55420, 55010, 55300)
    assert nifty["levels_session"] == "2026-10-03" and "daily candle" in nifty["levels_source"]
    assert "pdh" not in nifty["reasons"] and "pdl" not in bank["reasons"]


def test_t772_daily_candle_wins_over_the_scanner_and_absence_is_explained():
    from ideas.ideas.series import IST, Bar
    daily = {"NIFTY": [Bar(datetime(2026, 10, 5, tzinfo=IST), 1, 22721.95, 22610.4, 22700, 0)]}
    scanner = {"mode": "LIVE", "stale": False, "context": [{"symbol": "NIFTY 50", "pdh": 22720.0, "pdl": 22611.0, "pdc": 22699.0}]}
    nifty = pp.build_plan({"scanner": scanner, "daily": daily}, NOW)["backdrop"]["indices"]["NIFTY"]
    assert (nifty["pdh"], nifty["pdl"]) == (22721.95, 22610.4)
    empty = pp.build_plan({"scanner": None, "daily": None}, NOW)["backdrop"]["indices"]["NIFTY"]
    assert empty["pdh"] is None and "daily candle" in empty["reasons"]["pdh"]


def test_t966_an_expired_plan_is_served_at_once_while_one_background_build_replaces_it():
    """T-966 (17 Oct live: GET /premarket-plan took 5.9 s, a cold Insight read, and held the Desk's plan row): past
    cache_seconds a plan younger than serve_while_rebuilding_seconds comes back at once, marked rebuilding with its own
    as_of; ONE background build replaces it. Without the window (old behaviour) every expired read waits for the build."""
    # R11-37: no wall time. The cache ages on the service's own clock (ideas.clock, a ManualClock moved by the test) and
    # the contexts source answers only when the test opens the gate, so "at once" means "while the build is held".
    from ideas import clock as clk

    async def scenario(window):
        builds = {"n": 0}
        gate = {"open": None}

        async def contexts():
            builds["n"] += 1
            if gate["open"] is not None:
                await gate["open"].wait()
            return {}

        async def ok():
            return {"mode": "PRE_OPEN", "label": "Pre-open"}

        clock = clk.ManualClock(NOW)
        with clk.use(clock):
            svc = pp.PremarketPlanService({"contexts": contexts, "mode": ok}, cache_seconds=0.05, clock=lambda: NOW,
                                          serve_while_rebuilding_seconds=window)
            first = await svc.plan()
            clock.advance(0.06)                  # the plan is now past cache_seconds
            gate["open"] = asyncio.Event()       # the next build is held until released
            reads = asyncio.ensure_future(asyncio.gather(svc.plan(), svc.plan(), svc.plan()))
            for _ in range(5):
                await asyncio.sleep(0)
            at_once = reads.done()
            gate["open"].set()
            again = await reads
            if svc._rebuild is not None:
                await svc._rebuild               # the background build lands
            return first, again, at_once, builds["n"], svc._cached[1]

    first, again, at_once, n, latest = asyncio.run(scenario(120.0))
    assert at_once, "an expired plan must not wait for the held rebuild"
    assert all(a["rebuilding"] is True and a["as_of"] == first["as_of"] for a in again)
    assert n == 2, "three reads during one rebuild start ONE background build"
    assert "rebuilding" not in latest and "rebuilding" not in first
    _, again_old, at_once_old, n_old, _ = asyncio.run(scenario(0.0))
    assert not at_once_old and n_old == 2   # window 0: the read waits (the reads share one build under the lock)
    assert all("rebuilding" not in a for a in again_old)


def test_t1218_morning_brief_uses_existing_levels_and_marks_missing_data():
    plan = pp.build_plan({}, NOW)
    brief = plan["morning_brief"]
    assert brief["bias"]["value"] == "UNAVAILABLE" and brief["bias"]["reason"]
    assert brief["levels"]["above"]["text"].startswith("above: no level on record (")
    assert brief["levels"]["below"]["text"].startswith("below: no level on record (")
    assert brief["india_vix"]["value"] is None and brief["india_vix"]["reason"]
    assert brief["pcr"]["value"] is None and brief["pcr"]["reason"]
    assert brief["events"]["items"] == [] and brief["events"]["reason"]
    assert brief["fno_ban"]["items"] is None and brief["fno_ban"]["reason"]


def test_t1218_brief_levels_are_existing_values_with_source_and_stale_state():
    from ideas.ideas.series import Bar, IST
    ctx = {"available": True, "spot": 101, "previous_close": 100, "source": "Insight", "as_of": "2026-10-06T09:00:00+05:30",
           "stale": True, "pcr": {"value": 1.2}, "max_pain": {"strike": 105},
           "walls": {"support": {"strike": 95}, "resistance": {"strike": 110}}}
    daily = {"NIFTY": [Bar(NOW.replace(day=5).astimezone(IST), 100, 102, 98, 100, 0)]}
    plan = pp.build_plan({"contexts": {"NIFTY": ctx}, "daily": daily, "scanner": {"stale": False}}, NOW)
    brief = plan["morning_brief"]
    # T-2382: one closed candle holds no daily ATR, so no ladder step: said honestly; the OI levels stay as context
    assert brief["levels"]["above"]["text"].startswith("above 102: no further level above is on record (no daily ATR")
    assert brief["levels"]["below"]["text"].startswith("below 98: no further level below is on record (no daily ATR")
    assert [(v["label"], v["value"]) for v in brief["levels"]["option_interest"]] == [("OI resistance", 110), ("OI support", 95), ("max pain", 105)]
    assert all(level["source"] and level["as_of"] and level["stale"] for level in brief["levels"]["option_interest"])
    for side in ("above", "below"):
        assert side in brief["levels"]
        assert brief["levels"][side]["trigger"]["source"]
        assert all(level["source"] and level["as_of"] for level in brief["levels"][side]["next"])
        assert all(level["stale"] for level in brief["levels"][side]["next"])
    assert brief["pcr"]["stale"] is True


def test_t1218_evening_recap_is_hidden_before_close_and_sourced_after_close():
    outcomes = {"session": "2026-10-06", "as_of": "2026-10-06T15:45:00+05:30",
                "summary": {"counts": {"triggered": 3, "t1_before_stop": 1, "stop_first": 1}, "realised_r": {"sum": 0.5, "n": 2}},
                "items": [{"provenance": "LIVE", "symbol": "NIFTY", "r_multiple": 1.5},
                          {"provenance": "LIVE", "symbol": "BANKNIFTY", "r_multiple": -1.0},
                          {"provenance": "DEMO", "symbol": "IGNORED", "r_multiple": 99}]}
    before = pp.build_plan({"today_outcomes": outcomes, "today_outcomes_date": date(2026, 10, 6)}, NOW)
    assert before["evening_recap"]["visible"] is False
    after_time = NOW.replace(hour=10, minute=15)
    after = pp.build_plan({"today_outcomes": outcomes, "today_outcomes_date": date(2026, 10, 6)}, after_time)
    recap = after["evening_recap"]
    assert recap["visible"] is True
    assert (recap["ideas"], recap["hits"], recap["stops"], recap["total_r"]) == (3, 1, 1, 0.5)
    assert recap["biggest_mover"] == {"symbol": "NIFTY", "r": 1.5, "source": "ideas service session outcomes",
                                      "as_of": outcomes["as_of"]}


# -- T-1448: the day's NIFTY plan stays readable all session (by its event id, not the paged feed) -----------------------
def _index_plan(inbox, day: date) -> None:
    payload = {"symbol": "NIFTY", "bullish_above": 25210.5, "bearish_below": 25080.0, "upside": [25260, 25300, 25380],
               "downside": [25030, 24990, 24910], "atr": 190.0, "previous_close": 25150.0, "session": day.isoformat(),
               "contracts": {"CE": {"label": "NIFTY 28 OCT 25200 CE", "lot_size": 75}}, "contract_reasons": {"PE": "no PE contract"}}
    inbox.accept(event_id=pp.index_plan_event_id(day), source="IDEAS", category="INDEX_PLAN", title="INTRADAY LEVELS · NIFTY",
                 message="Bias: bullish above 25,210; bearish below 25,080.", payload=payload, symbol="NIFTY",
                 event_at=f"{day.isoformat()}T09:30:00+05:30")


def test_t1448_lapsed_plan_with_600_newer_rows_is_still_today_s_plan(tmp_path: Path):
    from ideas.inbox import Inbox
    inbox = Inbox(tmp_path / "live.db")
    inbox.initialize()
    today = date(2026, 10, 23)
    for back in (1, 2, 3, 4, 7, 8):   # Thu 22 .. Thu 15 Oct (no weekend rows): the newest five are history
        _index_plan(inbox, date.fromordinal(today.toordinal() - back))
    _index_plan(inbox, today)
    assert inbox.lapse(pp.index_plan_event_id(today), "end of session")   # the 15:40 sweep
    with inbox.connect() as conn:   # 600 newer rows page the plan out of the /inbox?limit=500 feed
        for n in range(600):
            inbox.accept_in(conn, event_id=f"noise-{n}", source="IDEAS", category="STOCK_IDEA", title="t", message="m",
                            payload={"n": n}, event_at=f"{today.isoformat()}T15:{n % 60:02d}:00+05:30")
    assert pp.index_plan_event_id(today) not in {r["event_id"] for r in inbox.items(limit=500)}

    after_close = datetime(2026, 10, 23, 10, 20, tzinfo=timezone.utc)   # 15:50 IST
    plans = pp.read_index_plans(inbox, today)
    plan = pp.build_plan({"index_plans": plans, "regime": {"regime": "TRENDING_BULLISH"},
                          "regime_at": "2026-10-23T09:20:00+05:30"}, after_close)
    sp = plan["session_plan"]
    assert sp["status"] == "LAPSED" and sp["reason"] is None
    t = sp["today"]
    assert t["set_at_ist"] == "09:30" and t["set_at"] == "2026-10-23T09:30:00+05:30"
    assert t["window_closes_ist"] == "15:40" and t["lapsed_at"] is not None   # the approval_lapse rule's close (FO.close)
    assert t["levels"]["bullish_above"] == 25210.5 and t["levels"]["bearish_below"] == 25080.0
    assert t["levels"]["upside"] == [25260, 25300, 25380] and t["contracts"]["CE"]["label"] == "NIFTY 28 OCT 25200 CE"
    assert t["text"] == "Bias: bullish above 25,210.5; bearish below 25,080."
    assert [h["session"] for h in sp["history"]] == ["2026-10-22", "2026-10-21", "2026-10-20", "2026-10-19", "2026-10-16"]
    assert all(h["status"] == "LAPSED" for h in sp["history"])   # earlier days: their window passed
    assert sp["bias"]["value"] == "TREND_UP" and sp["bias"]["as_of"] == "2026-10-23T09:20:00+05:30" and sp["bias"]["stale"] is False


def test_t1448_plan_is_pending_inside_its_window_and_unavailable_when_missing(tmp_path: Path):
    from ideas.inbox import Inbox
    inbox = Inbox(tmp_path / "live.db")
    inbox.initialize()
    today = date(2026, 10, 23)
    morning = datetime(2026, 10, 23, 5, 30, tzinfo=timezone.utc)   # 11:00 IST
    missing = pp.build_plan({"index_plans": pp.read_index_plans(inbox, today),
                             "regime": {"regime": "RANGE"}, "regime_at": "2026-10-22T15:20:00+05:30"}, morning)["session_plan"]
    assert missing["status"] == "UNAVAILABLE" and missing["today"] is None and "09:30" in missing["reason"]
    assert missing["bias"]["stale"] is True and "2026-10-22" in missing["bias"]["stale_reason"]   # yesterday's regime
    unreadable = pp.build_plan({}, morning)["session_plan"]
    assert unreadable["status"] == "UNAVAILABLE" and "inbox" in unreadable["reason"]
    _index_plan(inbox, today)
    sp = pp.build_plan({"index_plans": pp.read_index_plans(inbox, today)}, morning)["session_plan"]
    assert sp["status"] == "PENDING" and sp["today"]["lapsed_at"] is None and sp["today"]["window_closes_ist"] == "15:40"


def test_t1448_service_reads_the_index_plan_source():
    async def plans():
        return {"today": None, "history": []}
    svc = pp.PremarketPlanService({"index_plans": plans}, clock=lambda: NOW)
    sp = asyncio.run(svc.plan())["session_plan"]
    assert sp["status"] == "UNAVAILABLE" and "no NIFTY plan recorded today" in sp["reason"]


def test_evening_recap_total_r_reads_the_session_outcomes_summary_shape():
    """Live 29 Oct 07:13: "Ideas 129 Hits 29 Stops 31 Total R Not available (no settled live idea has a computable R)".
    session_outcomes.summarise gives realised_r as {"sum", "n"}; the recap read it as a number, so it was always None.
    Fixture built by the real summarise (SIMULATED rows, fixed clock)."""
    from ideas import session_outcomes as so
    live = [{"provenance": "LIVE", "outcome": o, "r_multiple": r, "family": "F", "net_rupees_1_lot": None,
             "failure_code": None} for o, r in (("T1_BEFORE_STOP", 1.5), ("STOP_FIRST", -1.0), ("OPEN", None))]
    summary = so._total(live, "r_multiple")
    assert summary == {"sum": 0.5, "n": 2}
    outcomes = {"session": "2026-10-28", "as_of": "2026-10-29T07:13:00+05:30",
                "summary": {"counts": {"triggered": 3, "t1_before_stop": 1, "stop_first": 1}, "realised_r": summary},
                "items": live}
    recap = pp.evening_recap_block(outcomes, date(2026, 10, 28), NOW)
    assert recap["total_r"] == 0.5 and recap["reasons"] == {}
    none_settled = {**outcomes, "summary": {**outcomes["summary"], "realised_r": {"sum": None, "n": 0}}}
    assert pp.evening_recap_block(none_settled, date(2026, 10, 28), NOW)["reasons"]["total_r"]


def test_t2176_closed_option_levels_carry_the_session_they_belong_to():
    """Live 29 Oct 07:15: a KITE_CLOSED context with as_of null left the OI walls, max pain, PCR and previous close
    with no as-of ('time not recorded'). Off-market they are stamped with the session whose close began the quiet
    spell (shared.session.quiet_since: Wed 28 Oct), which the web reads as 'close of 28 Oct'."""
    now = datetime(2026, 10, 29, 1, 45, tzinfo=timezone.utc)   # Thu 29 Oct 07:15 IST, before the pre-open
    ctx = {"available": True, "spot": 24600.0, "previous_close": 24500.0, "source": "KITE_CLOSED", "as_of": None,
           "live": False, "stale": True, "pcr": {"value": 1.1}, "max_pain": {"strike": 24700},
           "walls": {"support": {"strike": 24300}, "resistance": {"strike": 24900}}}
    plan = pp.build_plan({"contexts": {"NIFTY": ctx}}, now)
    nifty = plan["backdrop"]["indices"]["NIFTY"]
    assert nifty["as_of"] is None and nifty["close_session"] == "2026-10-28" and nifty["pdc_as_of"] == "2026-10-28"
    brief = plan["morning_brief"]
    levels = brief["levels"]["option_interest"]
    assert {lv["label"] for lv in levels} >= {"OI resistance", "OI support", "max pain"}
    for lv in levels + [brief["pcr"], brief["levels"]["above"]["trigger"]]:
        assert lv["as_of"] == "UNAVAILABLE (session date 2026-10-28; close time not recorded)", lv
    # in session a closed context borrows no date (prices can move: fail closed), and a live one never does
    in_session = pp.build_plan({"contexts": {"NIFTY": ctx}}, datetime(2026, 10, 29, 5, 0, tzinfo=timezone.utc))
    assert in_session["backdrop"]["indices"]["NIFTY"]["close_session"] is None
    assert in_session["morning_brief"]["pcr"]["as_of"] is None
    live = pp.build_plan({"contexts": {"NIFTY": {**ctx, "live": True, "source": "KITE_LIVE"}}}, now)
    assert live["backdrop"]["indices"]["NIFTY"]["close_session"] is None
