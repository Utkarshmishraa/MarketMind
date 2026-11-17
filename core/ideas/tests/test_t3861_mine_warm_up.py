"""T-3861 (live 17 Nov 2026, RECURRING after T-3465 / T-3617): 46 My strategy stock setups were MISSED, seen 17-18 min
after the 09:45 and 10:00 candles in alphabetical bursts (10:02 360ONE..BANDHANBNK, 10:03 BANKBARODA..GODFRYPHLP, 10:17
ABCAPITAL..ZYDUSLIFE), while index setups arrived in 11 s.

Root cause: the lane's My strategies reader warmed each symbol's closed sessions (21 days of 15-minute bars, one
non-urgent read each) and read today's 1-minute bars under ONE shared 4 s deadline, and only in the 4 minutes after a
candle closed: a slice of the alphabet became judgeable per close, the 1-minute reads found the budget spent while any
symbol was cold, and a candle missed in its window was first judged 15 min later. Now the warm-up runs on its own task at
every close and a due close reads only the newest minute of warm symbols.

Fixed clock and mocked bars (a virtual monotonic clock each read advances); no Kite, no market-data."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from ideas import clock as clk
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import live, mine_read
from shared.contracts.bar import Bar
from shared.contracts.ideas_params import load_params
from shared.session import IST

DAY = date(2026, 11, 17)
STOCKS = [f"S{i:03d}" for i in range(200)]          # ~ the 225 F&O stocks; S199 is last in the alphabet
WARM_READ_S, MINUTE_READ_S = 0.7, 0.015               # seconds per read (17 Nov: ~20 warm reads per 4 s; a minute read
#                                                       ~60 ms over the 4 overlapping reads _prefetch makes)


def _at(hh: int, mm: int, ss: int = 5) -> datetime:
    return datetime(DAY.year, DAY.month, DAY.day, hh, mm, ss, tzinfo=IST)


class _Bars:
    def __init__(self) -> None:
        self.held: dict = {}

    def bars(self, token, interval, since):
        return list(self.held.get((token, interval), []))


class _Service:
    """What the lane's reader uses of IdeasService: the clock, the bar cache and its one read path (_prefetch)."""

    def __init__(self, clock: list) -> None:
        self.v = clock                      # [virtual monotonic seconds]
        self.now = _at(9, 16)
        self.clock = lambda: self.now
        self.cache, self.state, self.sessions, self.store = _Bars(), {}, None, None
        self.quiet: dict = {}               # token -> the close at which its last minute is not flushed yet

    async def _prefetch(self, requests, now, urgent, deadline):
        done = []
        for token, interval, _start in requests:
            await asyncio.sleep(0)
            if deadline is not None and self.v[0] > deadline:
                done.append(False)
                continue
            self.v[0] += WARM_READ_S if interval == "15m" else MINUTE_READ_S
            if interval == "15m":
                self.cache.held[(token, "15m")] = [Bar(datetime(2026, 11, 16, 15, 15, tzinfo=IST), 1, 1, 1, 1, 1)]
            else:
                last = now.replace(second=0, microsecond=0)
                if self.quiet.get(token) == last:   # a quiet stock: the stream has not closed its last minute yet
                    last -= timedelta(minutes=1)
                first = datetime(DAY.year, DAY.month, DAY.day, 9, 15, tzinfo=IST)
                self.cache.held[(token, "1m")] = [Bar(first + timedelta(minutes=i), 1, 1, 1, 1, 1)
                                                  for i in range(int((last - first).total_seconds() // 60))]
            done.append(True)
        return done


STRATEGY = SimpleNamespace(minutes=15, universe="all", watchlist=None, family="MY_STOCK_TEST",
                           config={"extras": {"day_week_trend": {"enabled": False}}})
SETTINGS = SimpleNamespace(live=lambda: (STRATEGY,), run_minutes_after_close=4, warm_days=21, index_roots=(),
                           problems=())


def _scan(settings, rows, nifty, at, seen):
    """my_strategies.scan's contract: each row judged once per newest closed candle, up to its own last minute; a row
    without its closed sessions answers no data (no signal) and its candle is spent, as the evaluator does."""
    out, judged = [], 0
    for row in rows:
        if not row.bars or row.bars[-1].session != DAY:
            continue
        close = my_strategies.latest_close(15, min(at, row.bars[-1].ts + timedelta(minutes=1)))
        if close is None or seen.get((STRATEGY.family, row.symbol)) == close:
            continue
        seen[(STRATEGY.family, row.symbol)] = close
        judged += 1
        if any(b.session < DAY for b in row.bars):
            out.append({"symbol": row.symbol, "token": row.token,
                        "trigger_bar": {"tf": "15m", "ts_open": (close - timedelta(minutes=15)).isoformat()}})
    return out, {"symbols": len(rows), "judged": judged, "signals": len(out), "no_data": 0, "failed": 0,
                 "no_bars_today": 0, "by_family": {}}


def _lane(monkeypatch):
    v = [1000.0]
    monkeypatch.setattr(clk, "monotonic", lambda: v[0])
    monkeypatch.setattr(my_strategies, "load", lambda *a, **k: SETTINGS)
    monkeypatch.setattr(my_strategies, "scan", _scan)
    service = _Service(v)
    tokens = {s: 1000 + i for i, s in enumerate(STOCKS)}
    contracts = {s: [SimpleNamespace(expiry=date(2026, 11, 24))] for s in STOCKS}
    return live.LiveLane(service), service, tokens, contracts, v


async def _drain() -> None:
    """Every task the reader left running (its background reads) finishes before the next close."""
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if pending:
        await asyncio.gather(*pending)


def test_a_stock_setup_is_judged_at_its_own_close_from_the_first_candle(monkeypatch):
    lane, service, tokens, contracts, v = _lane(monkeypatch)

    async def morning():
        seen = {}
        at = _at(9, 16)
        while at <= _at(10, 0):
            service.now = at
            got = await lane.signals(at, tokens, contracts)
            for s in got:
                seen.setdefault(s["symbol"], {})[s["trigger_bar"]["ts_open"]] = at
            await _drain()
            v[0] += 60.0
            at += timedelta(minutes=1)
        return seen
    seen = asyncio.run(morning())
    for candle_open, close in ((_at(9, 15, 0), _at(9, 30)), (_at(9, 45, 0), _at(10, 0))):
        # the old reader: S199's 10:00 candle was never judged in its window (0 of 200 symbols were judgeable)
        late = [s for s in STOCKS if seen.get(s, {}).get(candle_open.isoformat()) != close]
        assert late == [], f"{len(late)} stocks not judged at the {close:%H:%M} close, e.g. {late[:3]}"
    state = service.state["option_lane_my_strategies"]
    assert state["loading"] == 0 and state["judged_for_candle"] == len(STOCKS)
    assert state["words"].startswith("Scanned at 10:00:05: 200 setups judged for the 10:00 candle")


def test_a_stock_whose_last_minute_is_not_closed_yet_is_judged_at_the_next_close_not_the_next_candle(monkeypatch):
    """Review lead 17 Nov: a quiet stock's last minute may not be closed by the stream 2 s after the close; the read
    comes back without it. The series is behind, so the next close of the same window reads it again."""
    lane, service, tokens, contracts, v = _lane(monkeypatch)
    quiet = tokens["S150"]
    service.quiet[quiet] = _at(10, 0, 0)

    async def morning():
        got_at = {}
        at = _at(9, 16)
        while at <= _at(10, 3):
            service.now = at
            for s in await lane.signals(at, tokens, contracts):
                if s["symbol"] == "S150":
                    got_at[s["trigger_bar"]["ts_open"]] = at
            await _drain()
            v[0] += 60.0
            at += timedelta(minutes=1)
        return got_at
    got_at = asyncio.run(morning())
    assert got_at[_at(9, 45, 0).isoformat()] == _at(10, 1)   # one close later, inside the window (lane: not MISSED)


def test_before_any_scan_the_state_says_not_scanned_yet_never_judged_0(monkeypatch):
    lane, service, tokens, contracts, _v = _lane(monkeypatch)
    service.now = _at(9, 16)
    asyncio.run(lane.signals(_at(9, 16), tokens, contracts))
    state = service.state["option_lane_my_strategies"]
    assert state["judged"] is None and state["words"].startswith("Not scanned yet since 09:16")


def test_setups_arriving_late_are_said_in_one_plain_warning_with_their_cause(monkeypatch, caplog):
    assert mine_read.hard_seconds(load_params()) == float(load_params()["option_lane"]["hard_delay_s"])
    service = SimpleNamespace(clock=lambda: _at(10, 17, 22), state={})
    reader = mine_read.MineReads(service)
    reader.warm = {(DAY, 1): _at(10, 1, 0), (DAY, 2): _at(9, 20, 0)}   # 1 warmed after the 10:00 candle closed
    signals = [{"symbol": "AAA", "token": 1, "trigger_bar": {"tf": "15m", "ts_open": _at(9, 45, 0).isoformat()}},
               {"symbol": "BBB", "token": 2, "trigger_bar": {"tf": "15m", "ts_open": _at(9, 45, 0).isoformat()}},
               {"symbol": "CCC", "token": 3, "trigger_bar": {"tf": "15m", "ts_open": _at(10, 2, 10).isoformat()}}]
    with caplog.at_level(logging.WARNING, logger=mine_read.__name__):
        reader._late(signals, DAY, load_params(), set())
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["2 stock setups arrived 17 min after their candle: 1 were still loading their earlier sessions "
                     "when the candle closed; 1 had their minute bars come in late"]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=mine_read.__name__):
        reader._late(signals[2:], DAY, load_params(), set())   # 12 s after its candle: inside the bound
    assert caplog.records == []
