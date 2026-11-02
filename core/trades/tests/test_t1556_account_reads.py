"""T-1556 (owner 24 Oct 2026): event-driven account reads. Kite order updates (the live-signals passthrough, faked here)
read positions / GTTs / fills at once; while the update stream is healthy the routine reads drop to reconcile intervals;
an unhealthy stream, a failed read or a position without a fresh live tick brings back today's 3 s cadence. The switch
`tracker.account_reads` defaults to poll (today). A simulated session (fake Kite + fake order updates) shows the reads
saved and that a stop alert is never later than today. Never a Kite call: everything is a mocked transport."""
from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import httpx
import shared.session
import pytest

from trades import account_reads
from trades.account_reads import AccountReadSchedule, AccountReadsConfig, OrderUpdateFeed
from trades.live_ticks import TickFeed
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

try:
    from .test_personal_trades import Upstream
except ImportError:                                                             # pragma: no cover
    from test_personal_trades import Upstream

UTC = timezone.utc
START = datetime(2026, 10, 5, 9, 15, tzinfo=IST)   # a trading day of the committed calendar
EVENTS = replace(AccountReadsConfig(), mode="events", source="test")
POLL = AccountReadsConfig()
SERVER_PATHS = ("/broker/kite/positions", "/broker/kite/gtts", "/broker/kite/trade-journal")


# ── the fake account (server routes) and a fake Kite cost model ──────────────────────────────────────────────────

@dataclass
class Trade:
    k: int
    opened: float          # seconds after START
    stop_cross: float      # the premium goes through the stop (42.0) at this second
    exit: float            # the owner's exit fill
    # the contract's ticks on the stream: every second; 45 s (the stream silently drops its ticks while the REST price
    # moves); None = the tick stream is down (REST is the only price)
    tick_every: float | None = 1.0

    @property
    def token(self) -> int:
        return 100 + self.k

    @property
    def symbol(self) -> str:
        return f"SIM{self.k}26OCT2140PE"

    def price(self, t: float) -> float:
        return 41.5 if t >= self.stop_cross else 52.0


class SimUpstream(Upstream):
    """Upstream (levels 42 / 60, inbox) plus a day of trades on the server's account routes. Counts route reads and
    the Kite calls they would make with the server's own caches (positions and GTTs: none; trade journal: 15 s capture
    cache, 1 s for 30 s after a positions change, profile + trades per capture, + the order book when there are fills)."""

    def __init__(self, trades: list[Trade]):
        super().__init__()
        self.trades, self.t = trades, 0.0
        self.kite = {"positions": 0, "gtts": 0, "journal": 0}
        self._capture_at: float | None = None
        self._changed_until = -1.0
        self._sig = None

    def row(self, tr: Trade) -> dict:
        held = tr.opened <= self.t < tr.exit
        closed = self.t >= tr.exit
        return {"tradingsymbol": tr.symbol, "exchange": "NFO", "instrument_token": tr.token, "product": "NRML",
                "quantity": 700 if held else 0, "overnight_quantity": 0, "average_price": 51.0 if held else 0,
                "last_price": tr.price(self.t), "buy_quantity": 700, "sell_quantity": 700 if closed else 0,
                "pnl": None, "kind": "OPTION", "underlying": "APLAPOLLO", "expiry": "2026-10-27", "strike": 2140.0,
                "option_type": "PE", "lot_size": 350, "lots": 2 if held else 0, "buy_price": 51.0,
                "sell_price": 41.5 if closed else None, "realised": -6650.0 if closed else None}

    def fills_now(self) -> list[dict]:
        out = []
        for tr in self.trades:
            if self.t >= tr.opened:
                out.append(self._fill("BUY", 51.0, START + timedelta(seconds=tr.opened), f"{tr.k}01", tr.symbol))
            if self.t >= tr.exit:
                out.append(self._fill("SELL", 41.5, START + timedelta(seconds=tr.exit), f"{tr.k}02", tr.symbol))
        return out

    @staticmethod
    def _fill(side, price, at, trade_id, symbol):
        return {"trade_id": trade_id, "order_id": trade_id, "symbol": symbol, "exchange": "NFO", "product": "NRML",
                "side": side, "quantity": 700, "price": price, "at": at.astimezone(UTC).isoformat()}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.clock = START + timedelta(seconds=self.t)   # the signal engine's quote time (Upstream /indicators)
        if path not in SERVER_PATHS:
            return super().handler(request)
        self.calls.append((request.method, path, None))
        assert request.method == "GET"
        as_of = (START + timedelta(seconds=self.t)).astimezone(UTC).isoformat()
        if path == "/broker/kite/positions":
            self.kite["positions"] += 1
            net = [self.row(tr) for tr in self.trades if self.t >= tr.opened]
            sig = tuple((r["tradingsymbol"], r["quantity"], r["sell_quantity"]) for r in net)
            if self._sig is not None and sig != self._sig:
                self._changed_until = self.t + 30          # trade_journal.mark_changed
            self._sig = sig
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of,
                                             "open": [r for r in net if r["quantity"]], "net": net, "day": []})
        if path == "/broker/kite/gtts":
            self.kite["gtts"] += 1
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of, "items": []})
        cache = 1 if self.t < self._changed_until else 15
        if self._capture_at is None or self.t - self._capture_at >= cache:
            fills = self.fills_now()
            self.kite["journal"] += 2 + (1 if fills else 0)
            self._capture_at, self._capture = self.t, fills
        return httpx.Response(200, json={"status": "AVAILABLE", "items": self._capture})


