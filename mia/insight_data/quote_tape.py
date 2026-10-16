"""T-827: the live option-quote tape, recorded for the off-hours REPLAY.

Every option quote Insight receives from Kite during the live F&O session (source KITE_LIVE) is appended, once per
new Kite timestamp per contract, to ``<root>/<YYYY-MM-DD>/option_quotes.ndjson`` as ``{"r": received_at, "q": body}``
(body = the exact /api/market/option-quotes body, bid/ask/volume/OI in ``leg``). The replay serves the latest body
received at or before the replay clock, relabelled KITE_REPLAY with the recorded session date: it never contacts Kite
and never presents a recorded quote as live. Recording is off unless INSIGHT_QUOTE_TAPE_DIR is set, and it never
raises into the quote path (a full disk loses tape lines, not quotes). Market data only: no token, no account data."""
from __future__ import annotations

import bisect
import json
import os
from datetime import datetime
from pathlib import Path

from insight_data.options import IST

TAPE_FILE = "option_quotes.ndjson"
REPLAY_SOURCE = "KITE_REPLAY"
MAX_LINES_PER_DAY = 400_000   # ~100 MB at ~250 B a line: a runaway loop stops the tape, never fills the disk


class QuoteTape:
    def __init__(self, root: Path | str | None):
        self.root = Path(root) if root else None
        self._last: dict[str, tuple] = {}   # tradingsymbol -> the last recorded quote's identity (timestamp, book)
        self._lines: dict[str, int] = {}    # session day -> lines written by this process
        self.last_error: str | None = None

    @classmethod
    def from_env(cls) -> "QuoteTape":
        return cls(os.getenv("INSIGHT_QUOTE_TAPE_DIR", "").strip() or None)

    @property
    def enabled(self) -> bool:
        return self.root is not None

    def path_for(self, day: str) -> Path:
        return self.root / day / TAPE_FILE

    def record(self, body: dict, received: datetime | None = None) -> bool:
        """Append one live quote body; False when off, not live, unchanged or the daily cap is reached."""
        if self.root is None or not isinstance(body, dict) or body.get("source") != "KITE_LIVE":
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
    """Read-only view of one recorded session's tape, queried at a replay clock."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.session = self.path.parent.name
        self._times: dict[str, list[datetime]] = {}
        self._bodies: dict[str, list[dict]] = {}
        self.bad_lines = 0
        with self.path.open(encoding="utf-8") as handle:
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

    def quote_at(self, symbol: str, at: datetime) -> dict | None:
        """The latest body received at or before ``at``, labelled KITE_REPLAY; None before the first one."""
        times = self._times.get(symbol)
        if not times:
            return None
        i = bisect.bisect_right(times, at.astimezone(IST)) - 1
        if i < 0:
            return None
        body = json.loads(json.dumps(self._bodies[symbol][i]))   # a copy: callers never edit the tape
        body["source"] = REPLAY_SOURCE
        body["replay"] = {"session": self.session, "recorded_at": times[i].isoformat()}
        return body
