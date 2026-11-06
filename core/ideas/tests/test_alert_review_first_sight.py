"""Alert review 6 Nov 2026, findings 9, 1, 2 and 3 (ideas/ideas/first_sight.py). Fixed clock, fixture bars, SIMULATED quotes and
contracts; no Kite, no network, no orders. Each test fails on the old code:

* status said staged entry 92.9 % within target while event data gives 77.8 %: an entry too late to offer left the group;
* a formed setup was not saved until a strike passed a live quote check inside a 10 s window (RVNL's 10:02 bar saved 14:53),
  and only a stored idea is armed;
* the loss filters answered only at activation: ideas raised and cancelled in the same minute, DIVISLAB pending 4 h 24 min
  on a cost share that cannot change;
* the owner heard nothing at the first close beyond the level (NIFTY 09:45 close, WATCHLIST at 10:00 by rule).
"""
from __future__ import annotations

import ast
import asyncio
import copy
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ideas.alerts import facts
from ideas.ideas import first_sight, liquidity, loss_filters
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.options import Contract
from ideas.ideas.pacing import PassTuning
from ideas.ideas.series import IST, Bar
from ideas.ideas.service import IdeasService, ended_untracked_ideas
from ideas.ideas.staged import (NO_LIQUID_STRIKE, QUOTE_PENDING, StrikeLiquidity, simulate_staged, staged_defaults)
from ideas.ideas.store import IdeaStore
from ideas.inbox import latency_summary
from ideas.tests.fake_kite import SESSION, at_ist, build_service
from ideas.tests.test_ideas_engine import ctx
from ideas.tests.test_staged_alerts import CONTRACTS, DAY, PREV, at, minute_bars
from ideas.tests.test_t2013_strike_liquidity import LIMITS, NOW, chain, quote
from ideas.tests.test_monitor_links import at as desk_at
from ideas.tests.test_t2402_alert_latency import REAL_REASON
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401  (pytest fixture)
from option_charges import load_costs

UTC = timezone.utc
STAGED = staged_defaults()
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
SPOT = minute_bars({"09:15": 99.0, "09:41": 100.6})   # closes above the 100.0 previous-day high from 09:41
# the premium path of test_staged_alerts: posted at 10:06 (entry 5.10), trades at 10:21
PREMIUM = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.6, "11:00": 7.5})
PENDING_PREMIUM = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62})   # never reaches the entry


def market(*legs: tuple) -> list[Bar]:
    """NIFTY 50 minute bars opening at 25,000: (until HH:MM, points per minute), in order."""
    out, price, clock, legs = [], 25000.0, at("09:15"), list(legs)
    while clock <= at("15:29"):
        while len(legs) > 1 and clock >= at(legs[0][0]):
            legs.pop(0)
        price += legs[0][1]
        out.append(Bar(clock, 25000.0 if clock == at("09:15") else price, price + 1, price - 1, price, 0))
        clock += timedelta(minutes=1)
    return out


DOWN, UP = market(("15:30", -1.0)), market(("15:30", 1.0))
DOWN_THEN_UP = market(("10:10", -1.0), ("15:30", 8.0))


def store_at(tmp_path) -> IdeaStore:
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    return store


def saved(store: IdeaStore, ideas, when: datetime):
    return store.save_ideas(ideas, detected_at=when, live_session=DAY)


def event_types(store: IdeaStore, idea_id: str) -> list[str]:
    with store.connect() as conn:
        return [r["type"] for r in conn.execute("SELECT type FROM idea_events WHERE idea_id=? ORDER BY rowid", (idea_id,))]


def inbox_types(store: IdeaStore) -> list[str]:
    with store.connect() as conn:
        return [r[0] for r in conn.execute("SELECT json_extract(payload_json,'$.event_type') FROM notification_inbox"
                                           " ORDER BY rowid")]


# ── finding 9: the measure ───────────────────────────────────────────────────────────────────────────────────────────
def _row(kind: str, bar: str, seconds: float, family: str = "STAGED_BREAKDOWN") -> dict:
    return {"event_type": kind, "event_at": at(bar).isoformat(), "received_at": (at(bar) + timedelta(seconds=seconds)).isoformat(),
            "symbol": "RVNL", "family": family, "category": "OPTION_IDEA", "event_id": f"{kind}{bar}"}