class Clock:
    def __init__(self):
        self.t = 0.0

    def mono(self) -> float:
        return self.t

    def now(self) -> datetime:
        return START + timedelta(seconds=self.t)


def build(tmp_path, cfg: AccountReadsConfig, trades: list[Trade], name: str = "t"):
    repo = TradeRepository(tmp_path / f"{name}.sqlite3")
    repo.initialize()
    upstream, clock = SimUpstream(trades), Clock()
    pcfg = PersonalConfig()
    pcfg.inbox_path, pcfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    tracker = PersonalTracker(repo, pcfg, transport=httpx.MockTransport(upstream.handler), reads_cfg=cfg)
    tracker.reads = AccountReadSchedule(cfg, clock=clock.mono)
    tracker.feed = TickFeed("http://127.0.0.1:8005")
    tracker.feed.set_tokens({tr.token for tr in trades})
    tracker.feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}})
    if any(tr.tick_every is None for tr in trades):
        tracker.feed._mark("down", error="ConnectError")
    tracker.order_feed = OrderUpdateFeed("http://127.0.0.1:8005", cfg, clock=clock.mono)
    return tracker, upstream, clock


ENGINE = {"seq": 0}   # the fake live-signals passthrough's update counter (GET /orders/stream body, T-1552 item 5)


def _ws(connected: bool) -> dict:
    return {"state": "connected" if connected else "disconnected", "connected": connected}


def heartbeat(connected: bool = True) -> dict:
    return {"seq": ENGINE["seq"], "first_seq": 1, "missed": False, "updates": [], "ws": _ws(connected),
            "source": "KITE_WEBSOCKET_ORDER_UPDATE"}


def order_update(tr: Trade, status: str, filled: int) -> dict:
    ENGINE["seq"] += 1
    order = {"order_id": f"{tr.k}{'01' if filled and status == 'COMPLETE' else '00'}", "status": status,
             "filled_quantity": filled, "tradingsymbol": tr.symbol}
    return {**heartbeat(), "updates": [{"seq": ENGINE["seq"], "received_at": "2026-10-05T04:00:00+00:00",
                                         "order": order}]}


@dataclass
class SimResult:
    reads: dict
    kite: dict
    passes: int
    stop_latency: dict = field(default_factory=dict)       # trade k -> seconds from the stop crossing to STOP_HIT sent
    fill_seen_after: dict = field(default_factory=dict)    # trade k -> seconds from the entry fill to tracking it
    max_positions_gap: float = 0.0                          # longest time between two positions reads in session


