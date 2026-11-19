"""The options alert lane in a Test-a-day replay (owner 8 Nov 2026): the lane's own code at every 1-minute close + the
live settle wait, over the recorded day.

    lane = LanePass(service, tape, out_dir)        # once per run
    await lane.run(at)                              # at every 1-minute close + settle (run_day.drive)
    lane.close()                                    # lane.jsonl holds every decision

What it hands the lane (ideas.ideas.option_lane.types.LaneDeps): the live service's own deps
(``IdeasService.option_lane``, option_lane.live.LiveLane.deps: the catalogue, the bar path and its cache, the evening list, the previous session's
levels, the My strategies signals, the recorder on the sandbox store), which in the sandbox already read the recorded day
through the installed replay ports, with two replay parts in place of the live ones:

* the quote read: the day's recorded quote tape at the replay instant (``TapeQuotes``). When the tape has no quote of the
  contract at that instant, a 1-minute bar of it closed by then (the bars fetched after the session) prices it with its
  spread, open interest, volume and depth estimated from measured sources (``BarEstimates``), so the live check runs
  all its tests on it, labelled "bar-priced, checks estimated" (BARS in lane.jsonl, counted apart); with neither
  it is NO_TAPE: the lane is told the price could not be read (its check retries on the next close, as live). Never
  a made-up price;
* the clock: the simulated clock (the replay is deterministic); the lane's measured work seconds are kept per decision.
* T-3704: with option_lane.shock on, the service's Next up scanner (ideas/ideas/next_up.py, which finds the shocks of
  every F&O stock) scans each 5-minute close before the lane runs, reading the recorded 1-minute bars in place of the
  collector's (live, it runs as its own task and wakes the lane when it finds a shock).
* Owner 16 Nov 2026: with option_lane.index_expansion on, the lane itself reads each index's 1-minute, 5-minute and
  15-minute bars through ``deps.bars`` (the replay ports resample the recorded 1-minute bars, no look-ahead), so an
  index breakout/breakdown replays with no step here; lane_check lists its alerts as unexpected, never a FAIL.

The recorder is the live one (record.StoreRecorder) on the sandbox copy of the store, so an alert goes through the real
inbox and the one alert service: "reached the Desk" is a row of the run's database. SIMULATED; no Kite, no order.
"""
from __future__ import annotations

import inspect
import json
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from ideas import clock as clk
from shared.session import IST

LANE_FILE = "lane.jsonl"
NO_TAPE = "NO_TAPE"
BARS = "BARS"   # priced from a closed 1-minute bar (the tape had no quote at that instant)
NO_TAPE_WORDS = "no recorded quote on the day's tape"


