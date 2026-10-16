"""T-361: live staged/equity passes decide on CLOSED bars only and replay == live (F-002/H-001, F-013/K-011, H-002,
H-003, H-004). Fixtures re-create the audit reproductions docs/audit/2026-10/tools/F/f2, H/h1, H/h2, H/h4 (synthetic,
offline). Expected values are written from the scenario definitions, not from the production code under test."""
from __future__ import annotations

import random
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

from orchestrator import aiad_validation
from orchestrator.ideas import backtest_gate, staged
from orchestrator.ideas.equity import DailyContext, EquitySetup, find_trigger
from orchestrator.ideas.lifecycle import Idea, stable_id
from orchestrator.ideas.options import Contract, bs_price
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.service import IdeasService
from orchestrator.ideas.store import IdeaStore, successor_id

PARAMS = load_params()
STAGED = dict(PARAMS["staged"])
SESSION = date(2026, 10, 1)
D = datetime(2026, 10, 1, 9, 15, tzinfo=IST)
EXPIRY = date(2026, 10, 27)
PDH, PDL, ATR = 101.0, 97.0, 2.0


def context(symbol="XYZ", high=PDH, low=PDL, atr=ATR) -> DailyContext:
    return DailyContext(symbol, SESSION - timedelta(days=1), 99, high, low, 100, 1e6, 100, 100, 100, 100, 50, atr, 0,
                        1.0, 1e6, 100.0, high, high, high, low, low, low, high, 0.0, 300)


PREV = context()
CONTRACTS = [Contract(f"XYZ26OCT{k}CE", 9000 + k, "XYZ", EXPIRY, float(k), "CE", 500) for k in (100, 102, 104, 106)] + \
            [Contract(f"XYZ26OCT{k}PE", 8000 + k, "XYZ", EXPIRY, float(k), "PE", 500) for k in (94, 96, 98, 100)]


def minute(m: int) -> datetime:
    return D + timedelta(minutes=m)


def premium(contract: Contract, spot: float, at: datetime) -> float:
    years = (datetime.combine(contract.expiry, time(15, 30), IST) - at).total_seconds() / (365 * 86400)
    return round(bs_price(spot, contract.strike, years, 0.30, 0.065, contract.option_type), 2)


def option_series(under: list[Bar]):
    def bars_for(contract: Contract) -> list[Bar]:
        out = []
        for b in under:
            values = [premium(contract, x, b.ts) for x in (b.open, b.high, b.low, b.close)]
            out.append(Bar(b.ts, values[0], max(values), min(values), values[3], 100))
        return out
    return bars_for


def path(points) -> list[Bar]:
    """[(open, high, low, close, volume)] per minute from 09:15."""
    return [Bar(minute(m), *p) for m, p in enumerate(points)]


# ── h1 / f2: a spike inside a 5-minute bucket that fades before the bucket closes ────────────────────────────────

def h1_bar(m: int):
    if m < 60:
        return 100.0, 100.05, 99.95, 100.0, 1000
    if m == 60:
        return 100.0, 102.0, 100.0, 101.9, 40000
    if m == 61:
        return 101.9, 102.2, 101.8, 102.1, 40000
    if m in (62, 63, 64):
        return 102.1, 102.1, 100.5, 100.6, 1000
    if m < 80:
        return 100.6, 100.65, 100.55, 100.6, 1000
    if m < 85:
        return 100.6, 101.95, 100.6, 101.9, 30000
    return 101.9, 101.95, 101.85, 101.9, 1000


H1 = path([h1_bar(m) for m in range(375)])

# T-876: the immediate path compares a 5-minute bucket with that slot's average over earlier sessions (time-of-day
# relative volume); these scenarios carry three earlier sessions of flat 1,000-per-minute volume (5,000 per slot).
from orchestrator.ideas import rvol  # noqa: E402
FLAT = rvol.build_slot_profile([Bar(D - timedelta(days=d) + timedelta(minutes=m), 100, 100, 100, 100, 1000)
                                for d in (1, 2, 3) for m in range(375)], SESSION, 5, 5, 3)