async def _simulate(tracker, upstream, clock, trades, seconds, outage=(), update_delay=0.5, missed=(),
                    every_second=False):
    """1 s steps: stream ticks (each held contract at its trade frequency), order-update heartbeats every 5 s (none in
    an outage), the owner's order updates `update_delay` after each fill (none for the trades in `missed`), and the
    Tracker's worker: a pass every 3 s, or at once after an update (never < 2 s after the last positions read).
    T-2310: the clock jumps straight to the next 1 s step at which any of these can happen (`next_step`); every step it
    skips would have done nothing, so the reads, passes and latencies are the same as walking every second."""
    passes, next_pass, last_pos, gap = 0, 0.0, None, 0.0
    sent = set()
    by_symbol = {tr.symbol: tr for tr in trades}
    seen_open: dict = {}
    alerted: dict = {}

    def observe(t: float) -> None:
        for e in upstream.inbox:
            tr = by_symbol.get(e.get("tradingsymbol") or "")
            if tr is not None and e.get("event_type") == "STOP_HIT" and tr.k not in alerted:
                alerted[tr.k] = t - tr.stop_cross
        for tr in trades:
            if tr.k not in seen_open and tr.token in tracker.open_tokens():
                seen_open[tr.k] = t - tr.opened
    end = int(seconds)

    def next_step(step: int) -> int:
        """The first 1 s step after `step` at which the loop below does anything (a heartbeat, an order update, a tick,
        a due pass, a pending wake), capped at the last step. Any doubt (a fractional tick grid) is the next step."""
        if every_second or tracker._account_wake.is_set():
            return step + 1
        cands = [end, step + 5 - step % 5, math.ceil(next_pass)]
        for tr in trades:
            for at, tag in ((tr.opened, "open"), (tr.exit, "exit")):
                if (tr.k, tag) not in sent:
                    cands.append(math.ceil(at + update_delay))
            if tr.tick_every is not None and step + 1 < tr.exit:
                if not (float(tr.opened).is_integer() and float(tr.tick_every).is_integer()):
                    return step + 1
                first = max(step + 1, math.ceil(tr.opened))
                k = math.ceil((first - tr.opened) / tr.tick_every)
                cands.append(int(tr.opened + k * tr.tick_every))
        return max(step + 1, min(cands))

    step = 0
    while step <= end:
        t = float(step)
        clock.t = upstream.t = t
        now = clock.now()
        down = any(a <= t < b for a, b in outage)
        if not down and step % 5 == 0:
            tracker.order_feed.apply(heartbeat())
        for tr in trades:
            for at, status, filled, tag in ((tr.opened, "COMPLETE", 700, "open"), (tr.exit, "COMPLETE", 700, "exit")):
                if (tr.k, tag) not in sent and t >= at + update_delay:
                    sent.add((tr.k, tag))
                    if not down and tr.k not in missed:
                        await tracker.note_order_updates(tracker.order_feed.apply(order_update(tr, status, filled)))
            if tr.tick_every is not None and tr.opened <= t < tr.exit and (t - tr.opened) % tr.tick_every == 0:
                fresh = tracker.feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {
                    str(tr.token): {"ltp": tr.price(t), "exchange_ts": now.astimezone(UTC).isoformat(),
                                    "recv_ts": now.astimezone(UTC).isoformat(), "recv_epoch": t}}})
                await tracker.on_ticks(fresh, now=now)
                observe(t)
        woken = tracker._account_wake.is_set() and (last_pos is None or t - last_pos >= 2)
        if t >= next_pass or woken:
            tracker._account_wake.clear()
            before = upstream.count("/broker/kite/positions")
            await tracker.session_pass(now)
            if upstream.count("/broker/kite/positions") > before:
                gap = max(gap, t - last_pos) if last_pos is not None else gap
                last_pos = t
            passes += 1
            next_pass = t + 3
            observe(t)
        step = next_step(step)
    result = SimResult(reads={p.rsplit("/", 1)[-1]: upstream.count(p) for p in SERVER_PATHS}, kite=dict(upstream.kite),
                       passes=passes, max_positions_gap=gap)
    result.stop_latency, result.fill_seen_after = alerted, seen_open
    return result


