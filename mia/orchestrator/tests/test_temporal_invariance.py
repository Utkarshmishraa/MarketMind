"""T-375 (audit N-005; defects F-013 / F-002): prefix invariance of every time-series decision path.

Metamorphic property (no Hypothesis, plain loops over seeded fixtures): for the equity pass, the intraday-option pass,
the staged pass and the picks board, the events decided up to time t must be IDENTICAL when every bar after t is removed,
and a run that is only given bars closed by t must never stamp an event later than t. An engine that reads a bar with a
timestamp beyond t (look-ahead) or decides on a forming bar fails here.

Expected values are not derived from the production logic: the oracle is the engine's own answer on a shorter input.
Synthetic data: seeded random walks with an injected drift so each path triggers. When a replay cache root is
readable (replay_lab.backtest.data_root: /opt/marketmind/mia/replay_lab/data on the deployed stack), the staged pass
is also checked read-only on the newest real recorded session of two underlyings; otherwise that test is SKIPPED with
the reason (never a silent pass). No Kite, no network, no orders.
"""
from __future__ import annotations

import math
import os
import random
from datetime import date, datetime, timedelta

import pytest

from orchestrator.ideas import picks
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.options import Contract, bs_price
from orchestrator.ideas.params import load_params
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.simulate import simulate_equity, simulate_options
from orchestrator.ideas.staged import simulate_staged
from orchestrator.tests.test_ideas_engine import ctx as daily_ctx

PARAMS = load_params()
STAGED = dict(PARAMS["staged"])
DAY = date(2026, 10, 1)            # a Thursday; the previous context is dated 30 Sep 2026
OPEN = datetime.combine(DAY, datetime.min.time(), IST).replace(hour=9, minute=15)
SEEDS = range(6)


# ── helpers ───────────────────────────────────────────────────────────────────────────────────────────────────────

def cut(bars: list[Bar], at: datetime, minutes: int) -> list[Bar]:
    """Only the bars CLOSED by ``at`` (open time + bar size <= at)."""
    return [b for b in bars if b.ts + timedelta(minutes=minutes) <= at]


def events_of(ideas) -> set[tuple]:
    return {(i.idea_id, e.type, e.at, e.price) for i in ideas for e in i.events}


def upto(events: set[tuple], at: datetime) -> set[tuple]:
    return {e for e in events if e[2] <= at}


def walk(seed: int, start: float, n: int, minutes: int, drift_from: int, drift_bars: int, drift: float,
         sigma: float, base_volume: int, surge: int = 4) -> list[Bar]:
    """Seeded random walk of ``n`` bars of ``minutes`` with an upward drift window (and a volume surge at its start)."""
    rnd = random.Random(seed)
    px, out = start, []
    for i in range(n):
        mu = drift if drift_from <= i < drift_from + drift_bars else 0.0
        o = px
        c = px * math.exp(rnd.gauss(mu, sigma))
        h = max(o, c) * (1 + abs(rnd.gauss(0, sigma / 3)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, sigma / 3)))
        v = rnd.randint(base_volume, 2 * base_volume) * (surge if drift_from <= i < drift_from + 3 else 1)
        out.append(Bar(OPEN + timedelta(minutes=i * minutes), o, h, l, c, v))
        px = c
    return out


def assert_prefix_invariant(full: set[tuple], prefix: set[tuple], at: datetime, label: str) -> None:
    late = {e for e in prefix if e[2] > at}
    assert not late, f"{label}: a run given only bars closed by {at:%H:%M} stamped events later than that: {sorted(late)}"
    missing = upto(full, at) - prefix
    extra = prefix - upto(full, at)
    assert not missing and not extra, (f"{label}: events up to {at:%H:%M} changed when later bars were removed; "
                                       f"missing from the prefix run {sorted(missing)}, only in the prefix run {sorted(extra)}")


# ── equity pass (15-minute bars, FLASH ideas) ─────────────────────────────────────────────────────────────────────

def equity_prev() -> DailyContext:
    # BUY BREAKOUT setup: close 101 > EMA20 100 > EMA50 95, RSI 60, trigger = 20-session high 103, 0.5 ATR away
    return daily_ctx(symbol="X", session=date(2026, 9, 30))


def equity_bars(seed: int) -> list[Bar]:
    return walk(seed, 101.0, 25, 15, drift_from=3 + seed % 5, drift_bars=6, drift=0.006, sigma=0.004, base_volume=400)


def run_equity(bars: list[Bar]):
    return simulate_equity("X", [], bars, 15, [DAY], PARAMS, contexts=[equity_prev()])


