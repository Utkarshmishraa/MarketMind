"""MM-MVP-023 (T-3299, owner 11 Nov 2026): live / replay parity of the options lane's regime state and scenario
decisions. Identical closes, timing and configuration give identical decisions, in bullish, bearish, sideways, unknown
and transition conditions.

The same synthetic NIFTY 1-minute closes (seeded walks on the real exchange calendar, SIMULATED prices) are fed two ways
into the one lane pass (runner.run_bar_close with every scenario and T1 switched on), at the same 1-minute closes:

* LIVE: Kite-like reads as of the close: every series served only from the ``since`` the lane asks for, built from the
  bars traded before the read, so the 1-, 5- and 15-minute candles still forming are in the feed;
* REPLAY: the backtest's way: the WHOLE cached history resampled (backtest.core.data.resample), later bars included,
  served from the same ``since``.

Each path writes its own ideas store; every trigger's decision (scenario id, regime state, state, failed_check) must be
the same in both, and the environment (regime_state.environment) at each close the same on both feeds. Fails on a lane
that reads a forming candle or a bar after its close on either path (the decisions or the state then differ). Mocked
quotes and a fixed clock; no Kite, no orders: decision support only.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import random
from datetime import date, timedelta

import pytest

import shared.session
from backtest.core.data import resample
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import qualify, qualify_read, record, runner
from ideas.ideas.option_lane.scenarios import regime_state, registry
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t3299_scenario_lane import CHAINS, _good, _params

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
NIFTY, BANK = 99, 98
SCENARIOS = ("B2", "B3", "S1", "S2A", "S2B", "S3", "R1", "R2", "R3", "T1")
MINUTES = {"1m": 1, "5m": 5, "15m": 15}


def _sessions(before: int) -> list[date]:
    first = shared.session.oldest_kept_session(DAY, before + 1)
    out, day = [], first
    while day <= DAY:
        if shared.session.may_be_session(day) and shared.session.session_open_at(day) is not None:
            out.append(day)
        day += timedelta(days=1)
    return out


def closes(shape, sessions: int, seed: int) -> list[Bar]:
    """NIFTY 1-minute bars of the last ``sessions`` sessions up to DAY (each session's first 375 minutes); ``shape``
    (fraction of the history done -> drift per minute) steers a seeded walk."""
    days = _sessions(sessions)
    total = 375 * len(days)
    rng, price, out = random.Random(seed), 24000.0, []
    for day in days:
        opened = shared.session.session_open_at(day)
        for i in range(375):
            o = price
            price = round(price + shape(len(out) / total, price) + rng.gauss(0.0, 3.0), 2)
            out.append(Bar(opened + timedelta(minutes=i), o, max(o, price) + rng.random() * 2,
                           min(o, price) - rng.random() * 2, price, 1000 + rng.randrange(500)))
    return out


SHAPES = {   # name -> (shape, sessions of history, seed, the closes judged (minutes after the open), states they hold)
    "bullish": (lambda f, p: 0.6, 6, 1, range(60, 91), {"uptrend"}),
    "bearish": (lambda f, p: -0.6, 6, 2, range(100, 131), {"downtrend"}),
    "sideways": (lambda f, p: 0.005 * (24000.0 - p), 6, 3, range(30, 66), {"sideways"}),
    "transition": (lambda f, p: -0.6 if f < 0.86 else 1.6, 6, 4, range(28, 68),
                   {"sideways", "bullish_transition", "uptrend"}),
    "unknown": (lambda f, p: 0.6, 1, 5, range(60, 71), {"unknown"}),   # one session: under 260 closed 5-minute bars
}


def feed(minute: list[Bar], replay: bool):
    """deps.bars of one path (see the module docstring); the same token for NIFTY and BANKNIFTY."""
    whole = {k: (minute if n == 1 else resample(minute, n)) for k, n in MINUTES.items()} if replay else None

    def at_read(at):
        async def bars(token, interval, since):
            if token not in (NIFTY, BANK) or interval not in MINUTES:
                return []
            if replay:
                rows = whole[interval]
            else:
                traded = [b for b in minute if b.ts < at]
                rows = traded if interval == "1m" else resample(traded, MINUTES[interval])
            return [b for b in rows if b.ts >= since]
        return bars
    return at_read


def run_path(store, minute: list[Bar], replay: bool, at_minutes) -> None:
    params = _params(SCENARIOS)
    bars_at, ticks = feed(minute, replay), itertools.count()
    for m in at_minutes:
        at = OPENED + timedelta(minutes=m, seconds=2)
        clock = at + timedelta(seconds=3)

        async def quotes(contracts, clock=clock):
            return {c["tradingsymbol"]: _good(c, clock) for c in contracts}

        async def signals(_at):
            return []
        deps = LaneDeps(params=params, tokens={}, contracts=CHAINS, index_tokens={"NIFTY": NIFTY, "BANKNIFTY": BANK},
                        bars=bars_at(at), quote_reader=quotes, watchlist=lambda day: None, prev_levels=lambda d, r: {},
                        signals=signals, clock=lambda clock=clock: clock, monotonic=lambda: next(ticks) * 0.01,
                        recorder=record.StoreRecorder(store), mine=my_strategies.Settings())
        asyncio.run(runner.run_bar_close(at, deps))


def decisions(store) -> dict[str, list[tuple]]:
    """{trigger id: [(family, symbol, side, state, failed_check, scenario id, regime state), ...]} in order."""
    out: dict[str, list[tuple]] = {}
    with store.connect() as conn:
        rows = conn.execute("SELECT trigger_id, family, symbol, side, state, failed_check, quote_json FROM option_lane_log"
                            " ORDER BY id").fetchall()
    for r in rows:
        audit = (json.loads(r["quote_json"] or "{}") or {}).get("audit") or {}
        out.setdefault(r["trigger_id"], []).append(
            (r["family"], r["symbol"], r["side"], r["state"], r["failed_check"],
             (audit.get("scenario") or {}).get("id"), (audit.get("regime") or {}).get("state")))
    return out


def environments(minute: list[Bar], replay: bool, at_minutes) -> list[str]:
    """regime_state.environment at each close on one path's NIFTY 5-minute bars (asked by count, as the lane does)."""
    params = _params(SCENARIOS)
    qcfg, book = qualify.settings(params), registry.load(params)
    bars_at, out = feed(minute, replay), []
    needed = int(qcfg["regime_bars"]) + int(book.regime_states["lookback_bars"])
    for m in at_minutes:
        at = OPENED + timedelta(minutes=m, seconds=2)
        five = asyncio.run(qualify_read.nifty_regime_bars(_Reader(bars_at(at)), NIFTY, DAY, at, needed))
        out.append(regime_state.environment(five, at, int(qcfg["regime_bars"]), book.regime_states).state)
    return out


class _Reader:
    """The one LaneDeps field nifty_regime_bars reads (``schedule`` None: shared.session loads the calendar)."""
    schedule = None

    def __init__(self, bars):
        self.bars = bars


@pytest.fixture
def stores(tmp_path):
    out = []
    for name in ("live", "replay"):
        s = IdeaStore(tmp_path / f"{name}.sqlite3", "LIVE")
        s.initialize()
        out.append(s)
    return out


@pytest.mark.parametrize("name", list(SHAPES))
def test_live_and_replay_of_the_same_closes_give_the_same_state_and_scenario_decisions(name, stores):
    shape, sessions, seed, judged, states = SHAPES[name]
    minute = closes(shape, sessions, seed)
    live_env, replay_env = environments(minute, False, judged), environments(minute, True, judged)
    assert live_env == replay_env
    assert set(live_env) == states, f"{name}: the synthetic closes no longer hold {states}"
    live, replay = stores
    run_path(live, minute, False, judged)
    run_path(replay, minute, True, judged)
    got_live, got_replay = decisions(live), decisions(replay)
    assert got_live == got_replay
    scenario_rows = [d for rows in got_live.values() for d in rows if d[5] is not None]
    assert {d[6] for d in scenario_rows} <= states   # each decision carries its close's state
    if name == "unknown":   # every switched-on scenario refused with the reason, once a session
        assert scenario_rows and all(d[3] == "REFUSED" and d[4] == "scenario_data" for d in scenario_rows)


def test_the_after_close_check_replays_each_scenario_trigger_and_warns_on_a_state_mismatch(tmp_path, monkeypatch,
                                                                                           caplog):
    """The after-close check (backtest.sandbox.regime_live_check) reads the lane's own scenario rows: the replayed
    environment agrees with each; a row whose logged state the replay does not give is one warning naming it. Fails
    before MM-MVP-023: the check read only the regime router's rows (no scenario row compared, no such warning)."""
    from backtest.sandbox import regime_live_check as rlc
    shape, sessions, seed, judged, _states = SHAPES["transition"]
    minute = closes(shape, sessions, seed)
    db = tmp_path / "orchestrator.sqlite3"
    live = IdeaStore(db, "LIVE")
    live.initialize()
    run_path(live, minute, False, judged)
    rows = rlc.judged_scenarios(live, DAY.isoformat())
    assert rows and "bullish_transition" in {r["state"] for r in rows}
    params = _params(SCENARIOS)
    monkeypatch.setattr("shared.contracts.ideas_params.load_params", lambda *a, **k: params)
    monkeypatch.setattr(rlc, "stored_five_minute", lambda data_dir=None: resample(minute, 5))
    with caplog.at_level(logging.WARNING, logger=rlc.__name__):
        assert rlc.run(["--session", DAY.isoformat(), "--ideas-db", str(db)]) == 0
    assert not [r for r in caplog.records if "mismatch" in r.getMessage()]
    with live.connect() as conn:   # the log is append-only: a copy of a transition row that says uptrend instead
        src = conn.execute("SELECT * FROM option_lane_log WHERE source='scenario' AND trigger_id=? ORDER BY id",
                           (next(r["trigger_id"] for r in rows if r["state"] == "bullish_transition"),)).fetchone()
        facts = json.loads(src["quote_json"])
        facts["audit"]["regime"]["state"] = "uptrend"
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, tradingsymbol, quote_json)"
                     " VALUES (?,?,'t-other',?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (src["mode"], src["session"], src["state"], src["failed_check"], src["words"], src["source"],
                      src["family"], src["symbol"], src["side"], src["level"], src["bar_close_at"], src["fired_at"],
                      src["delay_s"], src["tradingsymbol"], json.dumps(facts)))
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=rlc.__name__):
        assert rlc.run(["--session", DAY.isoformat(), "--ideas-db", str(db)]) == 1
    (warned,) = [r.getMessage() for r in caplog.records if "option_lane_scenario_mismatch" in r.getMessage()]
    assert "trigger=t-other" in warned and "state live=uptrend replay=bullish_transition" in warned