class BarEstimates:
    """Review C F-1 (17 Nov 2026): what a 1-minute bar does not hold, estimated so the live lane's own check
    (ideas.ideas.option_lane.check.judge, called as is) runs every test on a contract the day's tape did not quote.
    Each figure names its source in the quote's ``REPLAY_BARS`` dict; one with no source stays None and the check fails
    closed on it (never a made-up number):

    * bid / ask: the bar close -/+ the MEASURED mean half-spread of the contract's class, time of day and premium band
      (option_charges.friction_for on config/friction_table.json: the one measured table);
    * open interest: the contract's NSE F&O bhavcopy open interest of the latest session BEFORE the replayed one (the
      fo_eod store, ``<data dir>/fo_eod/fo_eod.sqlite3``: known before the open, no look-ahead);
    * traded volume: the session's 1-minute bars closed by then, summed;
    * best-level depth: no record holds it; the last closed minute's traded quantity stands in (an ESTIMATE that
      refuses a contract trading less than the order size in that minute).
    SIMULATED; read-only."""

    SPREAD = "measured mean half-spread of the class, time and premium band (friction table)"
    OI = "NSE bhavcopy open interest of the previous session"
    VOLUME = "sum of the session's closed 1-minute bars"
    DEPTH = "last closed minute's traded quantity (no order book in a bar)"

    def __init__(self, oi_table: dict | None = None, friction=None, open_interest=None) -> None:
        self.oi_table = oi_table or {}       # previous_oi: {(symbol, expiry, strike, CE|PE): units}, read before the run
        self._friction = friction            # (name, price, at) -> friction cell | None; None: option_charges.friction_for
        self._open_interest = open_interest  # (payload, session) -> units | None; None: ``oi_table``

    def half_spread_pct(self, name: str, price: float, at: datetime) -> float | None:
        if self._friction is None:
            from option_charges import friction_for
            cell = friction_for(name, price, at)
        else:
            cell = self._friction(name, price, at)
        value = (cell or {}).get("pct")
        return float(value) if isinstance(value, (int, float)) and value >= 0 else None

    def open_interest(self, payload: dict, session) -> float | None:
        if self._open_interest is not None:
            return self._open_interest(payload, session)
        if payload.get("strike") is None:
            return None
        return self.oi_table.get((str(payload.get("underlying") or "").upper(), str(payload.get("expiry") or "")[:10],
                                  round(float(payload["strike"]), 2), str(payload.get("option_type") or "").upper()))

    def quote(self, payload: dict, closed: list, session, now: datetime) -> tuple[dict, dict]:
        """(the leg and depth fields of an estimated quote from the closed bars, the sources) for ``check.judge``."""
        bar = closed[-1]
        price = float(bar.close)
        name = str(payload.get("tradingsymbol") or "").upper()
        h = self.half_spread_pct(name, price, now)
        oi = self.open_interest(payload, session)
        leg = {"lastPrice": price, "totalTradedVolume": float(sum(int(c.volume or 0) for c in closed)),
               "bidQty": float(bar.volume or 0), "askQty": float(bar.volume or 0)}
        if h is not None:
            leg.update(bidprice=round(price * (1 - h / 100.0), 4), askPrice=round(price * (1 + h / 100.0), 4))
        if oi is not None:
            leg["openInterest"] = oi
        sources = {"bar_close": price, "half_spread_pct": h, "spread": self.SPREAD if h is not None else "no measured spread",
                   "open_interest": self.OI if oi is not None else "no previous-session open interest",
                   "volume": self.VOLUME, "depth": self.DEPTH}
        return leg, sources


def previous_oi(data_dir: Path, session) -> dict:
    """{(symbol, expiry, strike, CE|PE): open interest} of every option in the NSE F&O bhavcopy of the latest session
    BEFORE ``session`` (the fo_eod store ``<data dir>/fo_eod/fo_eod.sqlite3``; {} without it). Read once, before the
    sandbox guard is installed, through the shared pool (query-only): known before the open, no look-ahead."""
    path = Path(data_dir) / "fo_eod" / "fo_eod.sqlite3"
    if not path.is_file():
        return {}
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(path, busy_ms=5000, foreign_keys=False) as conn:
        conn.execute("PRAGMA query_only = ON")
        day = conn.execute("SELECT MAX(trade_date) FROM fo_eod WHERE trade_date < ? AND option_type IN ('CE', 'PE')",
                           (str(session),)).fetchone()[0]
        rows = conn.execute("SELECT symbol, expiry, strike, option_type, open_interest FROM fo_eod WHERE trade_date = ? "
                            "AND option_type IN ('CE', 'PE') AND open_interest IS NOT NULL", (day,)).fetchall() if day else []
    return {(r[0], r[1], round(float(r[2]), 2), r[3]): float(r[4]) for r in rows}