def test_an_entry_too_late_to_offer_still_counts_in_the_first_sight_figure():
    """6 Nov shape: the late entry reaches the Desk as ENTRY_MISSED (a notice), so the Desk figure improves by failing
    closed; the first-sight figure reads the same event from idea_events."""
    on_time = [_row("IDEA", f"10:{m:02d}", 10) for m in range(10, 19)]
    late = _row("IDEA", "10:02", 17471)
    desk = latency_summary(on_time + [{**late, "event_type": "ENTRY_MISSED"}], 90)
    assert desk["groups"]["entry"]["within_target_pct"] == 100.0                # what status said
    sight = first_sight.first_sight_latency(on_time + [late], 90)
    assert sight["groups"]["entry"]["within_target_pct"] == 90.0 and sight["groups"]["entry"]["max_seconds"] == 17471.0
    assert sight["worst"][0]["symbol"] == "RVNL"
    assert sight["entry_by_family"]["STAGED_BREAKDOWN"]["events"] == 10


def test_status_reports_first_sight_for_events_never_routed(tmp_path):
    store = store_at(tmp_path)
    idea = simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [],
                           {**STAGED, "loss_filters": {"mode": "off"}})[0]
    saved(store, [idea], at("14:53"))                                           # everything found hours late
    fake = SimpleNamespace(store=store, sessions=None, tuning=PassTuning(), clock=lambda: at("15:00"))
    view = IdeasService.alert_latency_view(fake, at("15:00"))
    assert view["first_sight"]["groups"]["notice"]["events"] == 1               # the WATCHLIST
    assert view["first_sight"]["groups"]["entry"]["within_target_pct"] == 0.0   # the IDEA


# ── finding 1 (ii): one age rule for the strike probe ────────────────────────────────────────────────────────────────
def test_a_quote_inside_the_gates_limit_is_judged_not_pending(monkeypatch):
    c = chain()[0]
    body, _ = quote(c, age_s=30)
    monkeypatch.setattr(liquidity, "strike_liquidity_reason", REAL_REASON)
    monkeypatch.setattr(liquidity.clk, "now", lambda *a: NOW)
    liquidity.CACHE[liquidity._live_key(c.tradingsymbol)] = (0.0, body)
    try:
        got = liquidity.strike_answer(c.tradingsymbol, (None, liquidity.QUOTE_COMING))     # old: pending, a 10 s window
        assert got is not None and got[0]["cache_read"]["read"] == "LAST_LIVE"
        copy_of = ({**body, "cache_read": {"read": "STALE_CACHE", "cache_age_s": 30}}, None)
        assert liquidity.strike_answer(c.tradingsymbol, copy_of)[0]["cache_read"]["read"] == "LAST_LIVE"
        assert liquidity.strike_liquidity_reason(got, {"tradingsymbol": c.tradingsymbol, "lot_size": 1000, "underlying": "SIMSTOCK",
                                                       "strike": c.strike, "option_type": c.option_type}, LIMITS,
                                                 liquidity.strike_liquidity_settings({}), NOW) is None
    finally:
        del liquidity.CACHE[liquidity._live_key(c.tradingsymbol)]


def test_a_quote_past_the_limit_stays_pending_and_a_failed_read_fails_closed(monkeypatch):
    c = chain()[0]
    body, _ = quote(c, age_s=61)
    monkeypatch.setattr(liquidity.clk, "now", lambda *a: NOW)
    liquidity.CACHE[liquidity._live_key(c.tradingsymbol)] = (0.0, body)
    try:
        assert liquidity.strike_answer(c.tradingsymbol, (None, liquidity.QUOTE_COMING)) is None
    finally:
        del liquidity.CACHE[liquidity._live_key(c.tradingsymbol)]
    failed = (None, "Kite returned no quote for this contract")
    assert liquidity.strike_answer(c.tradingsymbol, failed) == failed            # never covered by an older quote
    assert liquidity.strike_answer(c.tradingsymbol, None) == (None, "no quote read")


