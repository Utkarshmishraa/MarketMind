"""T-827: the live option-quote tape, recorded for the off-hours REPLAY (shared by Insight and the Orchestrator).

Every live option quote (source KITE_LIVE from Insight's REST quote, KITE_WS_LIVE from the signal engine's WebSocket)
is appended, once per new timestamp/book per contract, to ``<root>/<YYYY-MM-DD>/<file>`` as
``{"r": received_at, "q": body}`` (body in the /api/market/option-quotes shape, bid/ask/volume/OI/last-trade time in
``leg``; T-1344: the five-level market depth in ``depth`` when the quote carries one, see book_depth). Insight
tapes what it fetches from Kite (option_quotes.ndjson); the Orchestrator tapes every quote its liquidity gate used,
whichever source answered (desk_quotes.ndjson), so the replay sees what the live gate saw. The replay serves the latest body
received at or before the replay clock, relabelled KITE_REPLAY with the recorded session date: it never contacts Kite
and never presents a recorded quote as live. Recording is off unless MIA_QUOTE_TAPE_DIR is set, and it never
raises into the quote path (a full disk loses tape lines, not quotes). Market data only: no token, no account data."""
from __future__ import annotations

import bisect
import json
import os
import threading
from array import array
from datetime import datetime, timedelta, timezone
from pathlib import Path

from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
TAPE_FILE = "option_quotes.ndjson"          # Insight: quotes fetched from Kite
DESK_TAPE_FILE = "desk_quotes.ndjson"       # Orchestrator: quotes the liquidity gate used
TAPE_FILES = (TAPE_FILE, DESK_TAPE_FILE)
LIVE_SOURCES = frozenset({"KITE_LIVE", "KITE_WS_LIVE"})
REPLAY_SOURCE = "KITE_REPLAY"
MAX_LINES_PER_DAY = 400_000   # ~100 MB at ~250 B a line: a runaway loop stops the tape, never fills the disk
# T-1602: the ONE setting naming the tape folder, read by every writer (Insight, the liquidity gate) and every reader
# (session outcomes, paper ledger, alert review, HELD track). 23 Oct: the jobs container did not have the reader's
# variable (two names, set per service), so every nightly run said the tape was unavailable although it was on disk.
TAPE_DIR_ENV = "MIA_QUOTE_TAPE_DIR"
# T-1344 (from T-1336: a fill at the bid could be assumed for 1 lot only, the tape had no size): Kite /quote returns
# market depth as the five best bid and offer levels, each {price, quantity, orders}, plus last_trade_time
# (https://kite.trade/docs/connect/v3/market-quotes/, read 22 Oct 2026). A body that carries a Kite-shaped ``depth``
# (at the top or in ``leg``) is taped with it in a compact form; the leg's lastTradeTime is taped as it comes.
DEPTH_LEVELS = 5


def book_depth(depth) -> dict | None:
    """Pure: a Kite depth block as the tape's compact form {"buy": [[price, quantity, orders], ...], "sell": [...]},
    best first, at most DEPTH_LEVELS a side. Kite pads an empty side with zero levels; only levels with a positive price
    and quantity are kept (an absent order count is None, never guessed). None when there is no readable level."""
    if not isinstance(depth, dict):
        return None
    out = {}
    for side in ("buy", "sell"):
        levels = []
        for level in depth.get(side) or []:
            if not isinstance(level, dict):
                continue
            price, qty, orders = (_finite(level.get(k)) for k in ("price", "quantity", "orders"))
            if price is not None and qty is not None and price > 0 and qty > 0:
                levels.append([price, int(qty), int(orders) if orders is not None else None])
            if len(levels) == DEPTH_LEVELS:
                break
        out[side] = levels
    return out if out["buy"] or out["sell"] else None


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) == float("inf"):
        return None
    return float(value)


def _taped_body(body: dict) -> tuple[dict, dict | None]:
    """The body as taped: any raw Kite depth (top level or in ``leg``) replaced by the compact top-level ``depth``.
    A copy: the caller's quote is never edited."""
    leg = body.get("leg") if isinstance(body.get("leg"), dict) else {}
    depth = book_depth(body.get("depth")) or book_depth(leg.get("depth"))
    if "depth" not in body and "depth" not in leg:
        return body, None
    out = {k: v for k, v in body.items() if k != "depth"}
    if "depth" in leg:
        out["leg"] = {k: v for k, v in leg.items() if k != "depth"}
    if depth is not None:
        out["depth"] = depth
    return out, depth


def tape_dir() -> Path | None:
    """The quote-tape root (``<root>/<YYYY-MM-DD>/<file>``) from MIA_QUOTE_TAPE_DIR, or None when it is not set."""
    value = os.getenv(TAPE_DIR_ENV, "").strip()
    return Path(value) if value else None