def simulate(tmp_path, cfg, trades, seconds, name="t", **kw) -> SimResult:
    tracker, upstream, clock = build(tmp_path, cfg, trades, name)
    # T-2310: one simulated session reads one schedule (as a batch replay pins it, T-971): no stat of the schedule
    # files on each of the ~14 schedule reads per pass (91 s for this file from /mnt/d, most of it in posix.stat)
    shared.session.pin()
    try:
        return asyncio.run(_simulate(tracker, upstream, clock, trades, seconds, **kw))
    finally:
        shared.session.unpin()


def account_reads_of(result: SimResult) -> int:
    return sum(result.kite.values())


def test_event_stepping_matches_walking_every_second(tmp_path):
    """T-2310: jumping to the next event step gives exactly the reads, passes, gaps and latencies of the 1 s walk
    (an outage, a missed update, a slow tick stream and a REST-only contract included)."""
    trades = [Trade(1, opened=10, stop_cross=160, exit=250, tick_every=45.0),
              Trade(2, opened=31, stop_cross=200, exit=290, tick_every=None),
              Trade(3, opened=62, stop_cross=150, exit=280)]
    for cfg in (EVENTS, POLL):
        kw = dict(outage=((100, 170),), missed=(2,))
        fast = simulate(tmp_path, cfg, trades, 320, f"fast-{cfg.mode}", **kw)
        walk = simulate(tmp_path, cfg, trades, 320, f"walk-{cfg.mode}", every_second=True, **kw)
        assert fast == walk


# ── the switch ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_switch_default_is_poll_and_poll_reads_everything_every_pass(tmp_path, monkeypatch):
    monkeypatch.delenv("TRACKER_ACCOUNT_READS", raising=False)
    cfg = account_reads.load_config()
    assert cfg.mode == "poll" and cfg.source == "config/tracker.yaml"
    repo = TradeRepository(tmp_path / "d.sqlite3")
    assert PersonalTracker(repo, PersonalConfig()).reads_cfg.mode == "poll"   # what the service starts with
    trades = [Trade(1, opened=30, stop_cross=10_000, exit=10_000)]
    result = simulate(tmp_path, cfg, trades, 60)
    assert result.reads == {"positions": 21, "gtts": 21, "trade-journal": 21}   # one of each per 3 s pass, as today