# ── finding 1 (i): the setup is saved at first sight and arms its symbol ─────────────────────────────────────────────
def _first_pass(tmp_path, monkeypatch, landed: dict):
    service, kite, names = build_service(tmp_path, symbols=10, watch=2, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {3}
    kite.prices = {names[2]: 101.5}
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)

    async def strike_quotes(contracts):
        return {} if landed["yes"] else {c["tradingsymbol"].upper(): (None, liquidity.QUOTE_COMING) for c in contracts}

    async def nothing_lands(symbols, timeout):
        return 0
    service._strike_quotes = strike_quotes
    monkeypatch.setattr(liquidity, "second_look_wait", nothing_lands)
    return service, kite, names


def test_a_setup_with_no_strike_yet_is_saved_at_first_sight_and_armed(tmp_path, monkeypatch):
    """Recorded-day shape: the strike's quote lands after the first visit. Old: nothing stored, symbol left in the screen
    lane. Now: stored at once, no contract, no price, saying why; the armed lane has it on the next pass; when the quote
    lands the same idea gets its contract, with no withdrawal."""
    landed = {"yes": False}
    service, kite, names = _first_pass(tmp_path, monkeypatch, landed)
    first = at_ist(SESSION, "11:00").astimezone(UTC)
    asyncio.run(service.fast_pass(first))
    stored = [i for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "full") if i["symbol"] == names[2]]
    assert stored, "the setup was not saved at first sight"
    idea = next(i for i in stored if i["family"] == "STAGED_BREAKOUT")
    assert idea["contract"] is None and idea["status"] == "WATCH_ONLY" and idea["entry"] == 0.0
    event = idea["events"][0]
    assert event["type"] in ("WATCHLIST", first_sight.SETUP_SEEN) and event["price"] is None
    pending = event["detail"][first_sight.STRIKE_PENDING_KEY]
    assert pending["reason"] == QUOTE_PENDING and "no premium is shown" in pending["text"]
    rows = [r for r in service.store.inbox.select(statuses=["PENDING_APPROVAL"], categories=["WATCHLIST"], limit=20) if r["symbol"] == names[2]]
    assert rows and "no strike yet" in rows[0]["title"] and "no premium is shown" in rows[0]["message"]
    assert rows[0]["payload"].get("contract") is None

    armed, screen = service._fast_lanes([(names[2], 1, names[2])], service.store.ideas(None, 5000, SESSION.isoformat(),
                                        False, 0, "none"), {names[2]: 5.0}, True)
    assert [t[0] for t in armed] == [names[2]] and not screen                    # no longer waits in the screen lane

    landed["yes"] = True
    asyncio.run(service.fast_pass(first + timedelta(minutes=1)))
    after = next(i for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "full")
                 if i["idea_id"] == idea["idea_id"])
    assert after["contract"] and after["contract"]["tradingsymbol"]              # judged and chosen on the landed quote
    assert after["events"][0]["event_id"] == event["event_id"]
    assert service.store.last_save.get("withdrawn") in (None, [])
    assert not [i for i in service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
                if i["status"] == "WITHDRAWN"]


def _pending_liquidity(reason: str = QUOTE_PENDING) -> StrikeLiquidity:
    liq = StrikeLiquidity(lambda c: "quote still coming")
    liq.refused["X CE"] = {"reason": reason, "session": DAY.isoformat(), "tried": [{"tradingsymbol": "X26OCT105CE"}]}
    return liq


def test_a_refused_strike_never_gives_an_entry_and_no_refusal_saves_nothing():
    now = at("10:00")
    idea = first_sight.strike_pending_idea("X", "X", PREV, SPOT, "CE", STAGED, now, None,
                                           first_sight.strike_refusal(_pending_liquidity(NO_LIQUID_STRIKE), "X", "CE"))
    assert [e.type for e in idea.events] == ["WATCHLIST"] and idea.contract is None and not idea.targets
    assert "liquidity check" in idea.events[0].detail[first_sight.STRIKE_PENDING_KEY]["text"]
    assert idea.idea_id == stable_id("STAGED", "X", "CE", DAY, 1)                # cycle 1: the real idea grows this one
    assert first_sight.strike_refusal(StrikeLiquidity(lambda c: None), "X", "CE") is None   # no chain: not a refusal
    assert first_sight.strike_pending_idea("X", "X", PREV, SPOT, "CE", STAGED, at("09:45"), None, {"reason": QUOTE_PENDING}) is None


