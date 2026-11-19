"""The scanner's Next up shortlist (owner 12 Nov 2026: "the scanner shortlist line on the Desk: build a new one if the old
one is gone, and make it more efficient and productive"). The old per-minute stage-1 scanner went with the old option
alert path (T-3266); this one is light:

* Scope and timing: the F&O stocks (an option root with a contract listed today) on CLOSED 5-minute candles, read from
  the collector's own 1-minute bars (``GET /bars/{token}``, ideas.bar_source.EngineBars: no Kite call at all; a token
  the collector does not hold is simply not scanned). It runs once per 5-minute close as its own task (the ideas worker
  starts it beside the options lane), and every computation runs on a worker thread, never on the event loop.
* Incremental: each name keeps a tape (the next minute to ask for, the minutes of the bucket still forming, today's
  closed candles). A close asks only for the minutes since the last one held, resamples only those (the one resampler,
  shared.contracts.engine_bars), and re-reads a name's indicators only when it gained a closed candle. ``work`` counts
  it: reads, minutes, candles, readings, ranked.
* The shortlist ranks the names most likely to give a qualified lane alert next. Per side (CE above its level, PE
  below): how near the watch level is (the evening list's level for that stock and side, else the previous day's high /
  low), the momentum of the last candles, the volume surge, ADX with the DI on the side (the lane qualification's own
  reading, option_lane.qualify.trend_strength), the fit with NIFTY's regime (the lane's own classifier on the NIFTY
  5-minute bars the service already holds; nothing is read for it) and the strength against the stock's sector
  (industry from the official NIFTY Total Market list). A side whose level a candle already closed beyond earlier today
  is done (the lane fires on the first such candle); a level further than MAX_LEVEL_PCT is not near.
* Desk: one compact line, the shortlist with the scanner's own count of scanned names and its age (desk_view).
  It never alerts by itself. With ``option_lane.scanner_feed`` (experimental, off by default) a shortlisted stock's
  level becomes a lane row (``lane_rows``), judged exactly as a watch-list row; off, the lane is the baseline as before.
* T-3704 (owner 16 Nov 2026, option_lane.shock, EXPERIMENTAL): the same pass judges every scanned name's new candle for
  a shock (option_lane/shock.detect: range and volume expansion through a level, against NIFTY) and keeps the session's
  shocks (``shock_rows``) for the lane, which decides them like a list row. Nothing more is read for it: the candles are
  the ones above, the baseline the service's held 5-minute candles, the levels the stored day candles read once a day.

Every weight and threshold below is UNCALIBRATED (settings registry code_constants): it orders a display list only and
never decides, sizes or approves anything. Decision support only: MarketMind places no order.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import shared.session
from ideas import clock as clk
from ideas.clock import IST
from ideas.ideas.index_targets import NIFTY
from ideas.ideas.option_lane import qualify, shock, watch
from ideas.ideas.option_lane.fire import listed_roots
from shared.contracts import engine_bars
from shared.contracts.kite_names import INDEX_DAILY_KEYS, INDEX_SPOT_NAMES

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

CANDLE_MINUTES = 5          # the scanner's candle: the lane's pick candle (option_lane.pick_candle_minutes)
SIDE_SIGN = {"CE": 1, "PE": -1}
# the score: weights of the six components (each 0..1), UNCALIBRATED (ordering only)
WEIGHTS = {"level": 0.30, "momentum": 0.15, "volume": 0.15, "trend": 0.15, "regime": 0.10, "sector": 0.15}
MAX_LEVEL_PCT = 3.0         # a level further than this % from the last close is not near: the side is not listed
MOMENTUM_CANDLES = 3        # momentum = the close against the close this many candles back
MOMENTUM_FULL_PCT = 1.0     # a move of this % on the side scores full
VOLUME_BASE_MIN = 3         # the volume surge needs at least this many earlier candles today as its base
VOLUME_FULL_X = 3.0         # the last candle at this multiple of today's average candle scores full
ADX_PERIOD = 14             # the lane qualification's ADX period (option_lane.qualification.adx_period)
ADX_FULL = 40.0             # ADX at this, with the DI on the side, scores full
RS_FULL_PCT = 2.0           # this % stronger (CE) / weaker (PE) than the sector scores full
MIN_SECTOR_PEERS = 3        # fewer scanned peers: the stock is measured against NIFTY instead
# NIFTY's regime (the lane's words) against the side: the lane alerts nothing in a downtrend or an unknown regime
REGIME_FIT = {"uptrend": {"CE": 1.0, "PE": 0.25}, "sideways": {"CE": 0.5, "PE": 0.5}}
TOP_N = 20                  # names kept on the shortlist (and offered to the lane when scanner_feed is on)
# technical bounds, no trading value
SEED_CANDLES = 40           # earlier sessions' 5-minute candles the service already holds, to warm ADX at the open
READ_CONCURRENCY = 8        # collector reads in flight at once
READ_BUDGET_S = 20.0        # a close's reads stop here; a name not read is read first at the next close
SETTLE = timedelta(minutes=1)   # a close is scanned until this long after the F&O close


@dataclass
class Tape:
    """One name's incremental state for the session."""
    since: datetime                                 # the next minute to ask the collector for
    seed: tuple = ()                                # earlier sessions' closed 5-minute candles (o, h, l, c, v)
    pending: dict = field(default_factory=dict)     # minute open -> minute candle of a bucket still forming
    candles: list = field(default_factory=list)     # today's closed 5-minute candles (engine_bars.Bucket, no rows)
    base: tuple = ()                                # T-3704: (range, volume) of earlier sessions' 5-minute candles