def test_switch_env_override_and_unknown_mode_fall_back_to_poll(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_ACCOUNT_READS", "events")
    assert account_reads.load_config().mode == "events"
    monkeypatch.setenv("TRACKER_ACCOUNT_READS", "sometimes")
    assert account_reads.load_config().mode == "poll"
    monkeypatch.delenv("TRACKER_ACCOUNT_READS")
    assert account_reads.load_config(tmp_path / "missing.yaml").mode == "poll"   # unreadable file: today's design
    bad = tmp_path / "t.yaml"
    bad.write_text("tracker: {account_reads: events, events: {positions_reconcile_seconds: 90}}\n", encoding="utf-8")
    assert account_reads.load_config(bad, quote_max_age_seconds=30).positions_reconcile_seconds == 20   # capped


def test_t2318_execution_config_uses_one_mtime_check_per_read_and_parses_once(tmp_path, monkeypatch):
    from config_cache import clear, _stats
    from trades import order_history

    clear()
    config = tmp_path / "risk.yaml"
    config.write_text("option_quality:\n  min_option_volume: 2.5\n", encoding="utf-8")
    stat_checks = []
    reads = []
    real_stats = _stats
    real_read_text = type(config).read_text

    def count_stats(paths):
        stat_checks.append(tuple(paths))
        return real_stats(paths)

    def count_read_text(path, *args, **kwargs):
        if path == config:
            reads.append(path)
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr("config_cache._stats", count_stats)
    monkeypatch.setattr(type(config), "read_text", count_read_text)
    assert order_history.thin_lots_limit(config) == 2.5
    assert order_history.thin_lots_limit(config) == 2.5
    assert len(stat_checks) == 2 and all(paths == (config,) for paths in stat_checks)
    assert reads == [config]  # one YAML read across repeated reads of the same version

    config.write_text("option_quality:\n  min_option_volume: 12.5\n", encoding="utf-8")
    assert order_history.thin_lots_limit(config) == 12.5
    assert len(stat_checks) == 3 and reads == [config, config]


# ── order updates, cadence, health ───────────────────────────────────────────────────────────────────────────────

def test_order_update_triggers_an_immediate_read_of_positions_gtts_and_fills(tmp_path):
    trades = [Trade(1, opened=0, stop_cross=10_000, exit=10_000)]
    tracker, upstream, clock = build(tmp_path, EVENTS, trades)

    async def scenario():
        tracker.order_feed.apply(heartbeat())
        await tracker.session_pass(clock.now())                      # first pass reads everything (+ connect burst)
        settled = None
        for t in (3.0, 6.0, 9.0, 12.0, 15.0, 18.0, 21.0, 24.0):     # after the burst: healthy, fresh ticks
            if t == 18.0:
                settled = {p: upstream.count(p) for p in SERVER_PATHS}
            clock.t = upstream.t = t
            tracker.order_feed.apply(heartbeat())
            tracker.feed.apply({"ws": {"connected": True}, "ticks": {"101": {
                "ltp": 52.0, "exchange_ts": clock.now().astimezone(UTC).isoformat(),
                "recv_ts": clock.now().astimezone(UTC).isoformat(), "recv_epoch": t}}})
            await tracker.session_pass(clock.now())
        quiet = {p: upstream.count(p) for p in SERVER_PATHS}
        assert quiet == settled                                      # 18-24 s: no account read at all
        clock.t = upstream.t = 25.0
        await tracker.note_order_updates(tracker.order_feed.apply(order_update(trades[0], "COMPLETE", 700)))
        assert tracker._account_wake.is_set()                       # the worker wakes now, not at its next pass
        await tracker.session_pass(clock.now())
        return quiet

    quiet = asyncio.run(scenario())
    assert {p: upstream.count(p) for p in SERVER_PATHS} == {p: quiet[p] + 1 for p in SERVER_PATHS}


def test_worker_wait_is_cut_short_by_an_order_update(tmp_path):
    tracker, _, _ = build(tmp_path, EVENTS, [])

    async def scenario():
        loop = asyncio.get_running_loop()
        started = loop.time()
        waiter = asyncio.create_task(tracker._wait_next())
        await asyncio.sleep(0.05)
        await tracker.note_order_updates([{"fill": True, "status": "COMPLETE"}])
        await asyncio.wait_for(waiter, timeout=1.0)
        return loop.time() - started

    assert asyncio.run(scenario()) < 1.0                              # not the 3 s pass length


def test_order_recorder_reads_the_book_on_an_update(tmp_path, monkeypatch):
    from trades import order_history
    monkeypatch.setattr(order_history, "WAKE_MIN_SECONDS", 0.0)
    recorder = order_history.OrderRecorder(TradeRepository(tmp_path / "o.sqlite3"), PersonalConfig())
    polls = []

    async def poll_once():
        polls.append(1)
        if len(polls) == 1:
            recorder.wake()                                          # an order update right after the first read
        else:
            raise asyncio.CancelledError                             # stop the worker at the second read

    recorder.poll_once = poll_once

    async def scenario():
        await asyncio.wait_for(recorder.worker(), timeout=2.0)       # poll_seconds is 120: only the wake gets here

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scenario())
    assert len(polls) == 2


def test_healthy_stream_lowers_the_cadence(tmp_path):
    trades = [Trade(1, opened=0, stop_cross=10_000, exit=10_000)]
    poll = simulate(tmp_path, POLL, trades, 600, "poll")
    events = simulate(tmp_path, EVENTS, trades, 600, "events")
    assert poll.reads["positions"] == 201
    # reconcile: positions every 20 s, GTTs every 60 s, the journal every 5 min (+ the opening burst of 15 s)
    assert 30 <= events.reads["positions"] <= 40 and 10 <= events.reads["gtts"] <= 17
    assert events.reads["trade-journal"] <= 9
    assert events.max_positions_gap <= 21


