"""T-3200 (owner, 7 Nov 2026): the filter on what may sound and the confidence label. Ideas and times are SIMULATED (fixed clock); no Kite, no orders. Each test fails on the code before the change."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pytest

from ideas import alert_budget, why_quiet
from ideas.alerts import alert_confidence as ac
from ideas.alerts import alert_filter as af
from ideas.alerts import filter_facts as ff
from ideas.alerts import service as alert_service
from ideas.ideas import desk_action
from ideas.ideas.series import IST
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t2014_side_cap_and_direction import _config, _option, _save, store  # noqa: F401

REAL = alert_budget.load_config()
ON = {"enabled": True, "pick": "first", "max_open_per_side": 0, "switches": {"spread": "half-spread <= 1.5 %"}}


def quote(bid=99.0, ask=100.0, when="10:05", oi=100000, volume=50000, depth=True) -> dict:
    body = {"timestamp": at(when).isoformat(), "leg": {"bidprice": bid, "askPrice": ask, "totalTradedVolume": volume, "openInterest": oi}}
    if depth:
        body["depth"] = {"buy": [[bid, 500, 1]], "sell": [[ask, 400, 1]]}
    return body


def switched(monkeypatch, store, raw=None, quotes=None, confidence=False) -> None:  # noqa: F811
    cfg = af.load(raw or ON)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_filter": cfg, "alert_confidence": confidence})
    held = quotes if quotes is not None else {}
    store.alert_filter_quote = lambda ts: held.get(ts, quote())


def log(store, idea_id: str) -> list[tuple]:  # noqa: F811
    with store.connect() as conn:
        return [tuple(r) for r in conn.execute("SELECT type, shown, reason FROM idea_notify_log WHERE idea_id=? ORDER BY rowid", (idea_id,))]


def inbox_ids(store) -> set[str]:  # noqa: F811
    return {r["payload"].get("idea_id") for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST"], limit=500)}


def stored(store, idea_id: str) -> bool:  # noqa: F811
    with store.connect() as conn:
        return conn.execute("SELECT 1 FROM ideas WHERE idea_id=?", (idea_id,)).fetchone() is not None


def test_the_shipped_filter_is_on_at_level_e_and_the_label_is_on():
    cfg = alert_budget.load_config()
    assert cfg["alert_confidence"] is True
    f = cfg["alert_filter"]
    assert f["rung"] == "E very strict" and f["max_open_per_side"] == 0
    assert f["switches"] == {"spread": "half-spread <= 3 %", "oi": "OI >= 100 lots", "dte": "expiry >= 7 days", "nifty_side": "NIFTY today with >= 0.2 %", "row": "not row STAGED_BREAKDOWN", "rsi_candle": "RSI candle >=60",
                             "strength": "stronger than NIFTY", "stretch": "on the right side of day EMA20", "volume_ratio": "volume >= 1.5 x usual"}   # level E as the report wrote it


def test_every_reason_reads_in_plain_words_never_a_code():
    codes = ["duplicate_contract", "side_held", "side_full", "liquidity", "liquidity_unknown", *[n for n in af.SWITCHES if n not in af.LIQUIDITY], "row"]
    codes += [f"{c}_unknown" for c in [*af.SWITCHES, "row"] if c not in af.LIQUIDITY]
    for code in codes:
        words = why_quiet.reason_text(f"alert_filter:{code}")
        assert words.startswith("the alert filter: ") and "_" not in words and "not recorded" not in words, code
    assert set(af.SWITCHES) <= set(af.SWITCH_WORDS)
    assert why_quiet.reason_text("session_budget") == "the day's alert budget was full"


def test_the_family_verdict_says_why_in_words():
    ideas = [{"idea_id": "a", "family": "MY_X", "entry_at": "t"}]
    notify = [{"idea_id": "a", "family": "MY_X", "shown": 0, "reason": "alert_filter:results_unknown"}]
    verdict = why_quiet.summarize(ideas, notify, {})[0]["verdict"]
    assert verdict == "Nothing alerted: 1 held back (1 the alert filter: the results calendar could not be read)"


def test_the_desk_states_the_level_and_expects_mostly_calls_never_calls_only():
    line = why_quiet.filter_line(alert_budget.load_config()["alert_filter"])
    assert "level E very strict" in line["text"] and "mostly calls" in line["text"] and "not a rule against puts" in line["text"]
    assert "303 calls and 68 puts" in line["text"] and "calls only" not in line["text"].lower()
    assert "After 5 alerts in a session an alert needs a confidence label low of at least 20 %; after 8, at least 25 %." in line["text"]
    assert why_quiet.filter_line(None) is None   # off: nothing is said


def test_a_filtered_idea_never_reaches_the_alert_service_so_it_never_joins_a_signal_group(store, monkeypatch):  # noqa: F811
    """Filter and grouping on one idea: the filter decides first, in the store. A side already open keeps the next row quiet before grouping could list it; the first alert's group stays that one setup."""
    _config(monkeypatch)
    switched(monkeypatch, store)
    a = _option(1)
    b = _option(1, when="10:10")
    b.idea_id = "another-row"
    b.contract = {**b.contract, "tradingsymbol": "SIM126NOV110PE"}
    _save(store, a)
    _save(store, b, when="10:12")
    with store.connect() as conn:
        alerted = {r[0] for r in conn.execute("SELECT idea_id FROM alerts WHERE entry=1")}
    assert a.idea_id in alerted and "another-row" not in alerted
    assert log(store, "another-row")[0][2] == "alert_filter:side_held"