class QuoteTape:
    def __init__(self, root: Path | str | None, filename: str = TAPE_FILE):
        self.root = Path(root) if root else None
        self.filename = filename
        self._last: dict[str, tuple] = {}   # tradingsymbol -> the last recorded quote's identity (timestamp, book)
        self._lines: dict[str, int] = {}    # session day -> lines written by this process
        self.last_error: str | None = None

    @classmethod
    def from_env(cls, filename: str = TAPE_FILE) -> "QuoteTape":
        return cls(tape_dir(), filename)

    @property
    def enabled(self) -> bool:
        return self.root is not None

    def path_for(self, day: str) -> Path:
        return self.root / day / self.filename

    def record(self, body: dict, received: datetime | None = None) -> bool:
        """Append one live quote body; False when off, not live, unchanged or the daily cap is reached. T-1344: a body
        with market depth is taped with its top DEPTH_LEVELS levels a side (book_depth); a changed book is a new line."""
        if self.root is None or not isinstance(body, dict) or body.get("source") not in LIVE_SOURCES:
            return False
        body, depth = _taped_body(body)
        symbol, leg = body.get("tradingsymbol"), body.get("leg") or {}
        identity = (body.get("timestamp"), leg.get("lastPrice"), leg.get("bidprice"), leg.get("askPrice"),
                    leg.get("totalTradedVolume"), leg.get("openInterest"),
                    json.dumps(depth, separators=(",", ":")) if depth else None)
        if not symbol:
            return False
        received = (received or datetime.now(IST)).astimezone(IST)
        day = received.date().isoformat()
        if day not in self._lines:
            # T-1420: both maps are per session day. The writer lives as long as the decisions process, so without this
            # reset _last kept every contract ever quoted (thousands a day) and _lines one key per day, run after run.
            self._last.clear()
            self._lines = {day: 0}
        if self._last.get(symbol) == identity:
            return False
        if self._lines[day] >= MAX_LINES_PER_DAY:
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


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_US = timedelta(microseconds=1)
_FILE_SHIFT = 40          # a line's location = file index << 40 | byte offset (files under 1 TB)
_HEAD_BYTES = 64          # the first bytes of a file, kept to notice a file replaced by another (rotation)


def _micros(at: datetime) -> int:
    return (at - _EPOCH) // _US


def first_side_quote(tape, symbol: str | None, at: datetime | None, side: str, window_s: float) -> dict | None:
    """T-3132 (finding 2): the FIRST recorded ask (bid for a sell) of ``symbol`` at or after ``at``, within ``window_s``, as
    {"price", "at"}, or None. Never a quote from before ``at``: the old nearest-either-side probe could fill a buy-stop from
    before its bar closed, at a price no order could have had. The one such read: paper entries, held-track exits, the
    thin backtest. ``tape``: a TapeReplay."""
    if tape is None or not symbol or at is None:
        return None
    key = "askPrice" if side == "BUY" else "bidprice"
    for quote in tape.quotes_between(symbol, at, at + timedelta(seconds=window_s)):
        price = _finite((quote.get("leg") or {}).get(key))
        if price is not None and price > 0:
            return {"price": price, "at": quote["replay"]["recorded_at"]}
    return None