def test_equity_pass_is_prefix_invariant_on_seeded_paths():
    triggered = 0
    for seed in SEEDS:
        bars = equity_bars(seed)
        full = events_of(run_equity(bars))
        triggered += bool(full)
        cuts = sorted({e[2] for e in full}) + [OPEN + timedelta(minutes=15 * k) for k in (4, 10, 18, 25)]
        for at in cuts:
            prefix = events_of(run_equity(cut(bars, at, 15)))
            assert_prefix_invariant(full, prefix, at, f"equity seed {seed}")
    assert triggered >= 3, "the fixture must trigger on most seeds for the property to mean anything"


def test_equity_entry_is_decided_on_a_closed_bar_only():
    """The NEW_IDEA event of a 15-minute pass is stamped at a bar close; a run that stops one minute before that close
    does not know the idea yet (F-002 class: no decision on a forming bar)."""
    seen = 0
    for seed in SEEDS:
        bars = equity_bars(seed)
        for idea_id, kind, at, price in sorted(events_of(run_equity(bars)), key=lambda e: e[2]):
            if kind != "NEW_IDEA":
                continue
            seen += 1
            assert (at - OPEN).total_seconds() % (15 * 60) == 0, f"seed {seed}: NEW_IDEA at {at:%H:%M} is not a 15m close"
            before = events_of(run_equity(cut(bars, at - timedelta(minutes=1), 15)))
            assert not any(e[1] == "NEW_IDEA" for e in before), f"seed {seed}: idea known before its bar closed"
    assert seen >= 3


# ── intraday option pass (5-minute underlying bars, Black-Scholes premiums) ───────────────────────────────────────

def option_prev() -> DailyContext:
    # option_bias -> PE: MACD histogram < 0 and close 101 below EMA9 101.5; previous-day low 98 is the level to break
    return daily_ctx(symbol="X", session=date(2026, 9, 30), close=101.0, ema9=101.5, macd_hist=-1.0, low=98.0, high=102.0)


def option_contracts() -> list[Contract]:
    return [Contract(f"X26OCT{k}{s}", 1000 + k * 2 + (s == "PE"), "X", date(2026, 10, 27), float(k), s, 100)
            for k in range(80, 125, 5) for s in ("CE", "PE")]


def premium_series(under: list[Bar], contract: Contract, minutes: int) -> list[Bar]:
    """Premiums implied by the underlying path (flat 25 percent volatility); highs/lows from the underlying extremes."""
    expiry_close = datetime.combine(contract.expiry, datetime.min.time(), IST).replace(hour=15, minute=30)

    def price(spot: float, when: datetime) -> float:
        years = (expiry_close - when).total_seconds() / (365 * 86400)
        return round(bs_price(spot, contract.strike, years, 0.25, 0.065, contract.option_type), 2)

    out = []
    for b in under:
        when = b.ts + timedelta(minutes=minutes)
        hi, lo = (price(b.high, when), price(b.low, when)) if contract.option_type == "CE" else (price(b.low, when), price(b.high, when))
        out.append(Bar(b.ts, price(b.open, when), max(hi, lo), min(hi, lo), price(b.close, when), b.volume))
    return out


def option_bars(seed: int) -> list[Bar]:
    # 75 five-minute bars; a downward drift (negative mu) starts after the 30-minute opening range with a volume surge
    rnd_from = 8 + seed % 6
    return walk(seed, 100.0, 75, 5, drift_from=rnd_from, drift_bars=10, drift=-0.009, sigma=0.0015, base_volume=1000, surge=8)


# T-876: the surge is time-of-day relative volume, so the run carries three earlier sessions of flat 5m volume (the
# walk's mean 1,500 per bar); they are before DAY, so cutting at a time of DAY never touches them.
OPTION_HISTORY = [Bar(OPEN - timedelta(days=d) + timedelta(minutes=5 * i), 100.0, 100.1, 99.9, 100.0, 1500)
                  for d in (3, 2, 1) for i in range(75)]


def run_options(under: list[Bar], premiums: dict[int, list[Bar]]):
    return simulate_options("X", [], OPTION_HISTORY + under, [DAY], option_contracts(), premiums, PARAMS,
                            contexts=[option_prev()])


def test_intraday_option_pass_is_prefix_invariant_on_seeded_paths():
    signalled = 0
    for seed in SEEDS:
        under = option_bars(seed)
        premiums = {c.instrument_token: premium_series(under, c, 5) for c in option_contracts()}
        full = events_of(run_options(under, premiums))
        signalled += bool(full)
        cuts = sorted({e[2] for e in full}) + [OPEN + timedelta(minutes=5 * k) for k in (6, 12, 30, 60, 75)]
        for at in cuts:
            prefix = events_of(run_options(cut(under, at, 5), {k: cut(v, at, 5) for k, v in premiums.items()}))
            assert_prefix_invariant(full, prefix, at, f"intraday option seed {seed}")
    assert signalled >= 3, "the fixture must produce a signal on most seeds for the property to mean anything"


