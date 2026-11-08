"""The options alert lane in a Test-a-day replay (owner 8 Nov 2026): the lane's own code at every 1-minute close + the
live settle wait, over the recorded day.

    lane = LanePass(service, tape, out_dir)        # once per run
    await lane.run(at)                              # at every 1-minute close + settle (run_day.drive)
    lane.close()                                    # lane.jsonl holds every decision

What it hands the lane (ideas.ideas.option_lane.types.LaneDeps): the live service's own deps
(``IdeasService.option_lane``, option_lane.live.LiveLane.deps: the catalogue, the bar path and its cache, the evening list, the previous session's
levels, the My strategies signals, the recorder on the sandbox store), which in the sandbox already read the recorded day
through the installed replay ports, with two replay parts in place of the live ones:

* the quote read: the day's recorded quote tape at the replay instant (``TapeQuotes``). A contract the tape never quoted,
  or had not quoted yet, is NO_TAPE: the lane is told the price could not be read (its check then retries on the next
  close, as live), and the decision is labelled NO_TAPE in lane.jsonl. Never a made-up price;
* the clock: the simulated clock (the replay is deterministic); the lane's measured work seconds are kept per decision.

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
from ideas.clock import IST

LANE_FILE = "lane.jsonl"
NO_TAPE = "NO_TAPE"
NO_TAPE_WORDS = "no recorded quote on the day's tape"


class TapeQuotes:
    """The lane's quote read on the recorded tape (quote_tape.TapeReplay), at the replay clock. Keeps the recorded source
    (so the price test judges the feed live had) and remembers which contract of which instant had no tape quote."""

    def __init__(self, tape) -> None:
        self.tape = tape
        self.known = set(tape.symbols) if tape is not None else set()
        self.missing: set[tuple[str, float]] = set()   # (TRADINGSYMBOL, epoch s) the tape could not answer
        self.reads = 0

    async def __call__(self, contracts: list[dict]) -> dict:
        now = clk.now()
        out: dict = {}
        for payload in contracts:
            name = str(payload.get("tradingsymbol") or "").upper()
            if not name:
                continue
            self.reads += 1
            quote = self.tape.quote_at(name, now, relabel=False) if name in self.known else None
            if quote is not None and _stamp(quote.get("timestamp")) is not None and _stamp(quote["timestamp"]) > now:
                quote = None   # stamped after the replay clock: never served
            if quote is None:
                self.missing.add((name, now.timestamp()))
                when = now.astimezone(IST).strftime("%H:%M:%S")
                out[name] = (None, f"{NO_TAPE_WORDS} by {when}" if name in self.known else NO_TAPE_WORDS)
            else:
                out[name] = (quote, None)
        return out


def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo is not None else None


async def _maybe(value):
    return await value if inspect.isawaitable(value) else value


def result_row(result, at: datetime, missing: set[tuple[str, float]]) -> dict:
    """One LaneResult as a lane.jsonl line (SIMULATED), with its tape label."""
    tape = NO_TAPE if result.contract and (str(result.contract).upper(), at.timestamp()) in missing else "TAPE"
    return {"label": "SIMULATED", "pass_at": at.astimezone(IST).isoformat(), "symbol": result.symbol,
            "side": result.side, "family": result.family, "source": result.source, "level": result.level,
            "bar_close_at": result.bar_close_at.astimezone(IST).isoformat(), "contract": result.contract,
            "quote": result.quote, "check": result.check, "state": result.state,
            "fired_at": result.fired_at.astimezone(IST).isoformat(), "delay_s": result.delay_s,
            "work_s": result.work_s, "entry": result.entry, "stop": result.stop, "targets": list(result.targets),
            "idea_id": result.idea_id, "event_id": result.event_id, "tape": tape}


class LanePass:
    """Runs the lane once per 1-minute close of the replay and writes every decision to ``out/lane.jsonl``."""

    def __init__(self, service, tape, out: Path, warm_reads=None) -> None:
        self.service = service
        self.warm_reads = warm_reads   # () -> None: reads the recorded files the lane reads (live holds them in memory)
        self.quotes = TapeQuotes(tape)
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
        return replace(deps, quote_reader=self.quotes, clock=clk.now, monotonic=time.monotonic)

    async def warm(self) -> None:
        """Before the first close, untimed: what the live worker already holds when a session starts (the catalogue,
        the stream's bars in memory); a replay would otherwise count its own first file reads as the lane's delay."""
        await self.service.catalogue()
        if self.warm_reads is not None:
            self.warm_reads()

    async def run(self, at: datetime) -> list:
        """The lane's run for the close before ``at``; a failure is recorded and the next close carries on (as live)."""
        from ideas.ideas.option_lane import runner
        self.closes += 1
        try:
            results = await runner.run_bar_close(at, await self.deps())
        except Exception as exc:  # noqa: BLE001 - recorded in the manifest and the lane block; the next close runs
            self.errors.append({"at": at.astimezone(IST).isoformat(), "error": f"{type(exc).__name__}: {exc}"[:300]})
            return []
        for result in results:
            self._file.write(json.dumps(result_row(result, at, self.quotes.missing), sort_keys=True, default=str) + "\n")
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