def test_off_every_idea_sounds_as_before(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_filter": None, "alert_confidence": False})
    a, b = _option(1), _option(1, when="10:10")
    b.idea_id = "second"
    _save(store, a)
    _save(store, b, when="10:12")
    assert {a.idea_id, b.idea_id} <= inbox_ids(store)


def test_a_second_idea_on_the_same_contract_stays_quiet_and_stays_in_the_record(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    a = _option(1)
    _save(store, a)
    a.status = "CLOSED"     # the first has ended: only the contract's once-a-session rule can stop the second
    with store.connect() as conn:
        conn.execute("UPDATE ideas SET status='CLOSED' WHERE idea_id=?", (a.idea_id,))
    b = _option(1, when="10:20")
    b.idea_id = "same-contract"
    _save(store, b, when="10:22")
    assert a.idea_id in inbox_ids(store) and b.idea_id not in inbox_ids(store)
    assert stored(store, b.idea_id)                                                # the record and forward results keep it
    assert log(store, b.idea_id)[0][1:] == (0, "alert_filter:duplicate_contract")   # the Desk's Why no alert list
    assert why_quiet.reason_text("alert_filter:duplicate_contract").startswith("the alert filter")


def test_a_side_already_open_stops_the_next_contract_until_it_ends(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    a = _option(1)
    other = _option(1, when="10:10")
    other.idea_id = "other-strike"
    other.contract = {**other.contract, "tradingsymbol": "SIM126NOV110PE"}
    _save(store, a)
    _save(store, other, when="10:12")
    assert other.idea_id not in inbox_ids(store) and log(store, other.idea_id)[0][2] == "alert_filter:side_held"
    with store.connect() as conn:
        conn.execute("UPDATE ideas SET status='CLOSED' WHERE idea_id=?", (a.idea_id,))
    later = _option(1, when="11:00")
    later.idea_id = "after-it-ended"
    later.contract = {**later.contract, "tradingsymbol": "SIM126NOV120PE"}
    store.alert_filter_quote = lambda ts: quote(when="11:01")
    _save(store, later, when="11:02")
    assert later.idea_id in inbox_ids(store)


def test_a_call_and_a_put_on_one_stock_are_two_sides(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    p, c = _option(1, side="PE"), _option(1, side="CE")
    _save(store, p, c)
    assert {p.idea_id, c.idea_id} <= inbox_ids(store)


@pytest.mark.parametrize("held,reason", [(None, "alert_filter:liquidity_unknown"), (quote(90, 110), "alert_filter:liquidity"), (quote(when="09:30"), "alert_filter:liquidity_unknown"), (quote(), None)])
def test_liquidity_fails_closed_on_no_quote_wide_or_stale(store, monkeypatch, held, reason):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    store.alert_filter_quote = lambda ts: held
    a = _option(1)
    _save(store, a)
    assert (a.idea_id in inbox_ids(store)) is (reason is None)
    assert log(store, a.idea_id)[0][2] == reason


def test_a_passed_idea_is_never_judged_against_itself_and_a_filtered_one_stays_quiet(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store)
    a = _option(1)
    _save(store, a)
    assert a.idea_id in inbox_ids(store)
    assert af.apply_in(store.connect().__enter__(), a, a.events[0], af.load(ON), "LIVE", at("10:07"), lambda ts: quote(when="10:07"), None) is None
    wide = _option(2)
    store.alert_filter_quote = lambda ts: quote(90, 110)
    _save(store, wide)
    store.alert_filter_quote = lambda ts: quote()     # a tighter quote later does not turn a quiet idea loud
    again = _option(2)
    _save(store, again, when="10:30")
    assert wide.idea_id not in inbox_ids(store)


def test_a_bad_block_means_off():
    assert af.settings({"enabled": True, "switches": {"spread": "no such value"}}) is None
    assert af.settings({"enabled": True, "switches": {"who": "index only"}}) is None     # liquidity is not optional
    with pytest.raises(af.AlertFilterConfigError):
        af.load({"enabled": True, "pick": "best", "switches": ON["switches"]})


def test_an_unknown_fact_fails_every_switch():
    cfg = af.load({"enabled": True, "switches": {"spread": "half-spread <= 1.5 %", "d_ema": "day EMA 9/20 with"}})
    good = {"half_spread": 1.0, "d_ema": 1.0, "symbol": "X", "side": "CE", "tradingsymbol": "XCE"}
    assert af.judge(good, {}, cfg) is None
    assert af.judge({**good, "d_ema": math.nan}, {}, cfg)["code"] == "d_ema_unknown"
    assert af.judge({**good, "d_ema": -1.0}, {}, cfg)["code"] == "d_ema"
    assert af.judge({**good, "half_spread": None}, {}, cfg)["code"] == "liquidity_unknown"
    assert af.judge({**good, "half_spread": 2.0}, {}, cfg)["code"] == "liquidity"


# ── results and GIFT, live: a missing read is unknown and is stated ──
GIFT_OK = {"status": "OK", "read_slot": "preopen", "target_session": "2026-11-09", "gift_at": "2026-11-09T09:00:00+05:30", "implied_gap_pct": 0.6}


@pytest.fixture
def no_gift():
    ff._gift_held.clear()
    yield
    ff._gift_held.clear()


def test_gift_is_market_datas_morning_or_preopen_read_as_side_and_size(no_gift):
    when = datetime(2026, 11, 9, 10, 0, tzinfo=IST)
    assert math.isnan(ff.gift_fact(1, when))                        # none held: unknown
    ff.hold_gift({**GIFT_OK, "read_slot": "night"})                 # the night read is not used
    ff.hold_gift({**GIFT_OK, "gift_at": "2026-11-09T09:20:00+05:30"})    # after the open: history
    ff.hold_gift({**GIFT_OK, "status": "STALE"})
    assert math.isnan(ff.gift_fact(1, when))
    ff.hold_gift(GIFT_OK)
    assert ff.gift_fact(1, when) == 0.6 and ff.gift_fact(-1, when) == -0.6          # with a call, against a put, and its size
    assert math.isnan(ff.gift_fact(1, datetime(2026, 11, 10, 10, 0, tzinfo=IST)))   # another session's read is no read


def test_results_read_the_event_calendar_and_say_when_they_cannot(monkeypatch):
    from ideas.ideas import event_check
    when = datetime(2026, 11, 9, 10, 0, tzinfo=IST)
    ff._events_read.clear()
    inputs = {"sources": {}, "calendar": ([], None), "universe": set(), "holidays": set(), "schedule": None}
    monkeypatch.setattr(event_check, "shared_inputs", lambda: inputs)
    answers = iter([{"events": [{"kind": "RESULTS"}], "coverage": []}, {"events": [], "coverage": [{"kind": "RESULTS", "state": "OK"}]}, {"events": [], "coverage": [{"kind": "RESULTS", "state": "UNAVAILABLE"}]}])
    monkeypatch.setattr(event_check, "evaluate", lambda *a, **k: next(answers))
    assert ff.results_fact("RELIANCE", when) == 1.0
    assert ff.results_fact("RELIANCE", when) == 0.0
    assert math.isnan(ff.results_fact("RELIANCE", when))           # stale or missing: unknown, never "no results"
    assert ff.results_fact("NIFTY", when) == 0.0                   # an index has none
    ff._events_read.clear()
    monkeypatch.setattr(event_check, "shared_inputs", lambda: (_ for _ in ()).throw(OSError("no store")))
    assert math.isnan(ff.results_fact("RELIANCE", when))
    ff._events_read.clear()


def test_a_missing_read_keeps_the_idea_quiet_and_says_it_was_not_known(store, monkeypatch, no_gift):  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store, {"enabled": True, "switches": {"spread": "half-spread <= 1.5 %", "gift": "GIFT read with"}})
    a = _option(1)
    _save(store, a)
    assert log(store, a.idea_id)[0][2] == "alert_filter:gift_unknown"


def test_the_market_read_leaves_the_ideas_own_minutes_alone(monkeypatch):
    """Old code: the bar read returned minutes 0, over the idea's own, so a time switch read every idea as 09:15."""
    when = datetime(2026, 11, 3, 11, 0, tzinfo=IST)
    got = ff.market_facts("RELIANCE", "RELIANCE", 1, when, lambda name: [], lambda name: [])
    assert "minutes" not in got and math.isnan(got["results"]) and math.isnan(got["gift"])   # old code: results 0, "no results"


def test_the_market_wide_side_cap():
    cfg = af.load({**ON, "max_open_per_side": 2})
    facts = {"half_spread": 1.0, "symbol": "X", "side": "CE", "tradingsymbol": "XCE"}
    assert af.judge(facts, {"open_sides": {"CE": 2}}, cfg)["code"] == "side_full"
    assert af.judge(facts, {"open_sides": {"PE": 5, "CE": 1}}, cfg) is None


def test_quote_facts_read_spread_depth_and_lots():
    got = ff.quote_facts(quote(99, 101), 100, at("10:05"), 120)
    assert got["half_spread"] == pytest.approx(1.0) and got["depth_lots"] == 4.0 and got["volume_lots"] == 500.0 and got["oi_lots"] == 1000.0
    assert math.isnan(ff.quote_facts(quote(depth=False), 100, at("10:05"), 120)["depth_lots"])


# ── the market regime ──
def _days(start: date, n: int, step: float) -> list[tuple[date, float]]:
    out, value, day = [], 1000.0, start
    while len(out) < n:
        if day.weekday() < 5:
            out.append((day, value))
            value += step
        day += timedelta(days=1)
    return out


def test_the_regime_reads_days_before_the_session_only():
    up = _days(date(2025, 1, 1), 300, 1.0)
    day = up[-1][0] + timedelta(days=7)
    assert ff.market_regime(up, day) == 1.0
    assert ff.market_regime(_days(date(2025, 1, 1), 300, -1.0), day) == -1.0
    assert math.isnan(ff.market_regime(up[:5], day))
    poisoned = up + [(day, 1.0), (day + timedelta(days=1), 1.0)]   # the session itself and later prove nothing
    assert ff.market_regime(poisoned, day) == 1.0


def test_day_and_week_disagreeing_is_sideways():
    fall = _days(date(2025, 1, 1), 300, 1.0)
    turned = fall + [(fall[-1][0] + timedelta(days=k + 1), fall[-1][1] - 12 * (k + 1)) for k in range(7)]
    assert ff.market_regime(turned, turned[-1][0] + timedelta(days=1)) == 0.0


# ── the confidence label ──
def _cells(wins_per_day=4, n_per_day=10, days=8, net=100.0, key="my stock cross|all|stock|CE") -> dict:
    return {key: {f"2026-10-{10 + d:02d}": [n_per_day, wins_per_day + (d % 2), net * n_per_day] for d in range(days)}}


def test_the_label_says_a_range_a_sample_and_sessions_never_a_promise():
    table = ac.build(_cells(), "2026-11-06")
    said = ac.label(table, "MY_EMA_9_20_45_BREAKOUT", ac.ALL_TIERS, False, "CE")
    low, high = said["band"]
    assert low % 5 == 0 and high % 5 == 0 and low <= 45 <= high and said["alerts"] == 80
    assert f"Right about {low}-{high} % on 80 like this" in said["line"] and "8 sessions" in said["line"] and "A label, not a promise" in said["line"] and "net +₹100 a lot" in said["line"]


def test_under_the_minimum_it_says_too_few_to_say():
    table = ac.build(_cells(n_per_day=2), "2026-11-06")
    said = ac.label(table, "MY_EMA_9_20_45_BREAKOUT", ac.ALL_TIERS, False, "CE")
    assert said["band"] is None and said["line"] == f"{ac.TOO_FEW}."
    assert ac.label(None, "X", ac.ALL_TIERS, True, "PE")["line"] == f"{ac.TOO_FEW}."


def test_a_thin_row_falls_to_its_own_stream_never_the_other():
    rows = [{"session": f"2026-10-{10 + d}", "group": "my index", "tier": "all", "is_index": False, "side": "CE", "t1": d % 2, "net_rs": 10.0} for d in range(6) for _ in range(10)]
    table = ac.build(ac.accumulate(rows), "x")
    assert ac.find(table, "my stock cross", "all", False, "CE")["bucket"] == "my *|all|stock|CE"
    assert ac.find(table, "staged", "all", False, "CE") is None


def test_the_label_has_a_regime_line_where_the_sample_allows():
    rows = [{"session": f"2026-10-{10 + d}", "group": "staged", "tier": "all", "is_index": False, "side": "CE", "t1": k < 4, "net_rs": 10.0, "regime": "up"} for d in range(6) for k in range(10)]
    table = ac.build(ac.accumulate(rows), "x")
    said = ac.label(table, "STAGED_BREAKOUT", ac.ALL_TIERS, False, "CE")["line"]
    assert "in up markets" in said and "sideways and down: too few to say" in said


def test_widening_widens():
    narrow = ac.summarise(next(iter(_cells().values())))
    wide = ac.summarise(next(iter(_cells().values())), widen=3.0)
    assert wide["band"][1] - wide["band"][0] > narrow["band"][1] - narrow["band"][0]


def test_the_forward_record_replaces_a_session_and_adds_new_ones():
    seed = {"s|t|stock|CE": {"2026-10-10": [10, 5, 0.0]}}
    merged = ac.merge(seed, {"s|t|stock|CE": {"2026-10-10": [12, 6, 0.0], "2026-11-09": [3, 1, 0.0]}})
    assert merged["s|t|stock|CE"] == {"2026-10-10": [12, 6, 0.0], "2026-11-09": [3, 1, 0.0]}
    assert ac.build(merged, "x")["sessions"] == 2


def test_the_nightly_job_counts_only_priced_live_rows(monkeypatch):
    from ideas import alert_confidence_job as job
    from ideas import paper_scores
    monkeypatch.setattr(paper_scores, "proof_provenance", lambda row: row["provenance"])
    monkeypatch.setattr("shared.contracts.provenance.counts_as_paper_proof", lambda p: True)
    rows = [{"idea_id": "a", "kind": "OPTION", "provenance": paper_scores.LIVE, "net_rupees_1_lot": 100.0, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"},
            {"idea_id": "b", "kind": "OPTION", "provenance": "REPLAY", "net_rupees_1_lot": 100.0, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"},
            {"idea_id": "c", "kind": "OPTION", "provenance": paper_scores.LIVE, "net_rupees_1_lot": None, "tradingsymbol": "XCE", "session": "2026-11-09", "family": "STAGED_BREAKOUT", "symbol": "X"}]
    got = job.forward_rows(rows, {"a"}, {"a": "C tight"}, {"2026-11-09": "up"})
    assert [(r["tier"], r["t1"], r["regime"]) for r in got] == [("all", True, "up"), ("C tight", True, "up")]


def test_the_nightly_job_writes_the_table_beside_the_ledger(store, tmp_path):  # noqa: F811
    from ideas import alert_confidence_job as job
    from ideas.paper_ledger import PaperLedger
    ledger = tmp_path / "o-paper-ledger.sqlite3"
    with PaperLedger(ledger).connect():
        pass
    assert job.main(["--session", "2026-11-09", "--db", str(store.database_path), "--ledger", str(ledger)]) == 0
    table = ac.read_table(ledger)
    assert table["as_of"] == "2026-11-09" and table["sessions"] >= 16     # no forward row yet: the seed alone
    assert job.main(["--session", "2026-11-09", "--db", str(tmp_path / "missing"), "--ledger", str(ledger)]) == job.EXIT_CONFIG_ERROR


def test_the_shipped_seed_gives_a_table():
    assert ac.SEED.exists()
    table = ac.read_table(None)
    assert table and table["sessions"] >= 16 and any(b.get("enough") for b in table["buckets"].values())


def test_the_label_reaches_the_alert_line_when_on(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_filter": None, "alert_confidence": True})
    a = _option(1)
    _save(store, a)
    rows = [r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50) if r["payload"].get("idea_id") == a.idea_id]
    assert any("Right" in line for line in rows[0]["payload"]["idea_lines"]) and rows[0]["payload"]["detail"][ac.DETAIL_KEY]["tier"] == ac.ALL_TIERS


def test_the_label_leaves_the_status_last_and_never_reads_ready(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    monkeypatch.setattr(alert_service, "inbox_tiers", lambda: {**REAL, "alert_filter": None, "alert_confidence": True})
    a = _option(1)
    _save(store, a)
    rows = [r for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50) if r["payload"].get("idea_id") == a.idea_id]
    said = desk_action.intake_verification(rows[0])
    assert said["ready"] is False and said["text"].index("A label, not a promise") < said["text"].index("Not verified: ")


def test_a_clock_is_never_read_for_the_facts():
    idea = _option(1)
    facts = ff.contract_facts(idea, datetime(2026, 11, 5, 10, 5, tzinfo=IST))
    assert facts["minutes"] == 50 and facts["side"] == "PE" and facts["is_long"] == 0.0


# ── The rising bar (owner, 7 Nov 2026: "Yes, add it") ───────────────────────────────────────
BAR = {**ON, "rung": "E very strict", "rising_bar": [{"after": 2, "low_pct": 20}, {"after": 3, "low_pct": 25}]}
STRONG, MIDDLE, WEAK = (30, 40), (20, 25), (15, 20)


def sim(n: int):
    """One idea on its own stock: the bar is what these tests read, not the one open alert per stock and side."""
    idea = _option(n)
    idea.symbol = f"SIM{n}"
    return idea


def bar_table(band) -> dict:
    """Every STAGED_BREAKDOWN (PE) stock idea reads ``band``; ``None``: the label says too few."""
    cell = {"alerts": 80, "sessions": 8, "enough": True, "band": list(band), "win_pct": 40.0} if band else {"alerts": 3, "sessions": 1, "enough": False}
    return {"buckets": {ac.bucket("staged", "E very strict", False, "PE"): cell}}


def barred(monkeypatch, store, band) -> None:  # noqa: F811
    _config(monkeypatch)
    switched(monkeypatch, store, BAR)
    monkeypatch.setattr(ac, "read_table", lambda _ledger: bar_table(band))


def three_passed(store) -> None:  # noqa: F811
    for n in (1, 2, 3):
        _save(store, sim(n))


def test_the_bar_is_the_steps_read_from_the_count():
    steps = af.load(BAR)["rising_bar"]
    assert steps == ((2, 20.0), (3, 25.0))
    assert [af.bar_now(steps, n) for n in (0, 1, 2, 3, 9)] == [None, None, 20.0, 25.0, 25.0]


def test_the_shipped_bar_is_the_owners():
    assert REAL["alert_filter"]["rising_bar"] == ((5, 20.0), (8, 25.0))


@pytest.mark.parametrize("steps", ["no", [{"after": 0, "low_pct": 20}], [{"after": 2, "low_pct": 0}], [{"after": 2.5, "low_pct": 20}], [{"after": 2, "low_pct": 101}], [{"after": 5, "low_pct": 20}, {"after": 3, "low_pct": 25}], [{"after": 3, "low_pct": 25}, {"after": 5, "low_pct": 20}], ["x"]])
def test_a_bad_bar_means_off(steps):
    assert af.settings({**BAR, "rising_bar": steps}) is None


def test_below_the_bar_stays_recorded_and_on_the_quiet_list_in_plain_words(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, WEAK)
    three_passed(store)     # the first two pass (no bar yet); the third meets the 20 % bar with 15-20
    assert {sim(1).idea_id, sim(2).idea_id} <= inbox_ids(store) and sim(3).idea_id not in inbox_ids(store)
    assert stored(store, sim(3).idea_id)
    assert log(store, sim(3).idea_id)[0][1:] == (0, "alert_filter:rising_bar:20:15-20")
    assert why_quiet.reason_text("alert_filter:rising_bar:25:15-20") == "the alert filter: today's bar is 25 %, this one reads 15-20 %"
    assert store.notify_summary(at("10:05").date())["reason_words"]["alert_filter:rising_bar:20:15-20"].endswith("today's bar is 20 %, this one reads 15-20 %")


def test_a_strong_label_still_passes_late_and_the_bar_is_never_a_first_come_cap(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, STRONG)
    for n in range(1, 7):
        _save(store, sim(n))
    assert {sim(n).idea_id for n in range(1, 7)} <= inbox_ids(store)


def test_the_low_end_meeting_the_bar_passes_and_the_next_step_stops_it(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, MIDDLE)     # low 20: reaches the 20 % step, not the 25 % step
    for n in (1, 2, 3, 4):
        _save(store, sim(n))
    assert {sim(n).idea_id for n in (1, 2, 3)} <= inbox_ids(store)
    assert log(store, sim(4).idea_id)[0][1:] == (0, "alert_filter:rising_bar:25:20-25")


def test_too_few_to_say_does_not_pass_a_raised_bar_and_says_so(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, None)
    three_passed(store)
    assert sim(2).idea_id in inbox_ids(store)      # before the bar rises, too few is only a label
    assert log(store, sim(3).idea_id)[0][1:] == (0, "alert_filter:rising_bar:20:too_few")
    assert why_quiet.reason_text("alert_filter:rising_bar:20:too_few") == "the alert filter: today's bar is 20 %, and too few alerts like this one to say, so it does not pass"


def test_no_table_at_all_fails_a_raised_bar(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, None)
    monkeypatch.setattr(ac, "read_table", lambda _ledger: None)
    three_passed(store)
    assert log(store, sim(3).idea_id)[0][1:] == (0, "alert_filter:rising_bar:20:too_few")


def test_ideas_of_one_save_count_each_other(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, WEAK)
    _save(store, sim(1), sim(2), sim(3))
    quiet = [n for n in (1, 2, 3) if log(store, sim(n).idea_id)[0][1] == 0]
    assert len(quiet) == 1     # only two pass, in whichever order the save takes them


def test_only_passed_alerts_count(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, WEAK)
    three_passed(store)
    _save(store, sim(4))     # the third stayed quiet: the count stays 2, so the bar reads the 20 % step, not the 25 %
    assert log(store, sim(4).idea_id)[0][1:] == (0, "alert_filter:rising_bar:20:15-20")


def test_a_restart_recounts_from_the_store(store, monkeypatch, tmp_path):  # noqa: F811
    from ideas.ideas.store import IdeaStore
    barred(monkeypatch, store, WEAK)
    for n in (1, 2):
        _save(store, sim(n))
    again = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    again.initialize()
    again.alert_filter_quote = store.alert_filter_quote
    _save(again, sim(3))
    assert log(again, sim(3).idea_id)[0][1:] == (0, "alert_filter:rising_bar:20:15-20")


def test_each_session_starts_again_by_the_session_owners_day(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, WEAK)
    with store.connect() as conn:
        for n in (1, 2, 3):
            af_day_passed(conn, f"earlier-{n}")
        assert af.passed_today(conn, "LIVE", at("10:05"), "x") == 0     # the session before does not count
        assert af.passed_today(conn, "LIVE", datetime(2026, 11, 2, 10, 5, tzinfo=IST), "x") == 3
        # 06:30 on the next calendar day is still that earlier session's by the session owner, never a clock rule of its own
        assert af.passed_today(conn, "LIVE", datetime(2026, 11, 3, 6, 30, tzinfo=IST), "x") == 3


def af_day_passed(conn, idea_id: str) -> None:
    conn.execute("INSERT INTO ideas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (idea_id, "LIVE", "OPTION", "SIM", "BUY", "STAGED_BREAKOUT", "OPTION", "OPEN", "2026-11-02", "2026-11-02T10:05:00+05:30", "2026-11-02T10:05:00+05:30", "{}"))
    conn.execute("INSERT INTO idea_notify_log (event_id, idea_id, mode, session, type, segment, family, at, shown) VALUES (?,?,?,?,?,?,?,?,1)", (f"{idea_id}:NEW", idea_id, "LIVE", "2026-11-02", "IDEA", "FNO", "STAGED_BREAKOUT", "2026-11-02T10:05:00+05:30"))


def test_an_unverified_day_fails_closed_and_says_so(store, monkeypatch):  # noqa: F811
    import shared.session
    barred(monkeypatch, store, STRONG)
    monkeypatch.setattr(shared.session, "session_of", lambda _at, schedule=None: None)
    _save(store, sim(1))
    assert log(store, sim(1).idea_id)[0][1:] == (0, "alert_filter:rising_bar_unknown")
    assert "not known" in why_quiet.reason_text("alert_filter:rising_bar_unknown")


def test_a_decision_below_the_bar_sticks_with_its_first_words(store, monkeypatch):  # noqa: F811
    barred(monkeypatch, store, WEAK)
    three_passed(store)
    third = sim(3)
    _save(store, third, when="10:30")
    assert third.notify is False and third.silent_reasons["*"]["words"].endswith("today's bar is 20 %, this one reads 15-20 %")