@dataclass(frozen=True)
class Reading:
    """A name's facts at its newest closed candle (re-read only when a candle closes)."""
    close: float
    at: datetime                       # the newest candle's close
    change_pct: float | None           # against the previous close
    momentum_pct: float | None
    volume_x: float | None
    adx: float | None
    plus_di: float | None
    minus_di: float | None
    prior_high_close: float | None     # the highest / lowest close of today's EARLIER candles: a level already crossed
    prior_low_close: float | None


@dataclass(frozen=True)
class Pick:
    symbol: str
    side: str
    level: float
    level_kind: str                    # "list" (the evening list's level) | "previous day"
    distance_pct: float                # % still to go to the level (0 = the last candle closed beyond it)
    score: float
    parts: dict
    reasons: tuple


@dataclass(frozen=True)
class Day:
    """Read once per session: the universe and each name's previous session."""
    session: date
    names: dict          # symbol -> token (F&O stocks with a previous session)
    prev: dict           # symbol -> (high, low, close)
    sector: dict         # symbol -> industry
    nifty_close: float | None
    n_day: dict = field(default_factory=dict)   # T-3704: symbol -> (high, low) of the last option_lane.shock n_day sessions
    shock: dict | None = None                   # T-3704: option_lane.shock settings of the session (None: off)


def _clamp(value: float | None) -> float:
    return 0.0 if value is None else max(0.0, min(1.0, value))


def _pct(now: float, base: float | None) -> float | None:
    return None if base is None or base <= 0 else (now - base) / base * 100.0


def advance(tape: Tape, minutes: list, through: datetime, schedule=None) -> int:
    """Add the collector's new 1-minute candles to ``tape`` and close every 5-minute bucket ``through`` proves complete;
    returns the candles closed now. Only the new minutes and the bucket still forming are resampled."""
    fresh = [m for m in minutes if m.open_time >= tape.since]
    for m in fresh:
        tape.pending[m.open_time] = m
    if fresh:
        tape.since = max(m.open_time for m in fresh) + engine_bars.ONE_MINUTE
    if not tape.pending:
        return 0
    rows = sorted(tape.pending.values(), key=lambda m: m.open_time)
    added = 0
    for bucket in engine_bars.resample(rows, CANDLE_MINUTES, engine_bars.KNOWN_SESSION, open_of=lambda m: m.open_time,
                                       through=through, schedule=schedule):
        for row in bucket.rows:
            tape.pending.pop(row.open_time, None)
        if not tape.candles or bucket.at > tape.candles[-1].at:
            tape.candles.append(bucket._replace(rows=()))
            added += 1
    return added