class TapeReplay:
    """Read-only view of one recorded session's tape files (one session folder), queried at a replay clock.

    T-1194 (22 Oct live: the decisions service held up to three full parsed copies of the day's tape, ~440 MiB each,
    and ran pinned at its memory limit): the reader keeps only an index, per contract the receive times (integer
    microseconds) and each line's byte location, in two ``array('q')`` (16 bytes a line); a quote's body is read back
    from the file when asked. ``refresh()`` reads only the bytes appended since the last read (a live tape grows every
    few seconds) and starts over when a file shrank or was replaced (truncated / rotated). Only newline-terminated lines
    are indexed: a torn last line is counted in ``bad_lines`` and read again once the writer finishes it. Order is the
    one a full parse gives: by receive time, then file order, then line order. Thread safe."""

    def __init__(self, paths):
        self.paths = [Path(p) for p in ([paths] if isinstance(paths, (str, Path)) else paths)]
        if not self.paths:
            raise ValueError("no tape files to replay")
        self.path = self.paths[0]
        self.session = self.path.parent.name
        self._lock = threading.Lock()
        self.bytes_read = 0      # every byte parsed since this reader was made (tests: a refresh reads appended bytes only)
        self.resets = 0          # times the index was rebuilt because a file shrank or was replaced
        self._reset()
        self.refresh()

    def _reset(self) -> None:
        self._times: dict[str, array] = {}
        self._locs: dict[str, array] = {}
        self._offsets = [0] * len(self.paths)
        self._ids: list[tuple | None] = [None] * len(self.paths)   # (device, inode, first bytes) of each file read
        self._bad = 0
        self._torn = 0

    @property
    def bad_lines(self) -> int:
        return self._bad + self._torn

    def refresh(self) -> "TapeReplay":
        """Index the lines appended since the last read; a shrunk or replaced file rebuilds the index. OSError when a
        file cannot be read (the caller reports the tape unavailable)."""
        with self._lock:
            stats = [path.stat() for path in self.paths]
            for i, (path, stat) in enumerate(zip(self.paths, stats)):
                ident = self._ids[i]
                if ident is None:
                    continue
                if stat.st_size < self._offsets[i] or (stat.st_dev, stat.st_ino) != ident[:2] or self._head(path) != ident[2]:
                    self._reset()
                    self.resets += 1
                    break
            self._torn = 0
            for i, (path, stat) in enumerate(zip(self.paths, stats)):
                if self._ids[i] is None:
                    self._ids[i] = (stat.st_dev, stat.st_ino, self._head(path))
                if stat.st_size > self._offsets[i] or self._offsets[i] == 0:
                    self._read(i, path)
        return self

    @staticmethod
    def _head(path: Path) -> bytes:
        with path.open("rb") as handle:
            return handle.read(_HEAD_BYTES)

    def _read(self, index: int, path: Path) -> None:
        offset = self._offsets[index]
        base = index << _FILE_SHIFT
        with path.open("rb") as handle:
            handle.seek(offset)
            for line in handle:
                if not line.endswith(b"\n"):   # the writer has not finished this line: read it again next time
                    try:
                        json.loads(line)
                    except ValueError:
                        self._torn = 1        # a torn last line (power cut) is counted, never guessed
                    break
                self.bytes_read += len(line)
                try:
                    row = json.loads(line)
                    at, symbol = datetime.fromisoformat(row["r"]), row["q"]["tradingsymbol"]
                    key = _micros(at)
                except (ValueError, KeyError, TypeError):
                    self._bad += 1            # a corrupt line is skipped and counted, never guessed
                    offset += len(line)
                    continue
                if not isinstance(symbol, str):
                    self._bad += 1
                    offset += len(line)
                    continue
                times = self._times.get(symbol)
                if times is None:
                    times = self._times[symbol] = array("q")
                    self._locs[symbol] = array("q")
                locs, loc = self._locs[symbol], base | offset
                i = bisect.bisect_right(times, key)
                while i > 0 and times[i - 1] == key and locs[i - 1] > loc:   # same time: file order, then line order
                    i -= 1
                if i == len(times):
                    times.append(key)
                    locs.append(loc)
                else:
                    times.insert(i, key)
                    locs.insert(i, loc)
                offset += len(line)
        self._offsets[index] = offset

    @property
    def symbols(self) -> list[str]:
        with self._lock:
            return sorted(self._times)

    def span(self) -> tuple[datetime, datetime] | None:
        with self._lock:
            firsts = [t[0] for t in self._times.values() if t]
            lasts = [t[-1] for t in self._times.values() if t]
        if not firsts:
            return None
        return ((_EPOCH + min(firsts) * _US).astimezone(IST), (_EPOCH + max(lasts) * _US).astimezone(IST))

    def _row(self, loc: int) -> dict | None:
        with self.paths[loc >> _FILE_SHIFT].open("rb") as handle:
            handle.seek(loc & ((1 << _FILE_SHIFT) - 1))
            line = handle.readline()
        try:
            row = json.loads(line)
            return row if isinstance(row, dict) and isinstance(row.get("q"), dict) else None
        except ValueError:
            return None

    def quote_at(self, symbol: str, at: datetime, relabel: bool = True) -> dict | None:
        """The latest body received at or before ``at``, labelled KITE_REPLAY; None before the first one. ``relabel``
        False keeps the recorded source (only for the offline verdict check, which never serves a quote to anyone)."""
        with self._lock:
            times = self._times.get(symbol)
            if not times:
                return None
            i = bisect.bisect_right(times, _micros(at.astimezone(IST))) - 1
            if i < 0:
                return None
            loc = self._locs[symbol][i]
        row = self._row(loc)   # a fresh parse of the recorded line: callers never edit the tape
        if row is None:       # the file changed under the index (rotated since the last refresh)
            return None
        body = row["q"]
        if relabel:
            body["source"] = REPLAY_SOURCE
        body["replay"] = {"session": self.session, "recorded_at": datetime.fromisoformat(row["r"]).isoformat()}
        return body

    def quotes_between(self, symbol: str, start: datetime, end: datetime):
        """T-3132: every body of ``symbol`` received from ``start`` to ``end`` inclusive, oldest first, unrelabelled: the
        one way to read what came AFTER a moment (quote_at can only answer what came before). Off-line pricing only. A
        generator: a caller that stops at the first usable quote reads no further line from the file."""
        with self._lock:
            times = self._times.get(symbol)
            if not times:
                return
            low = bisect.bisect_left(times, _micros(start.astimezone(IST)))
            high = bisect.bisect_right(times, _micros(end.astimezone(IST)))
            locs = list(self._locs[symbol][low:high])
        for loc in locs:
            row = self._row(loc)
            if row is not None:
                yield {**row["q"], "replay": {"session": self.session,
                                              "recorded_at": datetime.fromisoformat(row["r"]).isoformat()}}