def test_unhealthy_stream_restores_the_3_second_cadence(tmp_path):
    trades = [Trade(1, opened=0, stop_cross=10_000, exit=10_000)]
    # heartbeats stop from 100 s to 400 s: after 15 s of silence every read is back on every 3 s pass
    result = simulate(tmp_path, EVENTS, trades, 600, "outage", outage=((100, 400),))
    quiet = simulate(tmp_path, EVENTS, trades, 600, "quiet")
    assert result.reads["positions"] - quiet.reads["positions"] >= 85      # ~95 extra 3 s reads in the 285 s outage
    assert result.reads["gtts"] - quiet.reads["gtts"] >= 85

    sched = AccountReadSchedule(EVENTS, clock=lambda: 0.0)
    assert sched.due(stream_healthy=False, prices_need_rest=False) == account_reads.ALL_READS
    feed = OrderUpdateFeed("http://x", EVENTS, clock=lambda: 0.0)
    feed.apply(heartbeat(connected=False))                                  # passthrough up, Kite socket down
    assert not feed.healthy()
    feed.apply(heartbeat())
    assert feed.healthy() and not feed.healthy(now=EVENTS.stream_silence_seconds + 0.1)   # silent beyond the limit


def test_feed_reads_the_passthrough_contract_cursor_missed_and_restart():
    """GET /orders/stream (T-1552 item 5): updates once each, after= the cursor on reconnect, `missed` and an engine
    restart (seq below the cursor) count as a fill (read everything)."""
    bodies = [{"seq": 7, "first_seq": 1, "missed": False, "updates": [], "ws": _ws(True)},
              {"seq": 8, "first_seq": 1, "missed": False, "ws": _ws(True), "updates": [
                  {"seq": 8, "received_at": "x", "order": {"order_id": "1", "status": "OPEN", "filled_quantity": 0}}]},
              {"seq": 9, "first_seq": 1, "missed": False, "ws": _ws(True), "updates": [
                  {"seq": 8, "received_at": "x", "order": {"order_id": "1", "status": "OPEN", "filled_quantity": 0}},
                  {"seq": 9, "received_at": "x", "order": {"order_id": "1", "status": "OPEN", "filled_quantity": 350}}]}]
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(dict(request.url.params))
        text = "".join(f"data: {json.dumps(b)}\n\n" for b in bodies)
        return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})

    feed = OrderUpdateFeed("http://127.0.0.1:8005", EVENTS, transport=httpx.MockTransport(handler))
    seen = []

    async def collect(updates):
        seen.extend(updates)

    with pytest.raises(RuntimeError):
        asyncio.run(feed._read(collect))
    assert asked[0]["after"] == "0" and feed.cursor == 9
    assert seen == [{"fill": False, "status": "OPEN"}, {"fill": True, "status": "OPEN"}]   # seq 8 once; 9 partial fill
    with pytest.raises(RuntimeError):
        asyncio.run(feed._read(collect))
    assert asked[1]["after"] == "9"                                     # reconnect resumes after the cursor
    assert feed.apply({"seq": 9, "missed": True, "updates": [], "ws": _ws(True)}) == [{"fill": True, "status": "MISSED"}]
    assert feed.apply({"seq": 2, "missed": False, "updates": [], "ws": _ws(True)}) == [
        {"fill": True, "status": "ENGINE_RESTARTED"}]
    assert feed.cursor == 2


def test_failed_read_and_untick_position_keep_today_cadence():
    clock = Clock()
    sched = AccountReadSchedule(EVENTS, clock=clock.mono)
    assert sched.due(True, False) == account_reads.ALL_READS              # first pass + (re)connect burst
    for kind in account_reads.ALL_READS:
        sched.note_read(kind, True)
    clock.t = 16.0
    assert sched.due(True, False) == frozenset()                          # healthy, ticks fresh: no account read
    assert sched.due(True, True) == {account_reads.POSITIONS}             # a position on the REST price: every pass
    sched.note_read(account_reads.POSITIONS, False)
    clock.t = 19.0
    assert sched.due(True, False) == account_reads.ALL_READS              # failed read: every read every pass
    sched.note_read(account_reads.POSITIONS, True)
    clock.t = 22.0
    sched.note_event(fill=False)
    assert sched.due(True, False) == {account_reads.POSITIONS, account_reads.GTTS}   # no fill: no journal read
    sched.note_event(fill=True)
    assert sched.due(True, False) == account_reads.ALL_READS