def reading_of(tape: Tape, prev_close: float | None) -> Reading | None:
    """The facts of the newest closed candle: day change, momentum, volume surge and ADX / DI (on the seed + today)."""
    today = tape.candles
    if not today:
        return None
    last = today[-1]
    back = today[-1 - MOMENTUM_CANDLES].close if len(today) > MOMENTUM_CANDLES else (today[0].open if today else None)
    earlier = [c.volume for c in today[:-1] if c.volume]
    volume_x = (last.volume / statistics.fmean(earlier)) if len(earlier) >= VOLUME_BASE_MIN and last.volume else None
    series = [*tape.seed, *((c.open, c.high, c.low, c.close, c.volume) for c in today)]
    strength, plus, minus = qualify.trend_strength([s[1] for s in series], [s[2] for s in series],
                                                   [s[3] for s in series], ADX_PERIOD)
    prior = [c.close for c in today[:-1]]
    return Reading(float(last.close), last.at + timedelta(minutes=CANDLE_MINUTES), _pct(last.close, prev_close),
                   _pct(last.close, back), volume_x, strength, plus, minus,
                   max(prior) if prior else None, min(prior) if prior else None)


def nifty_move_at(candles: list, close_at: datetime) -> float | None:
    """T-3704: NIFTY's move since today's first candle's open to its candle closing at ``close_at`` (%); None when that
    candle is not held (a shock is then not judged: fails closed)."""
    step = timedelta(minutes=CANDLE_MINUTES)
    at = next((c for c in reversed(candles) if c.at + step == close_at), None)
    if at is None or not candles or not candles[0].open:
        return None
    return (float(at.close) - float(candles[0].open)) / float(candles[0].open) * 100.0


def _sector_moves(readings: dict, sector: dict) -> dict:
    """industry -> the median day change of its scanned names (only with MIN_SECTOR_PEERS of them)."""
    groups: dict = {}
    for symbol, r in readings.items():
        if r.change_pct is not None and sector.get(symbol):
            groups.setdefault(sector[symbol], []).append(r.change_pct)
    return {k: statistics.median(v) for k, v in groups.items() if len(v) >= MIN_SECTOR_PEERS}


def score_side(symbol: str, side: str, r: Reading, level: float, kind: str, regime: str,
               relative: float | None, against: str) -> Pick | None:
    """One side of one name, or None when its level is done (crossed earlier today) or not near."""
    d = SIDE_SIGN[side]
    prior = r.prior_high_close if side == "CE" else r.prior_low_close
    if prior is not None and d * (prior - level) > 0:
        return None
    distance = d * (level - r.close) / r.close * 100.0
    if distance > MAX_LEVEL_PCT:
        return None
    distance = max(0.0, distance)
    trend_on_side = r.adx is not None and r.plus_di is not None and r.minus_di is not None \
        and d * (r.plus_di - r.minus_di) > 0
    parts = {"level": 1.0 - distance / MAX_LEVEL_PCT,
             "momentum": _clamp(None if r.momentum_pct is None else d * r.momentum_pct / MOMENTUM_FULL_PCT),
             "volume": _clamp(None if r.volume_x is None else (r.volume_x - 1.0) / (VOLUME_FULL_X - 1.0)),
             "trend": _clamp(r.adx / ADX_FULL) if trend_on_side else 0.0,
             "regime": (REGIME_FIT.get(regime) or {}).get(side, 0.0),
             "sector": _clamp(None if relative is None else d * relative / RS_FULL_PCT)}
    score = round(sum(WEIGHTS[k] * v for k, v in parts.items()), 3)
    way = "up" if d > 0 else "down"
    reasons = [f"{distance:.1f}% from the {kind} {'high' if d > 0 else 'low'}" if distance else
               f"closed beyond the {kind} {'high' if d > 0 else 'low'}"]
    if parts["momentum"] >= 0.5:
        reasons.append(f"moving {way} {abs(r.momentum_pct):.1f}%")
    if parts["volume"] >= 0.25:
        reasons.append(f"volume {r.volume_x:.1f}x today's average")
    if parts["trend"] >= 0.5:
        reasons.append(f"ADX {r.adx:.0f} with the side")
    if parts["regime"] >= 0.5:
        reasons.append(f"NIFTY {regime}")
    if parts["sector"] >= 0.5:
        reasons.append(f"{abs(relative):.1f}% {'stronger' if d > 0 else 'weaker'} than {against}")
    return Pick(symbol, side, round(level, 2), kind, round(distance, 2), score,
                {k: round(v, 3) for k, v in parts.items()}, tuple(reasons))