# ── staged pass (1-minute bars; the live pass passes ``now``) ─────────────────────────────────────────────────────

def staged_prev(first: float) -> DailyContext:
    return daily_ctx(symbol="X", session=date(2026, 9, 30), open=first, high=first * 1.004, low=first * 0.996,
                     close=first, atr=first * 0.012, hh20=first * 1.004, ll20=first * 0.996)


def staged_bars(seed: int) -> list[Bar]:
    return walk(seed, 1000.0, 360, 1, drift_from=20 + (seed * 37) % 150, drift_bars=60, drift=0.0006, sigma=0.0012,
                base_volume=500)


def staged_contracts() -> list[Contract]:
    return [Contract(f"X{k}{s}", 10_000 + k + (s == "PE"), "X", date(2026, 10, 27), float(k), s, 100)
            for k in range(900, 1101, 10) for s in ("CE", "PE")]


def run_staged(under: list[Bar], premiums: dict[int, list[Bar]], now: datetime | None = None):
    return simulate_staged("X", staged_prev(under[0].open if under else 1000.0), under, staged_contracts(),
                           lambda c: premiums.get(c.instrument_token, []), STAGED, now=now)


def _staged_fixture(seed: int):
    under = staged_bars(seed)
    premiums = {c.instrument_token: premium_series(under, c, 1) for c in staged_contracts()}
    return under, premiums


def test_staged_pass_is_prefix_invariant_on_seeded_paths():
    staged_events = 0
    for seed in SEEDS:
        under, premiums = _staged_fixture(seed)
        full = events_of(run_staged(under, premiums))
        staged_events += len(full)
        cuts = sorted({e[2] for e in full}) + [OPEN + timedelta(minutes=m) for m in (45, 120, 200, 300, 359)]
        for at in cuts:
            prefix = events_of(run_staged(cut(under, at, 1), {k: cut(v, at, 1) for k, v in premiums.items()}, now=at))
            assert_prefix_invariant(full, prefix, at, f"staged seed {seed}")
    assert staged_events >= 3, "the fixture must stage events on some seeds for the property to mean anything"


def test_staged_live_walk_never_stamps_the_future_and_matches_the_replay():
    """The live pass clock walks forward minute by minute (every 7th minute to keep the test fast): nothing it emits is
    stamped after its clock and every entry-stage event it emits is also in the full-day replay (live == replay)."""
    for seed in SEEDS:
        under, premiums = _staged_fixture(seed)
        full = events_of(run_staged(under, premiums))
        seen: set[tuple] = set()
        for m in range(10, 361, 7):
            now = OPEN + timedelta(minutes=m)
            live = events_of(run_staged(cut(under, now, 1), {k: cut(v, now, 1) for k, v in premiums.items()}, now=now))
            for e in live:
                assert e[2] <= now, f"seed {seed}: live pass at {now:%H:%M} stamped {e[1]} at {e[2]:%H:%M}"
                if e[1] in {"WATCHLIST", "IDEA", "ACTIVATED", "APPROACHING"}:
                    assert e in full, f"seed {seed}: live-only entry event {e} (pass clock {now:%H:%M})"
                seen.add(e)


# ── picks board (incremental; the closed 5m bar it confirms on is derived from the bars) ─────────────────────────

def picks_path(seed: int) -> list[Bar]:
    return walk(seed, 98.0, 120, 1, drift_from=15 + seed * 9, drift_bars=40, drift=0.0009, sigma=0.0008, base_volume=100)


def picks_source(cfg: dict) -> dict:
    row = {"symbol": "AAA", "company": "AAA Ltd.", "side": "BUY", "family": "BREAKOUT", "score": 80.0, "distance_atr": 0.3,
           "distance_pct": 0.5, "fno": False, "reasons": ["r1"],
           "levels_if_triggered": {"entry": 100.0, "target": 108.0, "stop": 96.0}, "contract_to_watch": None}
    src = picks.build_source(row, "BUY", None, [], cfg)
    assert src is not None
    return src


