"""T-643: outcome of one shadow trigger, tracked on CLOSED 1-minute bars (pure, no I/O).

A long from the entry reference (the open of the first 1-minute bar at or after the signal candle's close, i.e. the
next candle's open). Stop = entry - stop_atr x ATR and targets = entry + k x ATR, ATR being the rule's ATR on the
signal candle (T-634 section 1.4). Each target is raced against the stop on its own:
* a bar that opens through a level fills at that open (gap);
* a bar touching both the stop and a target counts as the stop (T-053 stop_first);
* otherwise the trade ends at the close of the last 1-minute bar inside the session (time_exit anchor from
  market_schedule, INDEX.close = 15:15 since 3 Aug 2026).
MFE / MAE are measured from the entry to the final exit, in ATR units. Nothing here sizes, approves or places a trade.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

ONE_MIN = timedelta(minutes=1)

WAITING_ENTRY, OPEN, CLOSED, NO_ENTRY, INCOMPLETE = "WAITING_ENTRY", "OPEN", "CLOSED", "NO_ENTRY", "INCOMPLETE"


@dataclass
class Trade:
    row_id: str
    signal_close: datetime          # entry reference = first 1m bar opening at or after this
    session_end: datetime           # continuous close of the session (schedule anchor)
    atr: float
    stop_atr: float
    targets_atr: tuple
    status: str = WAITING_ENTRY
    entry: Optional[float] = None
    entry_at: Optional[datetime] = None
    stop: Optional[float] = None
    targets: tuple = ()
    results: list = field(default_factory=list)      # per target: None | {"reason", "exit", "at", "r"}
    high: Optional[float] = None
    low: Optional[float] = None
    closed_at: Optional[datetime] = None
    _last_close: Optional[tuple] = None              # (close, close time) of the newest bar seen while OPEN

    def _risk(self) -> float:
        return self.entry - self.stop

    def _resolve(self, i: int, reason: str, px: float, at: datetime) -> None:
        self.results[i] = {"reason": reason, "exit": round(px, 4), "at": at.isoformat(),
                           "r": round((px - self.entry) / self._risk(), 4) if self._risk() > 0 else None}

    def step(self, bar) -> bool:
        """Feed one CLOSED 1m bar (``ts_open``, ``o``, ``h``, ``l``, ``c``) in time order. True when the state changed in a
        way worth storing (entry taken, trade closed)."""
        if self.status in (CLOSED, NO_ENTRY, INCOMPLETE):
            return False
        close_at = bar.ts_open + ONE_MIN
        if self.status == WAITING_ENTRY:
            if bar.ts_open < self.signal_close:
                return False
            if bar.ts_open >= self.session_end or bar.ts_open.date() != self.signal_close.date():
                self.status, self.closed_at = NO_ENTRY, bar.ts_open
                return True
            self.entry, self.entry_at = float(bar.o), bar.ts_open
            self.stop = self.entry - self.stop_atr * self.atr
            self.targets = tuple(self.entry + k * self.atr for k in self.targets_atr)
            self.results = [None] * len(self.targets)
            self.high = self.low = self.entry
            self.status = OPEN
            changed = True
        else:
            changed = False
            if bar.ts_open >= self.session_end or bar.ts_open.date() != self.entry_at.date():
                return self._time_exit(None) or changed
        self.high, self.low = max(self.high, bar.h), min(self.low, bar.l)
        for i, t in enumerate(self.targets):
            if self.results[i] is not None:
                continue
            if bar.o <= self.stop:
                self._resolve(i, "stop_gap", bar.o, bar.ts_open)
            elif bar.o >= t:
                self._resolve(i, "target_gap", bar.o, bar.ts_open)
            elif bar.l <= self.stop:
                self._resolve(i, "stop", self.stop, close_at)
            elif bar.h >= t:
                self._resolve(i, "target", t, close_at)
        if all(r is not None for r in self.results):
            self.status, self.closed_at = CLOSED, close_at
            return True
        if close_at >= self.session_end:
            self._last_close = (bar.c, close_at)
            return self._time_exit((bar.c, close_at))
        self._last_close = (bar.c, close_at)
        return changed

    def _time_exit(self, last: Optional[tuple]) -> bool:
        last = last or self._last_close
        if last is None:                                   # entered but no bar after the entry minute: cannot price it
            self.status, self.closed_at = INCOMPLETE, self.entry_at
            return True
        px, at = last
        for i, r in enumerate(self.results):
            if r is None:
                self._resolve(i, "session_end", px, at)
        self.status, self.closed_at = CLOSED, at
        return True

    def abandon(self) -> bool:
        """The session ended without the final bars reaching the tracker (restart after the close, feed loss)."""
        if self.status in (WAITING_ENTRY, OPEN):
            self.status = INCOMPLETE
            return True
        return False

    def outcome(self) -> dict:
        mfe = mae = None
        if self.entry is not None and self.atr > 0 and self.high is not None:
            mfe = round((self.high - self.entry) / self.atr, 4)
            mae = round((self.entry - self.low) / self.atr, 4)
        return {"status": self.status, "entry": None if self.entry is None else round(self.entry, 4),
                "entry_at": self.entry_at.isoformat() if self.entry_at else None,
                "stop": None if self.stop is None else round(self.stop, 4),
                "targets": [round(t, 4) for t in self.targets],
                "stop_atr": self.stop_atr, "targets_atr": list(self.targets_atr),
                "results": [dict(r) if r else None for r in self.results],
                "mfe_atr": mfe, "mae_atr": mae, "closed_at": self.closed_at.isoformat() if self.closed_at else None,
                "resolution": "1m bars, stop_first on a bar touching both, gaps fill at the open"}
