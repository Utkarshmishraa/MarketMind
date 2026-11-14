"""Owner 14 Nov 2026 ("if batch jobs are running I am seeing no logs"): the ONE progress line writer of a long
batch job, so the jobs container log (``docker logs marketmind-prod-jobs``, the Logs page) shows a job is alive.

A job makes one ``Progress`` per long loop and calls ``start()``, ``step(done, ...)`` per item and ``finish()``. A
step line is written only every ``every_n`` items or after ``every_s`` seconds since the last line (rate-limited), and
always for the last item, for example::

    fo_eod load: start, 2,196 files
    fo_eod load: file 340 of 2,196 (2018-07-12), rows 4.1 M, store 4.3 GB, about 41 min left

Lines go to stderr, flushed: the jobs runner copies a job's stderr into the container's line by line (a job's stdout
is block-buffered when it is not a terminal, so a plain ``print`` shows only when the job ends), and
``container_stream`` mirrors a hand-started run. Every line passes ``redact_text``; callers pass counts, dates and
names only, never a token. ``clock`` and ``write`` are the test seams."""
from __future__ import annotations

import sys
import time
from typing import Callable, Iterable

from shared.observability.redact import redact_text

DEFAULT_EVERY_S = 60.0


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def count_words(n: float) -> str:
    """4100000 -> '4.1 M', 12500 -> '12.5 K', 950 -> '950'."""
    n = float(n)
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= size:
            return f"{n / size:.1f}".removesuffix(".0") + f" {unit}"
    return f"{n:,.0f}"


def size_words(n_bytes: float) -> str:
    """4.3e9 -> '4.3 GB', 52e6 -> '52 MB' (decimal units, as a disk shows them)."""
    n = float(n_bytes)
    for size, unit in ((1e9, "GB"), (1e6, "MB"), (1e3, "KB")):
        if n >= size:
            return f"{n / size:.1f}".removesuffix(".0") + f" {unit}"
    return f"{n:.0f} bytes"


def minutes_words(minutes: float) -> str:
    return "under a minute" if minutes < 1 else f"{round(minutes):,} min"


class Progress:
    """Rate-limited plain progress lines of one loop: ``label: unit done of total (note), extras, about N min left``."""

    def __init__(self, label: str, total: int | None = None, *, unit: str = "item", every_s: float = DEFAULT_EVERY_S,
                 every_n: int | None = None, clock: Callable[[], float] = time.monotonic,
                 write: Callable[[str], None] = _stderr) -> None:
        self.label, self.total, self.unit = label, total, unit
        self.every_s, self.every_n, self.clock, self._write = every_s, every_n, clock, write
        self.started = self.clock()
        self._last_at, self._last_done, self._first_done = self.started, 0, 0

    def say(self, text: str) -> str:
        """One line now (no rate limit), prefixed with the label."""
        line = redact_text(f"{self.label}: {text}")
        self._write(line)
        return line

    def _plural(self, n: int | None = None) -> str:
        if n == 1:
            return self.unit
        return self.unit[:-1] + "ies" if self.unit.endswith("y") and self.unit[-2:-1] not in "aeiou" else self.unit + "s"

    def start(self, detail: str | None = None, *, done: int = 0) -> str:
        """The start line; ``done`` items already finished (a resumed run) are not counted in the rate."""
        self.started = self._last_at = self.clock()
        self._last_done = self._first_done = done
        parts = ["start"]
        if self.total is not None:
            parts.append(f"{self.total:,} {self._plural(self.total)}")
        if done:
            parts.append(f"{done:,} already done")
        if detail:
            parts.append(detail)
        return self.say(", ".join(parts))

    def _left(self, done: int, now: float) -> str | None:
        if self.total is None or done >= self.total:
            return None
        elapsed, moved = now - self.started, done - self._first_done
        if elapsed <= 0 or moved <= 0:
            return None
        return f"about {minutes_words((self.total - done) * elapsed / moved / 60)} left"

    def line(self, done: int, note: str | None = None, extras: Iterable[str] = (), now: float | None = None) -> str:
        """The step line's text (no write)."""
        now = self.clock() if now is None else now
        head = f"{self.unit} {done:,} of {self.total:,}" if self.total is not None else f"{done:,} {self._plural(done)}"
        parts = [head + (f" ({note})" if note else "")]
        parts.extend(e for e in extras if e)
        left = self._left(done, now)
        if left:
            parts.append(left)
        else:
            parts.append(f"{minutes_words((now - self.started) / 60)} in")
        return f"{self.label}: " + ", ".join(parts)

    def due(self, done: int, now: float | None = None) -> bool:
        now = self.clock() if now is None else now
        if self.total is not None and done >= self.total:
            return done > self._last_done
        if self.every_n and done - self._last_done >= self.every_n:
            return True
        return now - self._last_at >= self.every_s

    def step(self, done: int, note: str | None = None, extras: Iterable[str] | Callable[[], Iterable[str]] = (),
             *, force: bool = False) -> str | None:
        """A progress line when one is due (or ``force``); else None. ``extras`` may be a callable, so a costly figure
        (a file size) is read only when a line is written."""
        now = self.clock()
        if not force and not self.due(done, now):
            return None
        self._last_at, self._last_done = now, done
        text = self.line(done, note, extras() if callable(extras) else extras, now)
        line = redact_text(text)
        self._write(line)
        return line

    def finish(self, detail: str | None = None) -> str:
        took = f"took {minutes_words((self.clock() - self.started) / 60)}"
        return self.say(", ".join(p for p in ("done", detail, took) if p))
