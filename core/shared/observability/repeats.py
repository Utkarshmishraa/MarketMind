"""T-3807 (live 17 Nov 2026: "Alert not raised ..." printed on every pass, "Kite margins read: status OK" on every call,
"Quiet quote bodies not kept" 15 times): the one "say it once, then count it" rule for every service's console line.

The first time a line is seen it is printed. The same line again within ``window_s`` is not printed; it is counted. When
the window ends (checked on every later line and by the periodic sweep), one summary line says how many more times it
came: "Kite margins read: status OK (14 more times in the last 5 min)". A line seen again after that starts a new
window and is printed again.

Grouped events (``GROUPED``: a slow-pass warning whose numbers change every pass) are keyed by their event, not their
words; the window's summary names the worst pass: "Ideas refresh was slow 9 more times in the last 5 min; the worst:
Ideas refresh took 7.14 s ...".

Pure and clock-injected (``now`` in seconds, monotonic); the console handler (client.JsonLineHandler) owns one gate.
"""
from __future__ import annotations

from dataclasses import dataclass

WINDOW_S = 300.0          # a repeat inside 5 minutes is counted, not printed
MAX_KEYS = 2000           # bounded: the oldest windows are summarised first when more distinct lines arrive

# event -> (the field whose larger value is the worse pass, the words of the summary)
GROUPED = {"monitor_build_slow": ("total_s", "Ideas refresh was slow")}


@dataclass
class _Window:
    started: float
    level: str
    words: str
    count: int = 0                   # repeats after the printed line
    worst: float | None = None
    worst_words: str | None = None
    label: str | None = None         # grouped: the summary's lead words


def _minutes(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    return f"{minutes} min"


class RepeatGate:
    def __init__(self, window_s: float = WINDOW_S, max_keys: int = MAX_KEYS):
        self.window_s, self.max_keys = float(window_s), int(max_keys)
        self._open: dict[str, _Window] = {}

    def admit(self, level: str, words: str, now: float, *, event: str | None = None,
              value: float | None = None) -> tuple[bool, list[str]]:
        """(print this line?, summary lines to print first). ``words`` is the owner line without its level; ``event``
        and ``value`` group a GROUPED event by its worst value."""
        summaries = self.sweep(now)
        group = GROUPED.get(event or "")
        key = f"{level}|event:{event}" if group else f"{level}|{words}"
        window = self._open.get(key)
        if window is None:
            if len(self._open) >= self.max_keys:   # the first key is the oldest window (insertion = start order)
                summaries += self._close(self._open.pop(next(iter(self._open))), now)
            self._open[key] = _Window(now, level, words, label=group[1] if group else None)
            return True, summaries
        window.count += 1
        if group and value is not None and (window.worst is None or value > window.worst):
            window.worst, window.worst_words = value, words
        return False, summaries

    def sweep(self, now: float) -> list[str]:
        """Summary lines of every window that has ended (the windows are closed). The dict is in start order (a window
        is inserted when it opens and never moved), so the walk stops at the first window still open (review 17 Nov,
        S6: no scan of the whole table on every record)."""
        out = []
        while self._open:
            key = next(iter(self._open))
            if now - self._open[key].started < self.window_s:
                break
            out += self._close(self._open.pop(key), now)
        return out

    def flush(self, now: float) -> list[str]:
        """Summary lines of EVERY open window, which are all closed: the handler closes or the process exits (review
        17 Nov, S3: a job that logged a failure 40 times and exited never printed "39 more times")."""
        out = []
        while self._open:
            out += self._close(self._open.pop(next(iter(self._open))), now)
        return out

    def _close(self, window: _Window, now: float) -> list[str]:
        if window.count == 0:
            return []
        times = "1 more time" if window.count == 1 else f"{window.count} more times"
        span = _minutes(min(now - window.started, self.window_s))
        if window.label:
            worst = f"; the worst: {window.worst_words}" if window.worst_words else ""
            return [f"{window.level:<5} {window.label} {times} in the last {span}{worst}"]
        return [f"{window.level:<5} {window.words} ({times} in the last {span})"]
