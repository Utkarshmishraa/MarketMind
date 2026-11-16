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
  contract at that instant, a 1-minute bar of it closed by then (the bars fetched after the session) prices it, flagged
  so the check judges price and time and leaves spread and open interest not judged (BARS in lane.jsonl); with neither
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


class TapeQuotes:
    """The lane's quote read on the recorded tape (quote_tape.TapeReplay), at the replay clock. Keeps the recorded source
    (so the price test judges the feed live had). When the tape has no quote of a contract at that instant (none, or
    none newer than ``max_age_s``) and ``bars`` (ports.ReplayBars) hold a 1-minute bar of it CLOSED by then (no
    look-ahead), the answer is priced from that bar's close and flagged for the check (check.REPLAY_BARS): no bid, ask
    or open interest. It remembers which contract of which instant was priced how (``missing`` / ``on_bars``)."""

    def __init__(self, tape, bars=None) -> None:
        self.tape, self.bars = tape, bars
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

    def _bar(self, name: str, now: datetime) -> dict | None:
        if self.bars is None:
            return None
        session = self.bars.recorded.session
        closed = [c for c in self.bars.minute_closed(name, now) if c.open_time.astimezone(IST).date() == session]
        if not closed:
            return None
        bar = closed[-1]
        after = name in self.bars.recorded.after_session
        from ideas.ideas.option_lane.check import REPLAY_BARS
        return {"tradingsymbol": name, "source": "BARS_FETCHED_AFTER_SESSION" if after else "RECORDED_BARS",
                "timestamp": bar.close_time.isoformat(), "leg": {"lastPrice": float(bar.close)}, REPLAY_BARS: True,
                "bars_label": ("1-minute bar fetched after the session" if after else "recorded 1-minute bar")
                + "; no recorded bid, ask or open interest"}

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
            priced = self._bar(name, now)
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

    def __init__(self, service, tape, out: Path, warm_reads=None, bars=None) -> None:
        self.service = service
        self.warm_reads = warm_reads   # () -> None: reads the recorded files the lane reads (live holds them in memory)
        self.quotes = TapeQuotes(tape, bars)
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
        return replace(deps, quote_reader=self.quotes, clock=clk.now, monotonic=time.monotonic, follow=None)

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
        return {"file": LANE_FILE, "closes": self.closes, "decisions": self.decisions, "quote_reads": self.quotes.reads,
                "tape_contracts": len(self.quotes.known), "failed_closes": len(self.errors), "errors": self.errors[:50]}


def read_lane(run_dir: Path) -> list[dict]:
    """Every decision of a run's lane.jsonl (its header line skipped); [] when the run has none."""
    path = Path(run_dir) / LANE_FILE
    if not path.is_file():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if "state" in r]