def test_forming_bucket_is_never_evaluated():
    # f2: the pass at 10:17 sees the 10:15 and 10:16 bars only (both far above PDH on huge volume); the 10:15-10:20
    # bucket is not complete, so there is no decision yet (old code: (10:20, 102.1), stamped in the future).
    assert staged.find_breakout_at(PREV, H1[:62], "CE", STAGED) is None
    assert staged.find_breakout_at(PREV, H1[:62], "CE", STAGED, now=minute(62)) is None
    # the completed bucket closes at 100.6, below PDH: never a breakout
    assert staged.find_breakout_at(PREV, H1[:65], "CE", STAGED) is None


def test_bucket_with_a_missing_last_minute_is_decided_when_the_next_bar_closes():
    quiet = [(100.0, 100.05, 99.95, 100.0, 1000)] * 35            # 09:15-09:49
    surge = [(100.5, 102.0, 100.5, 101.8, 20000)] * 4             # 09:50-09:53, no 09:54 bar
    bars = path(quiet + surge)
    after = bars + [Bar(minute(40), 101.8, 101.9, 101.7, 101.8, 1000)]   # 09:55 bar closes at 09:56
    assert staged.find_breakout_at(PREV, bars, "CE", STAGED, profile=FLAT) is None
    assert staged.find_breakout_at(PREV, after, "CE", STAGED, profile=FLAT) == (minute(41), 101.8)


def test_h1_live_walk_never_stamps_the_future_and_equals_the_replay():
    seen = {}
    options = option_series(H1)
    for n in range(40, 200):
        now = minute(n)
        for idea in staged.simulate_staged("XYZ", PREV, H1[:n], CONTRACTS, options, STAGED, now=now):
            for event in idea.events:
                assert event.at <= now, f"{event.type} stamped {event.at:%H:%M} at pass {now:%H:%M}"
                seen.setdefault(event.event_id, (event.type, event.at, event.price))
    replay = staged.simulate_staged("XYZ", PREV, H1[:200], CONTRACTS, options, STAGED, now=minute(200))
    replayed = {e.event_id: (e.type, e.at, e.price) for i in replay for e in i.events}
    assert seen == replayed                       # 0 LIVE_ONLY and 0 REPLAY_ONLY events (f3 reverse check)
    first = sorted(replayed.values(), key=lambda x: x[1])[0]
    assert first[0] == "WATCHLIST" and first[1] == minute(95)   # 10:50, the only genuine first stage


# ── F-013: the immediate path precedes a watchlist that forms later the same day ────────────────────────────────

def f013_session() -> list[Bar]:
    quiet = [(100.0, 100.05, 99.95, 100.0, 1000)] * 30                      # 09:15-09:44 below PDH
    above = [(101.2, 101.25, 101.15, 101.2, 1000)] * 5                      # 09:45-09:49 beyond PDH, normal volume
    surge = [(101.2 + 0.1 * i, 101.3 + 0.12 * i, 101.15 + 0.1 * i, 101.3 + 0.12 * i, 10000) for i in range(5)]
    hold = [(101.8, 101.85, 101.75, 101.8, 1000)] * 60                      # holds: a watchlist forms at 10:00
    return path(quiet + above + surge + hold)


def test_path_choice_is_causal_replay_keeps_the_earlier_immediate_entry():
    bars = f013_session()
    setup, at_signal = staged.first_stage("XYZ", PREV, bars, "CE", STAGED, profile=FLAT)
    assert setup is None and at_signal is not None and at_signal[0] == minute(40)   # 09:55 bucket close
    assert staged.find_watch("XYZ", PREV, bars, "CE", STAGED).watch_at == minute(45)  # 10:00 forms later
    full = staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, option_series(bars), STAGED, volume_profile=FLAT)
    live = staged.simulate_staged("XYZ", PREV, bars[:41], CONTRACTS, option_series(bars), STAGED, now=minute(41),
                                  volume_profile=FLAT)
    first_full = [(e.type, e.at) for i in full for e in i.events if i.family == "STAGED_BREAKOUT"][:1]
    first_live = [(e.type, e.at) for i in live for e in i.events if i.family == "STAGED_BREAKOUT"][:1]
    assert first_full == first_live == [("IDEA", minute(40))]


# ── TEMPORAL INVARIANCE: results for time t are unchanged when every bar after t is removed ─────────────────────

