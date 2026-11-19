"""T-3872 (Logs sweep 17 Nov 2026; measured again 19 Nov 10:04 IST: about 7,800 rows an hour): market-data wrote one
Operations row for EVERY Kite call (``kite_market_request``) and one for EVERY Kite-backed read (``market_data_upstream``:
cache hits and joined reads too). They flooded the Logs store and cut its 1-hour view short.

No code reads those rows: the System page's Kite-use counts come from the shared limiter (kite_limiter.usage_by_key,
ideas.operations._kite_usage) and the per-caller waits from /health ``kite_queue_waits``. They are read by hand after an
incident (who used the budget, in which lane, how long a slot was waited for, which Kite refusal).

So the rows are now counted, and one row per group is written when a window ends, with everything those reads show:
- ``kite_market_request_window``: per endpoint family, caller and lane: calls, statuses, the average and longest Kite
  answer and wait for a slot;
- ``market_data_upstream_window``: per family, caller and outcome: reads, the average and longest read, the longest
  wait for a slot and the oldest data served.
A call Kite did not answer with 200 (a refusal, a 429, no answer) and a read that ended in an error still get their own
row at once, unchanged (``kite_market_request`` / ``market_data_upstream``): nothing about a failure is averaged away.

The window is the one "say it once, then count it" window of the logs (shared.observability.repeats.WINDOW_S, 5 min).
A window is written by the first call after it ends, and at shutdown. Metadata only, as before. Never raises: a
count or a write that fails is one WARNING (shared.observability.suppressed), never a failed read.
"""
from __future__ import annotations

import threading
import time

from shared.observability.repeats import MAX_KEYS, WINDOW_S   # the window and its bound on distinct keys: one rule
from shared.observability.suppressed import log_suppressed


class KiteUse:
    def __init__(self, emit, window_s: float = WINDOW_S, clock=time.monotonic):
        self._emit, self._window_s, self._clock = emit, float(window_s), clock
        self._lock = threading.Lock()
        self._started: float | None = None
        self._calls: dict[tuple, dict] = {}
        self._reads: dict[tuple, dict] = {}

    # ── one Kite call ────────────────────────────────────────────────────────────────────────────────────────────────
    def request(self, **fields) -> None:
        try:
            status, caller = fields.get("status"), fields.get("caller", "unknown")
            if status != 200:                    # a refusal, a 429, no answer: its own row, as before
                self._emit("kite_market_request", endpoint_family=fields["family"], status=status,
                           duration_ms=fields["duration_ms"], caller=caller,
                           **({"error_type": fields["error_type"]} if fields.get("error_type") else {}),
                           **{k: fields[k] for k in ("lane", "queue_wait_ms") if k in fields})
            key = (fields["family"], caller, fields.get("lane"))
            with self._lock:
                due = self._roll()
                row = self._group(self._calls, key)
                if row is not None:
                    row["calls"] += 1
                    row["statuses"][str(status)] = row["statuses"].get(str(status), 0) + 1
                    self._add(row, "duration_ms", fields.get("duration_ms"))
                    self._add(row, "queue_wait_ms", fields.get("queue_wait_ms"))
            self._write(due)
        except Exception as exc:   # noqa: BLE001 - telemetry must never fail a read-only market-data request
            log_suppressed("kite_use_count_failed", exc, kind="request")

    # ── one Kite-backed read ─────────────────────────────────────────────────────────────────────────────────────────
    def upstream(self, **fields) -> None:
        try:
            if fields.get("outcome") == "error":   # its own row, as before (the key says which read failed)
                self._emit("market_data_upstream", **fields)
            key = (fields.get("family"), fields.get("caller"), fields.get("outcome"))
            with self._lock:
                due = self._roll()
                row = self._group(self._reads, key)
                if row is not None:
                    row["reads"] += 1
                    self._add(row, "duration_ms", fields.get("duration_ms"))
                    self._add(row, "queue_wait_ms", fields.get("queue_wait_ms"))
                    age = fields.get("data_age_s")
                    if isinstance(age, (int, float)):
                        row["data_age_s_max"] = max(row.get("data_age_s_max") or 0.0, float(age))
            self._write(due)
        except Exception as exc:   # noqa: BLE001 - as above
            log_suppressed("kite_use_count_failed", exc, kind="upstream")

    def flush(self) -> None:
        """Write the open window now (shutdown, tests)."""
        try:
            with self._lock:
                due = self._take()
            self._write(due)
        except Exception as exc:   # noqa: BLE001 - as the reads: telemetry never fails the service
            log_suppressed("kite_use_count_failed", exc, kind="flush")

    # ── the window ───────────────────────────────────────────────────────────────────────────────────────────────────
    def _roll(self) -> list[tuple[str, dict]]:
        now = self._clock()
        if self._started is None:
            self._started = now
        if now - self._started < self._window_s:
            return []
        return self._take(now)

    def _take(self, now: float | None = None) -> list[tuple[str, dict]]:
        now = self._clock() if now is None else now
        seconds = round(now - self._started, 1) if self._started is not None else 0.0
        rows = [("kite_market_request_window", {"endpoint_family": family, "caller": caller, "lane": lane,
                                                "window_seconds": seconds, **self._shown(row)})
                for (family, caller, lane), row in self._calls.items()]
        rows += [("market_data_upstream_window", {"family": family, "caller": caller, "outcome": outcome,
                                                  "window_seconds": seconds, **self._shown(row)})
                 for (family, caller, outcome), row in self._reads.items()]
        self._calls, self._reads, self._started = {}, {}, now
        return rows

    def _write(self, rows: list[tuple[str, dict]]) -> None:
        for event, fields in rows:
            self._emit(event, **fields)

    @staticmethod
    def _group(groups: dict, key: tuple) -> dict | None:
        row = groups.get(key)
        if row is None and len(groups) < MAX_KEYS:   # distinct (family, caller, lane or outcome) groups of a window
            row = groups[key] = {"calls": 0, "reads": 0, "statuses": {}}
        return row

    @staticmethod
    def _add(row: dict, name: str, value) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            row[f"{name}_n"] = row.get(f"{name}_n", 0) + 1
            row[f"{name}_sum"] = row.get(f"{name}_sum", 0.0) + float(value)
            row[f"{name}_max"] = max(row.get(f"{name}_max", 0.0), float(value))

    @staticmethod
    def _shown(row: dict) -> dict:
        out = {"calls": row["calls"], "statuses": row["statuses"]} if row["calls"] else {"reads": row["reads"]}
        for name in ("duration_ms", "queue_wait_ms"):
            if row.get(f"{name}_n"):
                # named *_avg / *_max so no reader of single-call rows (data.duration_ms) mistakes a window for a call
                out[f"{name}_avg"] = round(row[f"{name}_sum"] / row[f"{name}_n"], 1)
                out[f"{name}_max"] = round(row[f"{name}_max"], 1)
        if "data_age_s_max" in row:
            out["data_age_s_max"] = round(row["data_age_s_max"], 1)
        return out