class TapeQuotes:
    """The lane's quote read on the recorded tape (quote_tape.TapeReplay), at the replay clock. Keeps the recorded source
    (so the price test judges the feed live had). When the tape has no quote of a contract at that instant (none, or
    none newer than ``max_age_s``) and ``bars`` (ports.ReplayBars) hold a 1-minute bar of it CLOSED by then (no
    look-ahead), the answer is priced from that bar's close with its bid, ask, open interest, volume and depth
    estimated (``BarEstimates``) and flagged for the check (check.REPLAY_BARS = the estimates' sources), which runs every
    test on it. It remembers which contract of which instant was priced how (``missing`` / ``on_bars``)."""

    def __init__(self, tape, bars=None, estimates: BarEstimates | None = None) -> None:
        self.tape, self.bars = tape, bars
        self.estimates = estimates or BarEstimates()
        self.known = set(tape.symbols) if tape is not None else set()
        self.max_age_s: float | None = None             # option_lane.quote_max_age_s, set by LanePass per close
        self.missing: set[tuple[str, float]] = set()   # (TRADINGSYMBOL, epoch s) the tape could not answer
        self.on_bars: set[tuple[str, float]] = set()   # (TRADINGSYMBOL, epoch s) priced from a closed 1-minute bar
        self.reads = 0

    def _tape(self, name: str, now: datetime) -> tuple[dict | None, bool]:
        """(the tape's latest quote by ``now``, whether it is usable at that instant)."""
        quote = self.tape.quote_at(name, now, relabel=False) if name in self.known else None
        stamp = _stamp(quote.get("timestamp")) if quote is not None else None
        if quote is None or (stamp is not None and stamp > now):
            return None, False   # none, or stamped after the replay clock: never served
        fresh = self.max_age_s is None or stamp is None or (now - stamp).total_seconds() <= self.max_age_s
        return quote, fresh

    def _bar(self, payload: dict, name: str, now: datetime) -> dict | None:
        if self.bars is None:
            return None
        session = self.bars.recorded.session
        closed = [c for c in self.bars.minute_closed(name, now) if c.open_time.astimezone(IST).date() == session]
        if not closed:
            return None
        bar = closed[-1]
        after = name in self.bars.recorded.after_session
        from ideas.ideas.option_lane.check import BARS_ESTIMATED, REPLAY_BARS
        leg, sources = self.estimates.quote(payload, closed, session, now)
        return {"tradingsymbol": name, "source": "BARS_FETCHED_AFTER_SESSION" if after else "RECORDED_BARS",
                "timestamp": bar.close_time.isoformat(), "leg": leg, REPLAY_BARS: sources,
                "bars_label": ("1-minute bar fetched after the session" if after else "recorded 1-minute bar")
                + f"; {BARS_ESTIMATED}"}

    async def __call__(self, contracts: list[dict]) -> dict:
        now = clk.now()
        out: dict = {}
        for payload in contracts:
            name = str(payload.get("tradingsymbol") or "").upper()
            if not name:
                continue
            self.reads += 1
            quote, fresh = self._tape(name, now)
            if fresh:
                out[name] = (quote, None)
                continue
            key = (name, now.timestamp())
            priced = self._bar(payload, name, now)
            if priced is not None:
                self.on_bars.add(key)
                out[name] = (priced, None)
                continue
            self.missing.add(key)
            when = now.astimezone(IST).strftime("%H:%M:%S")
            out[name] = (quote, None) if quote is not None else (
                None, f"{NO_TAPE_WORDS} by {when}" if name in self.known else NO_TAPE_WORDS)
        return out

    def label(self, contract: str | None, at: datetime) -> str:
        key = (str(contract or "").upper(), at.timestamp())
        return BARS if key in self.on_bars else NO_TAPE if key in self.missing else "TAPE"

def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo is not None else None


async def _maybe(value):
    return await value if inspect.isawaitable(value) else value


def result_row(result, at: datetime, quotes: TapeQuotes) -> dict:
    """One LaneResult as a lane.jsonl line (SIMULATED), with how its quote was read (TAPE / BARS / NO_TAPE)."""
    tape = quotes.label(result.contract, at) if result.contract else "TAPE"
    return {"label": "SIMULATED", "pass_at": at.astimezone(IST).isoformat(), "symbol": result.symbol,
            "side": result.side, "family": result.family, "source": result.source, "level": result.level,
            "bar_close_at": result.bar_close_at.astimezone(IST).isoformat(), "contract": result.contract,
            "quote": result.quote, "check": result.check, "state": result.state,
            "fired_at": result.fired_at.astimezone(IST).isoformat(), "delay_s": result.delay_s,
            "work_s": result.work_s, "entry": result.entry, "stop": result.stop, "targets": list(result.targets),
            "idea_id": result.idea_id, "event_id": result.event_id, "tape": tape}