def random_session(seed: int, burst: bool = False) -> list[Bar]:
    """Random walk near the previous-day range; ``burst``: one 3-8 minute high-volume push at a random minute (the
    shape of an immediate 'at' entry, often straddling a 5-minute bucket boundary)."""
    rng = random.Random(seed)
    price, out = 100.0 + rng.uniform(-1.0, 0.5), []
    drift = rng.choice([0.004, -0.004, 0.0])
    start, length, sign = rng.randint(31, 200), rng.randint(3, 8), rng.choice([1, -1])
    for m in range(375):
        pushing = burst and start <= m < start + length
        spike = pushing or rng.random() < 0.03
        step = rng.gauss(drift, 0.06) + (sign * 0.35 if pushing else rng.choice([0.5, -0.5]) if spike else 0.0)
        o, c = price, max(90.0, price + step)
        h, l = max(o, c) + abs(rng.gauss(0, 0.03)), min(o, c) - abs(rng.gauss(0, 0.03))
        out.append(Bar(minute(m), round(o, 2), round(h, 2), round(l, 2), round(c, 2),
                       rng.randint(500, 1500) * (8 if spike else 1)))
        price = c
    return out


def events_until(ideas: list[Idea], t: datetime) -> set[tuple]:
    return {(i.idea_id, e.event_id, e.type, e.at, e.price) for i in ideas for e in i.events if e.at <= t}


SESSIONS = [random_session(seed) for seed in range(8)] + [random_session(seed, True) for seed in range(8)] +     [H1, f013_session()]


@pytest.mark.parametrize("index", range(len(SESSIONS)))
def test_staged_results_are_invariant_to_bars_after_t(index):
    bars = SESSIONS[index]
    options = option_series(bars)
    full = staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, STAGED)
    step = 1 if index >= 16 else 3   # every minute for the h1 / F-013 fixtures (mid-bucket and pre-watch cuts)
    cuts = list(range(25 + index % step, len(bars) + 1, step)) + [len(bars)]
    for n in cuts:
        t = minute(n)
        part = staged.simulate_staged("XYZ", PREV, bars[:n], CONTRACTS, options, STAGED, now=t)
        assert all(e.at <= t for i in part for e in i.events), f"session {index}: event after the clock {t:%H:%M}"
        assert events_until(part, t) == events_until(full, t), f"session {index} differs at {t:%H:%M}"
        # the live clock never lets a pass read a bar that had not closed: passing all bars changes nothing
        live = staged.simulate_staged("XYZ", PREV, bars, CONTRACTS, options, STAGED, now=t)
        assert events_until(live, t) == events_until(part, t)


def test_index_staged_results_are_invariant_too():
    rng = random.Random(7)
    level = context("NIFTY 50", high=25000.0, low=24800.0, atr=180.0)
    price, raw = 24990.0, []
    for m in range(375):
        c = price + rng.gauss(0.6, 6.0)
        raw.append(Bar(minute(m), price, max(price, c) + 2, min(price, c) - 2, c, 0))   # index: zero volume
        price = c
    chain = [Contract(f"NIFTY26OCT{k}{t}", k + (0 if t == "CE" else 1), "NIFTY", EXPIRY, float(k), t, 75)
             for k in range(24500, 25600, 100) for t in ("CE", "PE")]
    options = option_series(raw)
    full = staged.simulate_staged("NIFTY 50", level, raw, chain, options, STAGED)
    for n in range(30, 376, 23):
        part = staged.simulate_staged("NIFTY 50", level, raw[:n], chain, options, STAGED, now=minute(n))
        assert events_until(part, minute(n)) == events_until(full, minute(n))


def equity_setup(trigger=100.0, side="BUY", atr=2.0) -> EquitySetup:
    ctx = replace(context("EQ", atr=atr), avg_volume20=1000.0)   # any intraday volume is "on pace"
    return EquitySetup("EQ", side, "PULLBACK", SESSION - timedelta(days=1), trigger, 0.5, 70.0, ("r",), ctx)


def fifteen(points) -> list[Bar]:
    return [Bar(D + timedelta(minutes=15 * i), *p) for i, p in enumerate(points)]


@pytest.mark.parametrize("seed", range(12))
def test_equity_trigger_is_invariant_to_bars_after_t(seed):
    rng = random.Random(100 + seed)
    price, points = 99.0, []
    for _ in range(25):
        c = price + rng.gauss(0.1, 0.5)
        points.append((price, max(price, c) + 0.2, min(price, c) - 0.2, c, rng.randint(1000, 6000)))
        price = c
    bars = fifteen(points)
    full = find_trigger(equity_setup(), bars, PARAMS, 15)
    decided = None
    for k in range(1, len(bars) + 1):
        result = find_trigger(equity_setup(), bars[:k], PARAMS, 15)
        if decided is None and result is not None:
            decided = result
        assert result in (None, full) and (decided is None or result == decided)
    assert decided == full