def rank(day: Day, readings: dict, levels: dict, regime: str, nifty_change: float | None) -> list[Pick]:
    """The shortlist: each name's better side, best score first (TOP_N)."""
    moves = _sector_moves(readings, day.sector)
    picks = []
    for symbol, r in readings.items():
        prev = day.prev.get(symbol)
        if prev is None:
            continue
        move = moves.get(day.sector.get(symbol))
        base, against = (move, "its sector") if move is not None else (nifty_change, "NIFTY")
        relative = None if r.change_pct is None or base is None else r.change_pct - base
        best = None
        for side, prev_level in (("CE", prev[0]), ("PE", prev[1])):
            listed = levels.get((symbol, side))
            pick = score_side(symbol, side, r, listed if listed is not None else prev_level,
                              "list" if listed is not None else "previous day", regime, relative, against)
            if pick is not None and (best is None or pick.score > best.score):
                best = pick
        if best is not None:
            picks.append(best)
    picks.sort(key=lambda p: (-p.score, p.distance_pct, p.symbol))
    return picks[:TOP_N]


class NextUpScanner:
    """The service's one scanner (IdeasService.next_up). ``read(token, since)``: the collector's 1-minute bars
    (candles, covers_from, complete_through) or None; default ideas.bar_source.EngineBars.minute_bars."""

    def __init__(self, service, read=None) -> None:
        self.service = service
        self._read = read or self._engine_read
        self.task: asyncio.Future | None = None
        self.day: Day | None = None
        self.tapes: dict[int, Tape] = {}
        self.readings: dict[str, Reading] = {}
        self.nifty: Reading | None = None
        self.picks: list[Pick] = []
        self.through: datetime | None = None     # the newest 5-minute close scanned
        self.regime = "unknown"
        self.work: Counter = Counter()           # this close's work (reads, minutes, candles, readings, ranked)
        self.compute_threads: set[int] = set()   # where the computations ran (a test checks: never the loop's thread)
        self.error: str | None = None
        self._offset = 0
        self.shocks: dict = {}                   # T-3704: (symbol, side) -> [shock.Shock] of the session, oldest first
        self.unusual: dict[str, list[dict]] = {}  # T-3763: symbol -> the flags of the candle that closed now (ideas.unusual_bars)
        self.rs: dict = {}                        # T-3767: the relative-strength maps of the newest close ("15m" and "session")

    # -- when

    def _schedule(self):
        return getattr(getattr(self.service, "sessions", None), "schedule", None)

    def due(self, at: datetime) -> datetime | None:
        """The 5-minute close to scan at ``at`` (the open of the bucket ``at`` is in), or None: not in a session's
        scan window (from the first candle's close to SETTLE after the F&O close), or that close is already scanned."""
        sched = self._schedule() or shared.session.load()
        day = shared.session.session_of(at, sched)
        if day is None or day != at.astimezone(IST).date():
            return None
        opened = shared.session.session_open_at(day, "CM_CAS", sched)
        close_t = sched.close_time(day, "FO")
        if opened is None or close_t is None:
            return None
        end = sched.at(day, close_t)
        through = engine_bars.bucket_open(min(at, end), CANDLE_MINUTES, engine_bars.KNOWN_SESSION, sched)
        if through is None or at > end + SETTLE or through <= opened or through == self.through:
            return None
        return through

    def start(self, at: datetime) -> asyncio.Future | None:
        """Scan the 5-minute close before ``at`` as its own task; a scan still running is left to finish."""
        if self.task is not None and not self.task.done():
            return None
        through = self.due(at)
        if through is None:
            return None

        async def run() -> None:
            try:
                await self.scan(through)
                self.error = None
                lane = getattr(self.service, "option_lane", None)   # T-3704: a shock is decided right after the scan
                if self.work.get("shocks") and callable(getattr(lane, "again_after_scan", None)):
                    lane.again_after_scan()
            except Exception as exc:   # noqa: BLE001 - this close shows nothing new, the next close scans again
                self.error = f"{type(exc).__name__}: {exc}"[:200]
                _log.warning("next_up_scan_failed error=%s", type(exc).__name__, exc_info=True)
        self.task = asyncio.ensure_future(run())
        return self.task

    # -- reads

    async def _engine_read(self, token: int, since: datetime):
        engine = getattr(self.service, "engine_bars", None)
        if engine is None:
            return None
        return await engine.minute_bars(self.service.manager.client, token, since)

    def _shock_settings(self) -> dict | None:
        """option_lane.shock (shock.settings); unreadable or invalid: no shocks this session, said in the log."""
        try:
            return shock.settings(self.service.params())
        except Exception as exc:   # noqa: BLE001 - the shortlist itself carries on
            _log.warning("next_up_shock_settings_invalid error=%s", exc)
            return None

    async def _new_day(self, session: date) -> None:
        svc, sched = self.service, self._schedule()
        tokens, contracts = await svc.catalogue()
        roots = sorted(r for r in listed_roots(contracts, session) if r not in INDEX_SPOT_NAMES and r in tokens)
        prev_day = shared.session.previous_session(session, schedule=sched)
        nifty_key = INDEX_DAILY_KEYS["NIFTY"]
        scfg = await asyncio.to_thread(self._shock_settings)
        # T-3704: the n_day levels come from the same stored day candles (calendar days enough for n_day sessions)
        since = prev_day - timedelta(days=2 * int(scfg["n_day"]) + 10) if scfg is not None else prev_day
        stored = await asyncio.to_thread(svc.store.daily_bars_since, [*roots, nifty_key], since)

        def prev_of(key):
            bar = next((b for b in stored.get(key) or [] if b.session == prev_day), None)
            return None if bar is None else (float(bar.high), float(bar.low), float(bar.close))
        prev = {s: p for s in roots if (p := prev_of(s)) is not None}
        try:
            members = await svc.members()
        except Exception as exc:   # noqa: BLE001 - no sector list: each stock is measured against NIFTY
            _log.warning("next_up_sectors_unreadable error=%s", type(exc).__name__)
            members = {}
        sector = {s: str((members.get(s) or {}).get("industry") or "") for s in prev}
        nifty_prev = prev_of(nifty_key)
        n_day = {}
        if scfg is not None:
            for s in prev:
                days = [b for b in stored.get(s) or [] if b.session < session][-int(scfg["n_day"]):]
                if len(days) >= int(scfg["n_day"]):   # fewer stored sessions: no N-day level (never a shorter one)
                    n_day[s] = (max(float(b.high) for b in days), min(float(b.low) for b in days))
        self.day = Day(session, {s: int(tokens[s]) for s in prev}, prev, sector, nifty_prev[2] if nifty_prev else None,
                       n_day, scfg)
        opened = shared.session.fetch_start(session, schedule=sched)
        seed_from = shared.session.fetch_start(session - timedelta(days=7), schedule=sched)
        base_from = shared.session.fetch_start(
            session - timedelta(days=2 * int(scfg["baseline_sessions"]) + 4), schedule=sched) if scfg else seed_from
        self.tapes = {}
        for token in [*self.day.names.values(), NIFTY.token]:   # the bars the service already holds: no read
            earlier = [b for b in svc.cache.bars(token, "5m", min(seed_from, base_from)) if b.session < session]
            held = [b for b in earlier if b.ts >= seed_from][-SEED_CANDLES:]
            kept = sorted({b.session for b in earlier})[-int(scfg["baseline_sessions"]):] if scfg else []
            base = tuple((float(b.high) - float(b.low), float(b.volume or 0)) for b in earlier if b.session in kept)
            self.tapes[token] = Tape(opened, tuple((b.open, b.high, b.low, b.close, b.volume) for b in held), base=base)
        self.readings, self.nifty, self.picks, self.through = {}, None, [], None
        self.shocks, self.unusual, self.rs = {}, {}, {}

    async def scan(self, through: datetime) -> list[Pick]:
        session = through.astimezone(IST).date()
        if self.day is None or self.day.session != session:
            await self._new_day(session)
        day, work = self.day, Counter()
        order = [*day.names.items(), ("NIFTY", NIFTY.token)]
        if order:   # a different first name each close, so a budget cut never starves the same names
            self._offset %= len(order)
            order = order[self._offset:] + order[:self._offset]
            self._offset += 7
        deadline = clk.monotonic() + READ_BUDGET_S
        gate = asyncio.Semaphore(READ_CONCURRENCY)
        answers: dict = {}

        async def one(symbol: str, token: int) -> None:
            async with gate:
                if clk.monotonic() > deadline:
                    return
                try:
                    answers[symbol] = (token, await self._read(token, self.tapes[token].since))
                except Exception as exc:   # noqa: BLE001 - one name unread this close
                    _log.warning("next_up_read_failed token=%s error=%s", token, type(exc).__name__)
        await asyncio.gather(*(one(s, t) for s, t in order))
        work["reads"] = len(answers)
        levels = await asyncio.to_thread(self._list_levels, session)
        regime = await self._regime(through)
        picks = await asyncio.to_thread(self._compute, answers, levels, regime, work)
        self.picks, self.through, self.regime, self.work = picks, through, regime, work
        return picks

    def _list_levels(self, session: date) -> dict:
        """{(symbol, side): level} of the evening list for ``session`` (the lane's own read and rows)."""
        body = self.service.option_lane.watchlist(session)
        rows = watch.pick_rows(body, session.isoformat(), dict(self.day.names), {})
        return {(r.root, r.side): r.level for r in rows}

    async def _regime(self, through: datetime) -> str:
        """NIFTY's regime at ``through`` with the lane's classifier, on the NIFTY 5-minute bars the service already
        holds (the lane's own read): nothing is read for it; too few held = unknown."""
        bars = self.service.cache.bars(NIFTY.token, "5m", datetime(2000, 1, 1, tzinfo=IST))
        if not bars:
            return "unknown"
        try:
            cfg = qualify.settings(await asyncio.to_thread(self.service.params))
        except qualify.QualifyConfigError:
            return "unknown"
        count = int(cfg["regime_bars"]) if cfg is not None else 260
        label, _facts = await asyncio.to_thread(qualify.regime_of, bars, through, count)
        return label

    def _compute(self, answers: dict, levels: dict, regime: str, work: Counter) -> list[Pick]:
        """Worker thread: the new minutes into each tape, a new reading only where a candle closed, then the rank."""
        self.compute_threads.add(threading.get_ident())
        sched = self._schedule()
        day = self.day
        fresh = []   # T-3704: the names that gained a closed candle this close
        for symbol, (token, answer) in answers.items():
            if answer is None:
                continue
            minutes, _covers, complete = answer
            tape = self.tapes[token]
            work["minutes"] += sum(1 for m in minutes if m.open_time >= tape.since)
            added = advance(tape, minutes, complete, sched)
            work["candles"] += added
            if not added:
                continue
            fresh.append((symbol, token))
            prev_close = day.nifty_close if symbol == "NIFTY" else day.prev[symbol][2]
            reading = reading_of(tape, prev_close)
            work["readings"] += 1
            if symbol == "NIFTY":
                self.nifty = reading
            elif reading is not None:
                self.readings[symbol] = reading
        picks = rank(day, self.readings, levels, regime, self.nifty.change_pct if self.nifty else None)
        work["ranked"] = len(self.readings)
        self.unusual = self._unusual(fresh, sched)
        self.rs = self._relative_strength()
        found = self._shocks(fresh, sched) if day.shock is not None else 0
        if found:
            work["shocks"] = found
        return picks

    def _relative_strength(self) -> dict:
        """T-3767: the relative-strength maps of this close (shared.contracts.relative_strength.rs_map on the readings the scan already
        holds): each name against its sector (the NSE industry of Day.sector) and the index, over the 15 minutes just closed and since
        yesterday's close. A difference of returns in points; a sector needs MIN_SECTOR_NAMES scanned names."""
        from shared.contracts import relative_strength as rsm
        sectors = self.day.sector if self.day else {}
        nifty = self.nifty
        return {"15m": rsm.rs_map({s: r.momentum_pct for s, r in self.readings.items()}, sectors, nifty.momentum_pct if nifty else None),
                "session": rsm.rs_map({s: r.change_pct for s, r in self.readings.items()}, sectors, nifty.change_pct if nifty else None)}

    def _unusual(self, fresh: list, sched) -> dict[str, list[dict]]:
        """T-3763: the flags of each name's candle that closed now, against its own last sessions at that time of day (the
        nightly table, ideas.unusual_bars); only a name that gained a candle this close is judged, and only a flagged one is kept."""
        from ideas import unusual_bars
        body = unusual_bars.table()
        out = {}
        for symbol, token in fresh:
            if symbol != "NIFTY" and (flags := unusual_bars.judge(symbol, self.tapes[token].candles[-1], sched, body)):
                out[symbol] = flags
        return out

    def _shocks(self, fresh: list, sched) -> int:
        """T-3704: each name's new candle judged by shock.detect against NIFTY's move since the open at that close;
        what it finds is kept for the session (the lane decides it). Returns how many were found."""
        day, found = self.day, 0
        opened = shared.session.session_open_at(day.session, "CM_CAS", sched)
        nifty = self.tapes.get(NIFTY.token)
        if opened is None or nifty is None:
            return 0
        for symbol, token in fresh:
            if symbol == "NIFTY":
                continue
            tape = self.tapes[token]
            close_at = tape.candles[-1].at + timedelta(minutes=CANDLE_MINUTES)
            nifty_move = nifty_move_at(nifty.candles, close_at)
            prev = day.prev.get(symbol)
            for s in shock.detect(symbol, token, tape.candles, list(tape.base), prev[:2] if prev else None,
                                  day.n_day.get(symbol), nifty_move, opened, day.shock):
                kept = self.shocks.setdefault((symbol, s.side), [])
                if not kept or kept[-1].close_at < s.close_at:
                    kept.append(s)
                    found += 1
        return found

    def shock_rows(self, session: date) -> dict:
        """T-3704: {(symbol, side): [shock.Shock, oldest first]} of ``session`` (another session's: none)."""
        if self.day is None or self.day.session != session:
            return {}
        return {k: list(v) for k, v in self.shocks.items()}

    # -- outputs

    def view(self) -> dict | None:
        """The shortlist for the Desk: None before the first scan of the process."""
        if self.through is None:
            return None
        return {"at": self.through.isoformat(), "session": self.day.session.isoformat() if self.day else None,
                "scanned": len(self.readings), "universe": len(self.day.names) if self.day else 0,
                "regime": self.regime, "error": self.error,
                # T-3767: how the sectors moved against the index at this close, in words ("rotation" or "all together"), with the counts
                "day_shape": {w: (self.rs.get(k) or {}).get("dispersion") for w, k in (("session", "session"), ("fifteen_minutes", "15m"))},
                "shortlist": [{"symbol": p.symbol, "side": p.side, "level": p.level, "level_kind": p.level_kind,
                               "distance_pct": p.distance_pct, "score": p.score, "why": list(p.reasons), **self._facts(p.symbol),
                               "unusual": self.unusual.get(p.symbol, []),   # T-3763: raw flags; words: ideas.unusual_bars.words
                               "rs_vs_sector": ((self.rs.get("session") or {}).get("stocks") or {}).get(p.symbol, {}).get("rs_vs_sector"),   # T-3767
                               "rs15_vs_sector": ((self.rs.get("15m") or {}).get("stocks") or {}).get(p.symbol, {}).get("rs_vs_sector")}
                              for p in self.picks]}

    def _facts(self, symbol: str) -> dict:
        """Owner 12 Nov 2026 (the Charts rows): the name's close at its newest candle, the previous session's close, the
        change between them, that candle's close time and its sector (industry), from what the scan already holds."""
        r = self.readings.get(symbol)
        prev = (self.day.prev.get(symbol) if self.day else None) or (None, None, None)
        return {"close": r.close if r else None, "close_at": r.at.isoformat() if r else None,
                "previous_close": prev[2], "change_pct": None if r is None or r.change_pct is None else round(r.change_pct, 2),
                "sector": (self.day.sector.get(symbol) if self.day else None) or None}

    def lane_rows(self, session: date) -> list[watch.Row]:
        """The shortlist as lane rows (option_lane.scanner_feed): each name's level on its side, judged by the lane
        exactly as a watch-list row. A shortlist of another session gives none."""
        if self.day is None or self.day.session != session:
            return []
        return [watch.Row(p.symbol, self.day.names[p.symbol], p.side, watch.INDEX_FAMILY[p.side], p.level,
                          "Not graded", watch.SCANNER) for p in self.picks if p.symbol in self.day.names]


def build_router(view):
    """GET /api/ideas/next-up (owner 12 Nov 2026: the Charts "Next up" rows): the scanner's shortlist from memory, or
    state NONE before the process's first scan (off-market). RESEARCH, display only: the scanner never alerts."""
    from fastapi import APIRouter
    router = APIRouter()

    @router.get("/api/ideas/next-up")
    def next_up_read() -> dict:
        body = view()
        if body is None:
            return {"state": "NONE", "label": "RESEARCH", "shortlist": [], "note": "Scans the 5-minute closes of a trading session"}
        return {"state": "READY", "label": "RESEARCH", **body}
    return router
