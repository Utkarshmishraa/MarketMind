"""T-375 (audit N-005; defects F-013 / F-002): prefix invariance of every time-series decision path.

Metamorphic property (no Hypothesis, plain loops over seeded fixtures): for the equity pass and the picks board, the events decided up to time t must be IDENTICAL when every bar after t is removed,
and a run that is only given bars closed by t must never stamp an event later than t. An engine that reads a bar with a
timestamp beyond t (look-ahead) or decides on a forming bar fails here.

Expected values are not derived from the production logic: the oracle is the engine's own answer on a shorter input.
Synthetic data: seeded random walks with an injected drift so each path triggers. No Kite, no network, no orders.
T-3267: the read-only check on a real recorded session is gone: no test runner has a replay cache root (it was skipped
on every run), and the seeded paths above cover the same property.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta


from ideas.ideas import picks_config, picks_rows, picks_scoring
from shared.contracts.daily_context import DailyContext
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.simulate import simulate_equity
from ideas.tests.test_ideas_engine import ctx as daily_ctx

PARAMS = load_params()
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


# ── picks board (incremental; the closed 5m bar it confirms on is derived from the bars) ─────────────────────────

def picks_path(seed: int) -> list[Bar]:
    return walk(seed, 98.0, 120, 1, drift_from=15 + seed * 9, drift_bars=40, drift=0.0009, sigma=0.0008, base_volume=100)


def picks_source(cfg: dict) -> dict:
    row = {"symbol": "AAA", "company": "AAA Ltd.", "side": "BUY", "family": "BREAKOUT", "score": 80.0, "distance_atr": 0.3,
           "distance_pct": 0.5, "fno": False, "reasons": ["r1"],
           "levels_if_triggered": {"entry": 100.0, "target": 108.0, "stop": 96.0}, "contract_to_watch": None}
    src = picks_scoring.build_source(row, "BUY", None, [], cfg)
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
    state = picks_rows.new_state(DAY.isoformat())
    src = picks_source(cfg)
    for b in bars:
        now = b.ts + timedelta(minutes=1)
        if now > until:
            break
        live = {"ltp": b.close, "change_pct": 1.0, "rel_volume": 2.0, "tags": [], "tick_age_s": 1.0,
                "instrument_token": 7, "closed5": closed5(bars, now)}
        picks_rows.step(state, {("AAA", "BUY"): src}, {}, {"AAA": live}, None, now, cfg)
    return state["events"]


def test_picks_board_is_prefix_invariant_and_confirms_on_closed_bars_only():
    cfg = picks_config.load_config()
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