# ── H-003: equity entry is the price at alert time; an extended crossing bar is skipped ─────────────────────────

def test_crossed_inside_bar_beyond_max_gap_is_extended_skipped():
    # h2: trigger 100, the bar opens 99.9 inside, closes 104.2 (2.1 ATR beyond): old code quoted 100.1
    bars = fifteen([(99.5, 99.8, 99.4, 99.7, 3000), (99.9, 104.5, 99.8, 104.2, 9000)])
    assert find_trigger(equity_setup(), bars, PARAMS, 15) == "EXTENDED_SKIPPED"


def test_crossed_inside_bar_quotes_the_bar_close_and_the_trigger_level():
    bars = fifteen([(99.5, 99.8, 99.4, 99.7, 3000), (99.9, 100.9, 99.8, 100.6, 9000)])
    hit = find_trigger(equity_setup(), bars, PARAMS, 15)
    assert hit.entry == 100.6 and hit.level == 100.1 and hit.bar == bars[1]


# ── H-004: a pending idea is cancelled when the underlying closes beyond its own invalidation ──────────────────

def h4_session() -> list[Bar]:
    def spot(m: int) -> float:
        if m < 30:
            return 100.5
        if m < 60:
            return 101.6
        if m < 75:
            return 101.6 - 0.12 * (m - 59)
        return 99.8
    out = []
    for m in range(150):
        s0, s1 = (spot(m - 1) if m else spot(0)), spot(m)
        # h4 had a 5x volume burst at 09:45-09:49; with the causal path choice (F-013) that burst is itself an
        # immediate entry at 09:50 (as the old LIVE pass already took it), so this variant keeps volume flat to
        # exercise the watchlist -> pending IDEA path that H-004 is about.
        out.append(Bar(minute(m), s0, max(s0, s1) + 0.02, min(s0, s1) - 0.02, s1, 1000))
    return out


def test_pending_idea_cancelled_when_underlying_breaks_its_invalidation():
    bars = h4_session()
    contracts = [c for c in CONTRACTS if c.option_type == "CE"]
    ideas = staged.simulate_staged("XYZ", PREV, bars, contracts, option_series(bars), STAGED, now=minute(150))
    idea = next(i for i in ideas if i.family == "STAGED_BREAKOUT")
    kinds = [e.type for e in idea.events]
    assert kinds[:2] == ["WATCHLIST", "IDEA"] and kinds[-1] == "IDEA_CANCELLED" and "ACTIVATED" not in kinds
    posted = idea.events[1].at
    first_break = next(b.ts + timedelta(minutes=1) for b in bars
                       if b.ts + timedelta(minutes=1) > posted and b.close < idea.underlying_invalidation)
    assert idea.status == "CANCELLED" and idea.events[-1].at == first_break == minute(71)   # 10:26 (h4)
    # before the break the idea is still pending (and approvable)
    early = staged.simulate_staged("XYZ", PREV, bars[:70], contracts, option_series(bars), STAGED, now=minute(70))
    assert next(i for i in early if i.family == "STAGED_BREAKOUT").status == "PENDING"


# ── H-002: a stored entry whose trigger is gone is withdrawn and never blocks the genuine setup ─────────────────

@pytest.fixture
def live_store(tmp_path, monkeypatch):
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    return store


def phantom() -> Idea:
    """What the old live pass stored at 10:17 in h1: IDEA + ACTIVATED 'at' 10:20 from the forming bucket."""
    idea_id = stable_id("STAGED", "XYZ", "CE", SESSION, 1)
    contract = {"tradingsymbol": "XYZ26OCT104CE", "instrument_token": 9104, "underlying": "XYZ",
                "expiry": EXPIRY.isoformat(), "expiry_display": "27 Oct 2026", "strike": 104.0, "strike_display": "104",
                "option_type": "CE", "lot_size": 500, "exchange": "NFO", "label": "XYZ OCT 104 CE"}
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="XYZ", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=2.64, entry_at=minute(65), stop=2.3, targets=[3.0, 3.3, 3.6], reasons=["x"],
                opened_session=SESSION, contract=contract, underlying_invalidation=100.1, status="ACTIVE")
    levels = dict(stop=2.3, targets=[3.0, 3.3, 3.6], reasons=["x"], underlying_invalidation=100.1, condition="at")
    idea.emit("IDEA", minute(65), 2.64, **levels)
    idea.emit("ACTIVATED", minute(65), 2.64, stop=2.3, targets=[3.0, 3.3, 3.6])
    return idea


