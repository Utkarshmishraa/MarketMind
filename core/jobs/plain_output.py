"""T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable, raw detail in a debug file): a job's
printed data in words.

Several jobs print their result as JSON on stdout (`{"status": "OK", "observed": 0, "indexed": 0}` 242 times on 17 Nov,
whole pretty-printed blocks from the paper replay). The runner passes each stdout line through ``Relay``: a JSON value
(one line, or a block from a line ``{`` / ``[`` to its closing line) becomes ONE plain line ("Job pullback outcomes
reported: status OK, scored 126, due 126"), its raw text goes to the job's detail file (``<state dir>/job-output/<job>.log``,
the last run's), and the run ends with one line naming that file. Every other line passes through unchanged, as it
arrives. Report only: nothing here changes a job's result or exit code.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shared.observability.console_text import plain_value
from shared.observability.levels import INFO, OWNER_LEVELS

MAX_PAIRS = 8            # a reported value's parts shown on the owner line; the rest are counted
MAX_BLOCK_LINES = 20000  # a block longer than this is not held back: it is said in one line and kept raw


def with_level(line: str) -> str:
    """T-3807 (jobs container, 21 Nov 2026: 'Job ai news intake reported: ...' and 'tomorrow's watchlist, morning rebuild: BUILT'
    among lines that all start INFO / WARN / ALERT): a printed line that names no owner level is normal work, so it says
    INFO in the same shape as every other line (the level word padded to five characters, then a space)."""
    head = line.split(" ", 1)[0]
    return line if head in OWNER_LEVELS and line[len(head):len(head) + 1] == " " else f"{INFO:<5} {line}"


def job_words(job: str) -> str:
    return str(job).replace("_", " ")


def _part(key: str, value: Any) -> str | None:
    name = str(key).replace("_", " ")
    if isinstance(value, list):
        return f"{name} {len(value)} item{'s' if len(value) != 1 else ''}" if value else None
    if isinstance(value, dict):
        return f"{name} ({len(value)} part{'s' if len(value) != 1 else ''})" if value else None
    shown = plain_value(str(key), value)
    return None if shown is None else f"{name} {shown}"


def value_words(value: Any) -> str:
    """'status OK, scored 126, due 126' for a JSON object; '7 items' for a list; the value itself otherwise."""
    if isinstance(value, dict):
        parts = [p for p in (_part(k, v) for k, v in value.items()) if p]
        more = len(parts) - MAX_PAIRS
        return ", ".join(parts[:MAX_PAIRS]) + (f", +{more} more" if more > 0 else "") if parts else "nothing to report"
    if isinstance(value, list):
        return f"{len(value)} item{'s' if len(value) != 1 else ''}"
    return plain_value("value", value) or "nothing to report"


def reported_line(job: str, value: Any) -> str:
    return f"Job {job_words(job)} reported: {value_words(value)}"


class Relay:
    """Feed it the job's stdout lines; it returns the lines to print. ``close`` ends the run."""

    def __init__(self, job: str, detail_path: Path | None, closing_line: bool = True) -> None:
        # closing_line False (T-3872, the jobs loop's own short actions, some every 30 minutes): the raw output is
        # kept the same way, but the run does not end with the line naming the file
        self.job, self.path, self.wanted, self.closing_line = job, detail_path, detail_path is not None, closing_line
        self.block: list[str] = []
        self.kept = 0
        self._opened = False

    def _keep(self, text: str) -> None:
        self.kept += 1
        if self.path is None:
            return
        try:
            if not self._opened:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a" if self._opened else "w", encoding="utf-8") as f:
                f.write(text if text.endswith("\n") else text + "\n")
            self._opened = True
        except OSError:
            self.path = None   # the owner line then says the raw output was not kept

    def feed(self, text: str) -> list[str]:
        stripped = text.strip()
        if self.block:
            self.block.append(text)
            if stripped in ("}", "]", "},", "],") and not text[:1].isspace():
                raw = "".join(self.block)
                self.block = []
                try:
                    value = json.loads(raw)
                except ValueError:
                    return raw.splitlines()   # not JSON after all: as printed
                self._keep(raw)
                return [reported_line(self.job, value)]
            if len(self.block) > MAX_BLOCK_LINES:
                raw, n = "".join(self.block), len(self.block)
                self.block = []
                self._keep(raw)
                return [f"Job {job_words(self.job)} printed a data block of {n:,} lines (kept in its detail file)"]
            return []
        if stripped in ("{", "[") and not text[:1].isspace():
            self.block = [text]
            return []
        if stripped[:1] in ("{", "[") and stripped[-1:] in ("}", "]"):
            try:
                value = json.loads(stripped)
            except ValueError:
                return [text.rstrip("\n")]
            self._keep(stripped)
            return [reported_line(self.job, value)]
        return [text.rstrip("\n")]

    def close(self) -> list[str]:
        out = []
        if self.block:   # an unfinished block: as printed
            out += "".join(self.block).splitlines()
            self.block = []
        if self.kept and self.path and not self.closing_line:
            return out
        if self.kept and self.path:
            out.append(f"Job {job_words(self.job)}: its raw output is kept in {self.path}")
        elif self.kept and self.wanted:
            out.append(f"Job {job_words(self.job)}: its raw output could not be kept (the detail file could not be written)")
        return out