def test_the_contract_arrives_later_and_grows_the_same_idea(tmp_path):
    store = store_at(tmp_path)
    seen = first_sight.strike_pending_idea("X", "X", PREV, SPOT, "CE", STAGED, at("09:57"), None,
                                           {"reason": QUOTE_PENDING, "tried": []})
    saved(store, [seen], at("09:57"))
    with store.connect() as conn:
        assert first_sight.stored_without_contract(store._stored_state(conn, [seen.idea_id])[seen.idea_id])
    real = simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [],
                           {**STAGED, "loss_filters": {"mode": "off"}}, now=at("10:30"))[0]
    assert real.idea_id == seen.idea_id
    saved(store, [real], at("10:30"))
    assert not store.last_save["conflicts"]                                      # one lifecycle, not a withdrawal
    assert event_types(store, seen.idea_id)[:3] == ["WATCHLIST", "IDEA", "ACTIVATED"]
    assert store.idea(seen.idea_id)["contract"]["strike"] == 105.0


def test_an_immediate_setups_first_sight_is_a_notice_so_its_entry_is_the_same_lifecycle(tmp_path):
    store = store_at(tmp_path)
    seen = first_sight.strike_pending_idea("X", "X", PREV, SPOT, "CE", STAGED, at("09:57"), None,
                                           {"reason": QUOTE_PENDING, "tried": []})
    seen.events[0] = replace(seen.events[0], type=first_sight.SETUP_SEEN, event_id="seen-at-first-sight")
    saved(store, [seen], at("09:57"))
    real = simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [],
                           {**STAGED, "loss_filters": {"mode": "off"}}, now=at("10:30"))[0]
    real.events = [e for e in real.events if e.type != "WATCHLIST"]              # the "at" path has no watch stage
    saved(store, [real], at("10:30"))
    assert not store.last_save["conflicts"]
    assert event_types(store, seen.idea_id)[:2] == [first_sight.SETUP_SEEN, "IDEA"]


def test_a_setup_that_never_gets_a_strike_ends_at_the_close_in_plain_words(tmp_path):
    store = store_at(tmp_path)
    seen = first_sight.strike_pending_idea("X", "X", PREV, SPOT, "CE", STAGED, at("09:57"), None,
                                           {"reason": NO_LIQUID_STRIKE, "tried": []})
    saved(store, [seen], at("09:57"))
    ended = ended_untracked_ideas(store, at("15:45"))
    assert [i.status for i in ended] == ["EXPIRED"]
    saved(store, ended, at("15:45"))                                             # old render: KeyError on a contract
    assert event_types(store, seen.idea_id) == ["WATCHLIST", "IDEA_EXPIRED"]


# ── finding 2: the loss filters' answer at posting ───────────────────────────────────────────────────────────────────
# large lot + a cost table without the fallback slippage (as test_t1006): the cost share passes, the market decides
LARGE = [replace(c, lot_size=50000, tick_size=0.01) for c in CONTRACTS]
CHEAP = copy.deepcopy(COSTS)
CHEAP["slippage"]["fallback_pct_of_premium_per_side"] = 0.0


def derive(premium: list[Bar], market_bars: list[Bar], now: datetime, costs=CHEAP, contracts=LARGE):
    idea = simulate_staged("X", PREV, SPOT, contracts, lambda c: premium if c.strike == 105 else [], STAGED, now=now,
                           market_bars=market_bars, costs=costs)[0]
    first_sight.stamp_posting_verdict(idea, loss_filters.settings(STAGED), market_bars, costs)
    return idea