def test_conflicting_phantom_is_withdrawn_and_the_genuine_watchlist_reaches_the_inbox(live_store):
    screen = backtest_gate.Screen(False, {})
    stored = phantom()
    created = live_store.save_ideas([stored], None, screen, minute(62))
    assert len(created) == 2
    fresh = staged.simulate_staged("XYZ", PREV, H1[:96], CONTRACTS, option_series(H1), STAGED, now=minute(96))
    cycle1 = next(i for i in fresh if i.idea_id == stored.idea_id)
    assert cycle1.events[0].type == "WATCHLIST"
    created = live_store.save_ideas(fresh, None, screen, minute(96))
    record = live_store.idea(stored.idea_id)
    assert record["status"] == "WITHDRAWN" and record["events"][-1]["type"] == "IDEA_WITHDRAWN"
    assert record["events"][-1]["detail"]["reason"]
    for event in stored.events:   # the phantom's inbox rows stop being approvable
        assert live_store.inbox.get(event.event_id)["status"] == "LAPSED"
    successor = live_store.idea(successor_id(stored.idea_id))
    assert successor is not None and successor["events"][0]["type"] == "WATCHLIST"
    titles = [c["title"] for c in created]
    assert any(t.startswith("WATCHLIST") for t in titles)
    # later passes extend the successor (no repeated conflict, no second withdrawal)
    live_store.save_ideas(staged.simulate_staged("XYZ", PREV, H1[:120], CONTRACTS, option_series(H1), STAGED,
                                                 now=minute(120)), None, screen, minute(120))
    assert live_store.last_save["conflicts"] == [] and live_store.idea(stored.idea_id)["status"] == "WITHDRAWN"


def test_a_stored_entry_whose_trigger_vanished_is_found(live_store):
    stored = phantom()
    live_store.save_ideas([stored], None, backtest_gate.Screen(False, {}), minute(62))
    today = live_store.ideas(None, 50, SESSION.isoformat(), False, 0, "none")
    # pass at 10:25: the 10:15 bucket closed below PDH; no watchlist and no immediate entry exist for CE
    gone = IdeasService._vanished_triggers("XYZ", "XYZ", PREV, H1[:70], STAGED, minute(70), today, FLAT)
    assert gone == [stored.idea_id]
    assert live_store.withdraw_ideas(gone, "trigger gone", minute(70)) == [stored.idea_id]
    assert live_store.idea(stored.idea_id)["status"] == "WITHDRAWN"
    # an idea whose trigger still exists is kept
    assert IdeasService._vanished_triggers("XYZ", "XYZ", PREV, H1[:120], STAGED, minute(120), [
        {"idea_id": "k", "symbol": "XYZ", "family": "STAGED_BREAKOUT", "status": "PENDING"}], FLAT) == []


def test_cancelled_idea_lapses_its_pending_entry_row(live_store):
    bars = h4_session()
    contracts = [c for c in CONTRACTS if c.option_type == "CE"]
    screen = backtest_gate.Screen(False, {})
    pending = staged.simulate_staged("XYZ", PREV, bars[:70], contracts, option_series(bars), STAGED, now=minute(70))
    live_store.save_ideas(pending, None, screen, minute(70))
    idea_event = next(e for i in pending for e in i.events if e.type == "IDEA")
    assert live_store.inbox.get(idea_event.event_id)["status"] == "PENDING_APPROVAL"
    later = staged.simulate_staged("XYZ", PREV, bars[:80], contracts, option_series(bars), STAGED, now=minute(80))
    live_store.save_ideas(later, None, screen, minute(80))
    assert live_store.inbox.get(idea_event.event_id)["status"] == "LAPSED"
    cancel = next(e for i in later for e in i.events if e.type == "IDEA_CANCELLED")
    assert live_store.inbox.get(cancel.event_id)["status"] == "ALERT_ONLY"