class LanePass:
    """Runs the lane once per 1-minute close of the replay and writes every decision to ``out/lane.jsonl``."""

    def __init__(self, service, tape, out: Path, warm_reads=None, bars=None, oi_table: dict | None = None) -> None:
        self.service = service
        self.warm_reads = warm_reads   # () -> None: reads the recorded files the lane reads (live holds them in memory)
        self.quotes = TapeQuotes(tape, bars, BarEstimates(oi_table))
        self.bars = bars
        self.path = Path(out) / LANE_FILE
        self._file = self.path.open("w", encoding="utf-8")
        self._file.write(json.dumps({"label": "SIMULATED: the options alert lane of a replay",
                                     "tape": "recorded" if tape is not None else "none"}) + "\n")
        self.closes = 0
        self.decisions = 0
        self.errors: list[dict] = []

    async def deps(self):
        live = getattr(self.service, "option_lane", None)   # option_lane.live.LiveLane: the service's own lane state
        if not callable(getattr(live, "deps", None)):
            raise RuntimeError("this build has no options alert lane (IdeasService.option_lane)")
        deps = await _maybe(live.deps())
        self.quotes.max_age_s = float(deps.params["option_lane"]["quote_max_age_s"])
        # a replay never sleeps (its clock only moves when the driver sets it: one read per close, the next close retries) and wakes
        # no Desk confirmation pass (T-4012: sleep / alerted are the live lane's own)
        return replace(deps, quote_reader=self.quotes, clock=clk.now, monotonic=time.monotonic, follow=None, sleep=None,
                       alerted=None)

    async def warm(self) -> None:
        """Before the first close, untimed: what the live worker already holds when a session starts (the catalogue,
        the stream's bars in memory); a replay would otherwise count its own first file reads as the lane's delay."""
        await self.service.catalogue()
        if self.warm_reads is not None:
            self.warm_reads()

    async def _minutes(self, token: int, since: datetime):
        """The scanner's read (bar_source.EngineBars.minute_bars' shape) on the recorded 1-minute bars closed by now."""
        name = self.bars.names.get(int(token)) if self.bars is not None else None
        if name is None:
            return None
        now = clk.now()
        return self.bars.minute_window(name, since, now), since, now

    async def scan(self, at: datetime, params: dict) -> None:
        """T-3704: the Next up scan of the 5-minute close before ``at`` when option_lane.shock is on (as live, before
        the lane decides it)."""
        from ideas.ideas.option_lane import shock
        scanner = getattr(self.service, "next_up", None)
        if scanner is None or self.bars is None or shock.settings(params) is None:
            return
        scanner._read = self._minutes
        through = scanner.due(at)
        if through is not None:
            await scanner.scan(through)

    async def run(self, at: datetime) -> list:
        """The lane's run for the close before ``at``; a failure is recorded and the next close carries on (as live)."""
        from ideas.ideas.option_lane import runner
        self.closes += 1
        try:
            deps = await self.deps()
            await self.scan(at, deps.params)
            results = await runner.run_bar_close(at, deps)
        except Exception as exc:  # noqa: BLE001 - recorded in the manifest and the lane block; the next close runs
            self.errors.append({"at": at.astimezone(IST).isoformat(), "error": f"{type(exc).__name__}: {exc}"[:300]})
            return []
        for result in results:
            self._file.write(json.dumps(result_row(result, at, self.quotes), sort_keys=True, default=str) + "\n")
        self._file.flush()
        self.decisions += len(results)
        return results

    def close(self) -> dict:
        self._file.close()
        late = lookahead([r for r in read_lane(self.path.parent) if r.get("fired_at")])
        return {"file": LANE_FILE, "closes": self.closes, "decisions": self.decisions, "quote_reads": self.quotes.reads,
                "lookahead": len(late), "lookahead_examples": late[:20],
                "tape_contracts": len(self.quotes.known), "failed_closes": len(self.errors), "errors": self.errors[:50]}


PLAN_KEYS = ("time_exit", "expiry", "expiry_display", "exit_at", "valid_until", "until")   # plans and terms, not features


def lookahead(rows: list[dict]) -> list[str]:
    """Workstream A7: every value of a lane decision dated after that decision (its ``fired_at``): the quote, the check's
    facts, the candle; [] when the replay used only what was known then (shared.contracts.known_before)."""
    from shared.contracts.known_before import leaks
    out = []
    for row in rows:
        at = datetime.fromisoformat(row["fired_at"])
        features = {k: row.get(k) for k in ("quote", "check", "bar_close_at", "level", "tape")}
        out += [f"{row.get('symbol')} {row.get('family')} at {row['fired_at']}: {x}"
                for x in leaks(features, at, PLAN_KEYS)]
    return out


def read_lane(run_dir: Path) -> list[dict]:
    """Every decision of a run's lane.jsonl (its header line skipped); [] when the run has none."""
    path = Path(run_dir) / LANE_FILE
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if "state" in r]