def test_an_idea_failing_at_posting_is_evidence_not_a_card(tmp_path):
    """market_agrees: NIFTY is against the trade at 10:06. Old: an IDEA card, then IDEA_CANCELLED in the history."""
    store = store_at(tmp_path)
    idea = derive(PREMIUM, DOWN, at("10:07"))
    verdict = next(e for e in idea.events if e.type == "IDEA").detail[first_sight.POSTING_KEY]
    assert verdict["failed"] == ["market_agrees"] and "is against" in verdict["why"]
    saved(store, [idea], at("10:07"))
    assert "IDEA" not in inbox_types(store) and "IDEA" in event_types(store, idea.idea_id)
    stored = store.idea(idea.idea_id)
    assert any(r.startswith("Not taken: ") for r in stored["reasons"])
    assert stored["silent_reasons"][first_sight.NOT_TAKEN]["why"] == verdict["why"]

    later = derive(PREMIUM, DOWN, at("10:30"))                                   # the entry trades, the filter cancels
    assert later.status == "CANCELLED"
    saved(store, [later], at("10:30"))
    assert "IDEA_CANCELLED" in event_types(store, idea.idea_id)
    assert "IDEA_CANCELLED" not in inbox_types(store)                            # old: a cancellation of an unseen card


def test_a_doomed_cost_share_leaves_no_pending_card_all_day(tmp_path):
    """DIVISLAB 10:01 to 14:25: the cost share is entry, T1, lot and costs, so it cannot change after posting."""
    store = store_at(tmp_path)
    tiny = [Contract(c.tradingsymbol, c.instrument_token, c.underlying, c.expiry, c.strike, c.option_type, 1)
            for c in CONTRACTS]                                                  # a lot of 1: costs dwarf the reward
    idea = derive(PENDING_PREMIUM, UP, at("10:07"), COSTS, tiny)
    assert idea.status == "PENDING"                                              # the rule itself is untouched
    verdict = next(e for e in idea.events if e.type == "IDEA").detail[first_sight.POSTING_KEY]
    assert verdict["failed"] == ["cost_share"]
    saved(store, [idea], at("10:07"))
    assert "IDEA" not in inbox_types(store)


def test_the_market_turning_before_activation_still_brings_the_idea(tmp_path):
    store = store_at(tmp_path)
    saved(store, [derive(PREMIUM, DOWN_THEN_UP, at("10:07"))], at("10:07"))
    assert "IDEA" not in inbox_types(store)
    idea = derive(PREMIUM, DOWN_THEN_UP, at("10:22"))
    assert "ACTIVATED" in [e.type for e in idea.events]                          # activation decided as ever
    assert not any(str(r).startswith("Not taken") for r in idea.reasons)
    saved(store, [idea], at("10:22"))
    assert "ACTIVATED" in inbox_types(store)


def test_an_idea_passing_at_posting_still_routes(tmp_path):
    store = store_at(tmp_path)
    saved(store, [derive(PENDING_PREMIUM, UP, at("10:07"))], at("10:07"))
    assert "IDEA" in inbox_types(store)


def test_shadow_mode_stamps_and_hides_nothing(tmp_path):
    store = store_at(tmp_path)
    idea = simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [], STAGED, now=at("10:07"),
                           market_bars=DOWN, costs=COSTS)[0]
    guard = {**loss_filters.settings(STAGED), "mode": "shadow"}
    first_sight.stamp_posting_verdict(idea, guard, DOWN, COSTS)
    assert next(e for e in idea.events if e.type == "IDEA").detail[first_sight.POSTING_KEY]["failed"]
    saved(store, [idea], at("10:07"))
    assert "IDEA" in inbox_types(store)