def closed5(bars: list[Bar], now: datetime) -> float | None:
    """Close of the last COMPLETE 5-minute bucket (all five minutes closed by ``now``)."""
    done = cut(bars, now, 1)
    buckets: dict[datetime, list[Bar]] = {}
    for b in done:
        buckets.setdefault(b.ts.replace(minute=b.ts.minute // 5 * 5, second=0, microsecond=0), []).append(b)
    complete = [g for start, g in sorted(buckets.items()) if start + timedelta(minutes=5) <= now]
    return complete[-1][-1].close if complete else None


def run_picks(bars: list[Bar], until: datetime, cfg: dict) -> list[dict]:
    state = picks.new_state(DAY.isoformat())
    src = picks_source(cfg)
    for b in bars:
        now = b.ts + timedelta(minutes=1)
        if now > until:
            break
        live = {"ltp": b.close, "change_pct": 1.0, "rel_volume": 2.0, "tags": [], "tick_age_s": 1.0,
                "instrument_token": 7, "closed5": closed5(bars, now)}
        picks.step(state, {("AAA", "BUY"): src}, {}, {"AAA": live}, None, now, cfg)
    return state["events"]


def test_picks_board_is_prefix_invariant_and_confirms_on_closed_bars_only():
    cfg = picks.load_config()
    cfg["confirm_on_close"] = True
    triggered = 0
    for seed in SEEDS:
        bars = picks_path(seed)
        end = bars[-1].ts + timedelta(minutes=1)
        full = run_picks(bars, end, cfg)
        full_set = {(e["time"], e["symbol"], e["event"], e["price"], e["detail"]) for e in full}
        triggered += any(e["event"] == "TRIGGERED" for e in full)
        for e in full:
            assert datetime.fromisoformat(e["time"]) <= end
        for at in sorted({datetime.fromisoformat(e["time"]) for e in full}) + [OPEN + timedelta(minutes=m) for m in (7, 33, 90)]:
            prefix = run_picks(cut(bars, at, 1), at, cfg)
            prefix_set = {(e["time"], e["symbol"], e["event"], e["price"], e["detail"]) for e in prefix}
            late = {e for e in prefix_set if datetime.fromisoformat(e[0]) > at}
            assert not late, f"picks seed {seed}: events stamped after {at:%H:%M}: {sorted(late)}"
            expected = {e for e in full_set if datetime.fromisoformat(e[0]) <= at}
            assert prefix_set == expected, f"picks seed {seed} at {at:%H:%M}: {sorted(prefix_set ^ expected)}"
    assert triggered >= 3, "the fixture must trigger on most seeds for the property to mean anything"


# ── real recorded sessions (read-only, when a replay cache root is readable) ─────────────────────────────────────

def _real_sessions():
    """[(symbol, prev DailyContext, 1m bars of the newest session, option bars by token)] for up to two underlyings."""
    try:
        from replay_lab.backtest import data_root, load_config
        from replay_lab.backtest.data import Cache
        from orchestrator.ideas.equity import daily_contexts
    except Exception as exc:   # noqa: BLE001
        pytest.skip(f"replay_lab.backtest not importable here: {type(exc).__name__}")
    try:
        root = data_root(load_config())
    except Exception as exc:   # noqa: BLE001
        pytest.skip(f"backtest config unreadable: {type(exc).__name__}")
    if root is None:
        pytest.skip("no replay cache root (data.roots in config/backtest.yaml or MIA_BACKTEST_DATA_DIR): real-session check not run")
    try:
        os.listdir(root)
    except PermissionError:
        pytest.skip(f"replay cache root {root} is not readable by this user: real-session check not run")
    cache = Cache(root, load_config())
    found = []
    for symbol in cache.underlyings()[:40]:
        if len(found) == 2:
            break
        minute = cache.bars("minute", symbol)
        daily = cache.daily(symbol)
        if len(minute) < 300 or len(daily) < 25:
            continue
        session = minute[-1].session
        bars = [b for b in minute if b.session == session]
        contexts = daily_contexts(symbol, daily)
        earlier = [c for c in contexts if c.session < session]
        if not bars or not earlier:
            continue
        contracts = cache.contracts().get(symbol) or []
        found.append((symbol, earlier[-1], bars, contracts, cache))
    if not found:
        pytest.skip(f"replay cache root {root} holds no underlying with minute and daily history: real-session check not run")
    return found


def test_staged_pass_is_prefix_invariant_on_real_recorded_sessions():
    for symbol, prev, bars, contracts, cache in _real_sessions():
        premiums: dict[str, list[Bar]] = {}

        def option_bars_for(c, _cache=cache, _premiums=premiums):
            if c.tradingsymbol not in _premiums:
                _premiums[c.tradingsymbol] = _cache.option_minutes(c.tradingsymbol)
            return _premiums[c.tradingsymbol]

        full = events_of(simulate_staged(symbol, prev, bars, contracts, option_bars_for, STAGED))
        cuts = sorted({e[2] for e in full})[:12] + [bars[0].ts + timedelta(minutes=m) for m in (60, 180, 300)]
        for at in cuts:
            prefix = events_of(simulate_staged(symbol, prev, cut(bars, at, 1), contracts,
                                               lambda c: cut(option_bars_for(c), at, 1), STAGED, now=at))
            assert_prefix_invariant(full, prefix, at, f"real session {symbol} {bars[0].session}")