def test_a_position_change_no_update_announced_rereads_everything(tmp_path):
    trades = [Trade(1, opened=30, stop_cross=10_000, exit=200)]
    result = simulate(tmp_path, EVENTS, trades, 300, "missed", missed=(1,))
    assert 1 in result.fill_seen_after and result.fill_seen_after[1] <= 21   # seen by the next reconcile read
    tracker_view = result
    assert tracker_view.reads["trade-journal"] >= 3                       # positions change -> fills re-read


# ── stop alerts never later than today ───────────────────────────────────────────────────────────────────────────

def phased_trades(tick_every: float) -> list[Trade]:
    """Six trades whose entries and stop crossings fall on every phase of the 3 s pass (worst case included)."""
    return [Trade(k, opened=10 + 300 * k + k % 3, stop_cross=160 + 300 * k + (k * 2) % 3, exit=250 + 300 * k,
                  tick_every=tick_every) for k in range(6)]


@pytest.mark.parametrize("tick_every", [1.0, 45.0, None])
def test_stop_alert_latency_is_not_worse_than_poll(tmp_path, tick_every):
    trades = phased_trades(tick_every)
    poll = simulate(tmp_path, POLL, trades, 1900, "p")
    events = simulate(tmp_path, EVENTS, trades, 1900, "e")
    assert set(poll.stop_latency) == set(events.stop_latency) == set(range(6))
    # worst case over every phase: the alert is never later than today's design, the fill never seen later
    # today's worst case is one 3 s pass (2 s at the simulation's 1 s steps); which phase each mode hits is chance
    assert max(events.stop_latency.values()) <= max(max(poll.stop_latency.values()), 2.0)
    assert sum(events.stop_latency.values()) <= sum(poll.stop_latency.values()) + len(trades)   # phase jitter only
    if tick_every == 1.0:
        assert max(events.stop_latency.values()) == 0      # on the tick, both modes
    if tick_every is None:
        assert max(events.stop_latency.values()) <= 3      # REST only: every 3 s pass, as today
    assert max(events.fill_seen_after.values()) <= max(poll.fill_seen_after.values())
    assert account_reads_of(events) < account_reads_of(poll)


def test_underlying_invalidation_is_checked_every_pass_without_an_account_read(tmp_path):
    trades = [Trade(1, opened=0, stop_cross=10_000, exit=10_000)]
    tracker, upstream, clock = build(tmp_path, EVENTS, trades)

    async def scenario():
        upstream.underlying = {"ltp": 2160.0, "atr": {"5m": 10.0}}
        tracker.order_feed.apply(heartbeat())
        await tracker.session_pass(clock.now())
        for t in (3.0, 6.0, 9.0, 12.0, 15.0, 18.0):                  # within the burst and after it
            clock.t = upstream.t = t
            tracker.order_feed.apply(heartbeat())
            tracker.feed.apply({"ws": {"connected": True}, "ticks": {"101": {
                "ltp": 52.0, "exchange_ts": clock.now().astimezone(UTC).isoformat(),
                "recv_ts": clock.now().astimezone(UTC).isoformat(), "recv_epoch": t}}})
            await tracker.session_pass(clock.now())
        before = upstream.count("/broker/kite/positions")
        clock.t = upstream.t = 21.0
        upstream.underlying = {"ltp": 2180.0, "atr": {"5m": 10.0},   # through the invalidation 2178 (long PE)
                               "close": {"5m": 2179.0},             # T-2005: on a closed 5m bar
                               # T-2663: that bar ended now (after the open at t=0), so it may break the invalidation
                               "bar_at": {"5m": (clock.now() - timedelta(minutes=5)).isoformat()}}
        tracker.feed.apply({"ws": {"connected": True}, "ticks": {"101": {
            "ltp": 52.0, "exchange_ts": clock.now().astimezone(UTC).isoformat(),
            "recv_ts": clock.now().astimezone(UTC).isoformat(), "recv_epoch": 21.0}}})
        tracker.order_feed.apply(heartbeat())
        await tracker.session_pass(clock.now())
        return before

    before = asyncio.run(scenario())
    assert upstream.count("/broker/kite/positions") == before            # no account read on this pass ...
    hits = [e for e in upstream.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hits) == 1 and "invalidation" in hits[0]["message"]       # ... and the stop still fired at once