def test_stamping_changes_no_trading_field_and_the_backtest_never_runs_it():
    """Replay parity by construction: same status, entry, levels and event ids; simulate_staged and the backtest engine do
    not import this module, so the backtest's code fingerprint (gate_store.IMPLEMENTATION_FILES) does not change."""
    def plain():
        return simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [], STAGED,
                               market_bars=DOWN, costs=COSTS)[0]
    before, after = plain(), plain()
    first_sight.stamp_posting_verdict(after, loss_filters.settings(STAGED), DOWN, COSTS)
    shape = lambda i: (i.status, i.entry, i.stop, i.targets, [(e.event_id, e.type, e.at, e.price) for e in i.events])   # noqa: E731
    assert shape(before) == shape(after)
    from backtest.core import gate_store
    assert "ideas/ideas/first_sight.py" not in gate_store.IMPLEMENTATION_FILES
    root = Path(__file__).resolve().parents[2]
    for name in ("backtest/core/engine.py", "ideas/ideas/staged.py", "ideas/ideas/loss_filters.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        assert "first_sight" not in imported, name


def test_old_ideas_without_a_stamp_behave_as_before():
    idea = simulate_staged("X", PREV, SPOT, CONTRACTS, lambda c: PREMIUM if c.strike == 105 else [],
                           {**STAGED, "loss_filters": {"mode": "off"}}, now=at("10:07"))[0]
    first_sight.silence_not_taken(idea)
    assert not idea.silent_events and first_sight.NOT_TAKEN not in idea.silent_reasons


# ── finding 3: the first close beyond the level ──────────────────────────────────────────────────────────────────────
NIFTY_PREV = ctx(session=date(2026, 9, 29), high=24579.90, low=24400.0, close=24500.0, atr=150.0)
NIFTY = minute_bars({"09:15": 24500.0, "09:36": 24570.0, "09:45": 24593.70})   # closes beyond it first in the 09:45 bar


def test_the_first_close_beyond_the_level_is_told_on_its_minute_and_changes_no_rule():
    assert first_sight.level_broken("NIFTY 50", "NIFTY", NIFTY_PREV, NIFTY, "CE", STAGED, at("09:45"), 300) is None
    row = first_sight.level_broken("NIFTY 50", "NIFTY", NIFTY_PREV, NIFTY, "CE", STAGED, at("09:46"), 300)
    assert row["event_at"] == at("09:46").isoformat() and row["payload"]["event_type"] == first_sight.LEVEL_BROKEN
    assert "24,579.90" in row["title"] and "previous-day high" in row["message"] and "no entry yet" in row["message"]
    assert row["payload"]["contract"] is None and row["payload"]["detail"]["spot"] == 24593.70
    assert first_sight.level_broken("NIFTY 50", "NIFTY", NIFTY_PREV, NIFTY, "PE", STAGED, at("09:46"), 300) is None
    # the rule still needs its hold: no setup at the notice
    from ideas.ideas.staged import find_watch
    closed = [b for b in NIFTY if b.ts + timedelta(minutes=1) <= at("09:46")]
    assert find_watch("NIFTY 50", NIFTY_PREV, closed, "CE", STAGED) is None


def test_a_break_first_seen_too_late_is_not_news():
    assert first_sight.level_broken("NIFTY 50", "NIFTY", NIFTY_PREV, NIFTY, "CE", STAGED, at("09:52"), 300) is None


def test_who_gets_the_notice():
    assert first_sight.level_notice_due("NIFTY 50", {"NIFTY 50"}, None)            # an index, no idea stored yet
    assert first_sight.level_notice_due("NIFTY 50", {"NIFTY 50"}, "APPROACHING")
    assert first_sight.level_notice_due("RVNL", {"NIFTY 50"}, "APPROACHING")       # a stock the owner was told to watch
    assert not first_sight.level_notice_due("RVNL", {"NIFTY 50"}, None)
    assert not first_sight.level_notice_due("NIFTY 50", {"NIFTY 50"}, "WATCH")     # already past it


def test_it_is_one_quiet_alert_row_once_a_session_and_never_an_entry(tmp_path):
    store = store_at(tmp_path)
    row = first_sight.level_broken("NIFTY 50", "NIFTY", NIFTY_PREV, NIFTY, "CE", STAGED, at("09:46"), 300)
    service = SimpleNamespace(store=store)
    IdeasService._record_level_notices(service, [row])
    IdeasService._record_level_notices(service, [copy.deepcopy(row)])              # a restart: the same id, nothing new
    IdeasService._record_level_notices(service, [{**row, "payload": {**row["payload"], "price": 1.0}}])   # revised: stays
    assert inbox_types(store) == [first_sight.LEVEL_BROKEN]
    from ideas import alert_budget
    item = store.inbox.get(row["event_id"])
    fact = facts.from_inbox(item, alert_budget.load_config(), at("09:46"))
    assert fact is not None and fact.kind == first_sight.LEVEL_BROKEN and fact.severity == "info" and not fact.entry
    assert fact.title.startswith("LEVEL BROKEN")


def test_the_live_pass_raises_it_once_for_an_index_side(monkeypatch):
    bars = NIFTY
    service = SimpleNamespace(_level_told=set())
    params = {"staged": STAGED, "monitoring": {"max_entry_age_minutes": 5}}
    syms = frozenset({"NIFTY 50"})
    first = IdeasService._level_notices(service, "NIFTY 50", "NIFTY", NIFTY_PREV, bars, at("09:46"), params, syms, {})
    assert [r["payload"]["detail"]["option_type"] for r in first] == ["CE"]
    assert IdeasService._level_notices(service, "NIFTY 50", "NIFTY", NIFTY_PREV, bars, at("09:47"), params, syms, {}) == []
    # a stock with no stored notice is not told; one with a stored APPROACHING is
    stock = SimpleNamespace(_level_told=set())
    assert IdeasService._level_notices(stock, "X", "X", NIFTY_PREV, bars, at("09:46"), params, syms, {}) == []
    notice = {stable_id("STAGED", "X", "CE", bars[0].session, 1): "APPROACHING"}
    assert len(IdeasService._level_notices(stock, "X", "X", NIFTY_PREV, bars, at("09:46"), params, syms, notice)) == 1


def test_the_desk_read_carries_a_first_sight_with_no_contract_and_a_level_notice(realistic):  # noqa: F811
    client, store = realistic
    when = desk_at("10:00").isoformat()
    store.inbox.accept(event_id="seen1", source="IDEAS", category="WATCHLIST", title="WATCHLIST · RVNL · no strike yet",
                       message="SIMULATED", symbol="RVNL", event_at=when,
                       payload={"idea_id": "i-seen", "event_type": "WATCHLIST", "kind": "OPTION", "mode": "ALERT", "side": "BUY",
                                "symbol": "RVNL", "price": None, "contract": None,
                                "detail": {"level": 300.0, "spot": 301.0, "option_type": "PE",
                                           first_sight.STRIKE_PENDING_KEY: {"reason": QUOTE_PENDING, "text": "SIMULATED", "tried": []}}})
    store.inbox.accept(event_id="level1", source="IDEAS", category="OPTION_IDEA", title="LEVEL BROKEN · NIFTY above 24,579.90",
                       message="SIMULATED", symbol="NIFTY", event_at=when,
                       payload={"event_type": first_sight.LEVEL_BROKEN, "kind": "OPTION", "mode": "ALERT", "side": "BUY",
                                "symbol": "NIFTY", "price": None, "contract": None,
                                "detail": {"level": 24579.9, "spot": 24593.7, "option_type": "CE", "hold_minutes": 15}})
    for view in ({"view": "desk"}, {}):
        reply = client.get("/api/ideas/monitor", params=view)
        assert reply.status_code == 200, reply.text
    queue = client.get("/api/ideas/monitor", params={"view": "desk"}).json()["queue"]
    watch = next(r for r in queue["watch"] if r["event_id"] == "seen1")
    assert watch["payload"]["detail"][first_sight.STRIKE_PENDING_KEY]["text"] == "SIMULATED"   # the Desk's line
    entries = queue["items"] + queue["blocked"] + queue["held"]
    assert not [r for r in entries if r["event_id"] in ("seen1", "level1")]        # never an approvable card


@pytest.mark.parametrize("kind", [first_sight.SETUP_SEEN, first_sight.LEVEL_BROKEN])
def test_the_desk_latency_counts_the_new_rows_as_notices_not_exits(kind):
    groups = latency_summary([_row(kind, "10:00", 5)], 90)["groups"]
    assert "notice" in groups and "exit" not in groups
