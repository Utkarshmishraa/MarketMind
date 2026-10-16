"""T-827: the live option-quote tape, recorded for the off-hours REPLAY (shared by Insight and the Orchestrator).

Every live option quote (source KITE_LIVE from Insight's REST quote, KITE_WS_LIVE from the signal engine's WebSocket)
is appended, once per new timestamp/book per contract, to ``<root>/<YYYY-MM-DD>/<file>`` as
``{"r": received_at, "q": body}`` (body in the /api/market/option-quotes shape, bid/ask/volume/OI in ``leg``). Insight
tapes what it fetches from Kite (option_quotes.ndjson); the Orchestrator tapes every quote its liquidity gate used,
whichever source answered (desk_quotes.ndjson), so the replay sees what the live gate saw. The replay serves the latest body
received at or before the replay clock, relabelled KITE_REPLAY with the recorded session date: it never contacts Kite
and never presents a recorded quote as live. Recording is off unless INSIGHT_QUOTE_TAPE_DIR is set, and it never
raises into the quote path (a full disk loses tape lines, not quotes). Market data only: no token, no account data."""
from __future__ import annotations

import bisect
import json
import os
from datetime import datetime
from pathlib import Path

from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
TAPE_FILE = "option_quotes.ndjson"          # Insight: quotes fetched from Kite
DESK_TAPE_FILE = "desk_quotes.ndjson"       # Orchestrator: quotes the liquidity gate used
TAPE_FILES = (TAPE_FILE, DESK_TAPE_FILE)
LIVE_SOURCES = frozenset({"KITE_LIVE", "KITE_WS_LIVE"})
REPLAY_SOURCE = "KITE_REPLAY"
MAX_LINES_PER_DAY = 400_000   # ~100 MB at ~250 B a line: a runaway loop stops the tape, never fills the disk


class QuoteTape:
    def __init__(self, root: Path | str | None, filename: str = TAPE_FILE):
        self.root = Path(root) if root else None
        self.filename = filename
        self._last: dict[str, tuple] = {}   # tradingsymbol -> the last recorded quote's identity (timestamp, book)
        self._lines: dict[str, int] = {}    # session day -> lines written by this process
        self.last_error: str | None = None

    @classmethod
    def from_env(cls, var: str = "INSIGHT_QUOTE_TAPE_DIR", filename: str = TAPE_FILE) -> "QuoteTape":
        return cls(os.getenv(var, "").strip() or None, filename)

    @property
    def enabled(self) -> bool:
        return self.root is not None

    def path_for(self, day: str) -> Path:
        return self.root / day / self.filename

    def record(self, body: dict, received: datetime | None = None) -> bool:
        """Append one live quote body; False when off, not live, unchanged or the daily cap is reached."""
        if self.root is None or not isinstance(body, dict) or body.get("source") not in LIVE_SOURCES:
            return False
        symbol, leg = body.get("tradingsymbol"), body.get("leg") or {}
        identity = (body.get("timestamp"), leg.get("lastPrice"), leg.get("bidprice"), leg.get("askPrice"),
                    leg.get("totalTradedVolume"), leg.get("openInterest"))
        if not symbol or self._last.get(symbol) == identity:
            return False
        received = (received or datetime.now(IST)).astimezone(IST)
        day = received.date().isoformat()
        if self._lines.get(day, 0) >= MAX_LINES_PER_DAY:
            self.last_error = f"tape cap of {MAX_LINES_PER_DAY} lines reached for {day}"
            return False
        try:
            path = self.path_for(day)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"r": received.isoformat(), "q": body}, separators=(",", ":")) + "\n")
        except (OSError, TypeError, ValueError) as exc:
            self.last_error = f"tape write failed ({type(exc).__name__})"
            return False
        self._last[symbol] = identity
        self._lines[day] = self._lines.get(day, 0) + 1
        return True


class TapeReplay:
    """Read-only view of one recorded session's tape files (one session folder), queried at a replay clock."""

    def __init__(self, paths):
        self.paths = [Path(p) for p in ([paths] if isinstance(paths, (str, Path)) else paths)]
        if not self.paths:
            raise ValueError("no tape files to replay")
        self.path = self.paths[0]
        self.session = self.path.parent.name
        self._times: dict[str, list[datetime]] = {}
        self._bodies: dict[str, list[dict]] = {}
        self.bad_lines = 0
        for path in self.paths:
            self._load(path)

    def _load(self, path: Path) -> None:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    at, body = datetime.fromisoformat(row["r"]), row["q"]
                    symbol = body["tradingsymbol"]
                except (ValueError, KeyError, TypeError):
                    self.bad_lines += 1   # a torn last line (power cut) is skipped and counted, never guessed
                    continue
                times = self._times.setdefault(symbol, [])
                bodies = self._bodies.setdefault(symbol, [])
                i = bisect.bisect_right(times, at)
                times.insert(i, at)
                bodies.insert(i, body)

    @property
    def symbols(self) -> list[str]:
        return sorted(self._times)

    def span(self) -> tuple[datetime, datetime] | None:
        firsts = [t[0] for t in self._times.values() if t]
        lasts = [t[-1] for t in self._times.values() if t]
        return (min(firsts), max(lasts)) if firsts else None

    def quote_at(self, symbol: str, at: datetime, relabel: bool = True) -> dict | None:
        """The latest body received at or before ``at``, labelled KITE_REPLAY; None before the first one. ``relabel``
        False keeps the recorded source (only for the offline verdict check, which never serves a quote to anyone)."""
        times = self._times.get(symbol)
        if not times:
            return None
        i = bisect.bisect_right(times, at.astimezone(IST)) - 1
        if i < 0:
            return None
        body = json.loads(json.dumps(self._bodies[symbol][i]))   # a copy: callers never edit the tape
        if relabel:
            body["source"] = REPLAY_SOURCE
        body["replay"] = {"session": self.session, "recorded_at": times[i].isoformat()}
        return body
