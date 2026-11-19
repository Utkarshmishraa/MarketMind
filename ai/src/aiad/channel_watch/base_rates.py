"""The channel's MEASURED record per setup bucket, from the R-117 audit store (aggregates only; no post text is kept).

A bucket is the setup the way the audit bucketed it: instrument type (index / stock), CE or PE, time-of-day band (minutes
from the cash open), days-to-expiry band (trading sessions, the session owner's count), reward:risk band (first target
against the stop, both from the post) and the underlying's 15-minute trend flag (EMA 9 against EMA 20 of the 15-minute
closes at the idea, aligned with the side, against it, or unknown). The edges of every band are UNCALIBRATED labels.

Two measured outcomes, always both shown (the channel's own priced posts, premium entries only; a trigger on the
underlying has no premium to judge):
- ``ended_up``: their last priced exit was above their entry (cost exit = not above);
- ``booked_up``: they booked or exited at a price above their entry at some point (the audit's "63 % wins" looked like this).
Each with its Wilson 95 % interval and the sample size; below ``min_sample`` the figure says "small sample".

Built by ``python -m aiad.channel_watch.base_rates build <audit dir> --out local-data/models/eval/channel_base_rates.json`` (the
folder the AI container already reads); without ``--out`` it is written where ``table_paths`` looks first.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

from aiad.channel_watch.contracts import IST
from aiad.intelligence.round3_metrics import wilson

SCHEMA = "aiad.channel.base_rates.v1"
DIMENSIONS = ("kind", "side", "time", "dte", "rr", "trend")
# coarsening order: every level drops the dimensions after its prefix (the finest that holds enough trades is shown)
LEVELS = (("all setup parts", DIMENSIONS), ("without the trend flag", DIMENSIONS[:5]), ("without trend and reward:risk", DIMENSIONS[:4]),
          ("instrument, side, time of day", DIMENSIONS[:3]), ("instrument and side", DIMENSIONS[:2]), ("every idea", ()))
BAND_NOTE = ("Band edges are UNCALIBRATED labels: time of day in minutes from the cash open (under 30, 30-119, 120-239, 240 and "
             "later), days to expiry in trading sessions (0-1, 2-4, 5 or more), reward:risk of the first target (under 1, 1 to 1.5, "
             "1.5 to 2, 2 or more).")


def min_sample() -> int:
    """The least trades a bucket needs before its rate is not called a small sample (AIAD_CHANNEL_MIN_SAMPLE, UNCALIBRATED)."""
    try:
        return max(5, min(1000, int(os.environ.get("AIAD_CHANNEL_MIN_SAMPLE", "30"))))
    except ValueError:
        return 30


def time_band(minutes: int | None) -> str:
    """Time-of-day band from minutes after the cash open."""
    if minutes is None:
        return "unknown"
    return "first 30 min" if minutes < 30 else "morning" if minutes < 120 else "midday" if minutes < 240 else "late"


def dte_band(sessions: int | None) -> str:
    """Days-to-expiry band from trading sessions to expiry."""
    if sessions is None:
        return "unknown"
    return "0-1 sessions" if sessions <= 1 else "2-4 sessions" if sessions <= 4 else "5+ sessions"


def rr_band(entry: float | None, stop: float | None, first_target: float | None) -> str:
    """Reward:risk band of a priced premium entry (first target against the stop)."""
    if not entry or stop is None or first_target is None or entry <= stop or first_target <= entry:
        return "unknown"
    ratio = (first_target - entry) / (entry - stop)
    return "under 1" if ratio < 1 else "1 to 1.5" if ratio < 1.5 else "1.5 to 2" if ratio < 2 else "2 or more"


def trend_flag(up: bool | None, side: str) -> str:
    """aligned / against / unknown: the 15-minute trend (EMA 9 above EMA 20 = up) against the side (CE wants up, PE down)."""
    if up is None:
        return "unknown"
    return "aligned" if (up and side == "CE") or (not up and side == "PE") else "against"


def bucket(*, is_index: bool, side: str, minutes: int | None, sessions: int | None, entry: float | None, stop: float | None,
           first_target: float | None, trend: str) -> dict[str, str]:
    """The setup bucket of one idea (all six parts, text)."""
    return {"kind": "index" if is_index else "stock", "side": side, "time": time_band(minutes), "dte": dte_band(sessions),
            "rr": rr_band(entry, stop, first_target), "trend": trend}


def outcomes(trade: dict[str, Any]) -> tuple[bool | None, bool | None]:
    """(ended_up, booked_up) of one audit trade; None when the trade cannot be judged (no premium entry or no priced exit)."""
    entry = trade.get("entry")
    if trade.get("entry_type") != "at_price" or not entry or entry <= 0 or trade.get("action") == "SELL":
        return None, None
    prices = [p for p in [trade.get("close_price")] + [x.get("price") for x in trade.get("partials") or []]
              + [x.get("price") for x in trade.get("target_hits") or []] if p is not None]
    outcome = str(trade.get("outcome") or "")
    final = trade.get("close_price")
    ended = (final > entry) if final is not None else (False if outcome in ("cost exit", "partial then cost exit") else None)
    booked = (max(prices) > entry) if prices else None
    return ended, booked


def build_table(trades: list[dict[str, Any]], context: dict[str, dict[str, Any]], clock: Any, source: str) -> dict[str, Any]:
    """Count every audit trade into its bucket. ``context``: audit id -> its underlying_context (trend), ``clock``: the
    session owner's clock (minutes from open, sessions to expiry)."""
    cells: Counter = Counter()
    seen = 0
    for t in trades:
        if t.get("side") not in ("CE", "PE"):
            continue
        ended, booked = outcomes(t)
        if ended is None and booked is None:
            continue
        seen += 1
        at = datetime.fromisoformat(t["idea_time"]).astimezone(IST)
        opened = clock.session_open(at.date(), any_day=True)
        minutes = int((at - opened).total_seconds() // 60) if opened else None
        sessions = None
        if t.get("expiry"):
            sessions = clock.sessions_to(at.date(), date.fromisoformat(t["expiry"]))
        ctx = context.get(t["id"]) or {}
        up = ctx.get("ema15_up") if ctx.get("status") == "ok" else None
        b = bucket(is_index=bool(t.get("is_index")), side=t["side"], minutes=minutes, sessions=sessions, entry=t.get("entry"),
                   stop=t.get("stop"), first_target=(t.get("targets") or [None])[0], trend=trend_flag(up, t["side"]))
        key = "|".join(b[d] for d in DIMENSIONS)
        cells[(key, "n_ended")] += ended is not None
        cells[(key, "up_ended")] += bool(ended)
        cells[(key, "n_booked")] += booked is not None
        cells[(key, "up_booked")] += bool(booked)
    rows: dict[str, dict[str, int]] = {}
    for (key, what), n in cells.items():
        rows.setdefault(key, {})[what] = n
    return {"schema": SCHEMA, "built_at": datetime.now(IST).isoformat(timespec="seconds"), "source": source,
            "basis": "the channel's own posts, premium entries only (R-117 audit store); aggregates, no post text",
            "trades_counted": seen, "band_note": BAND_NOTE, "dimensions": list(DIMENSIONS), "cells": rows}


def _sum(table: dict[str, Any], want: dict[str, str]) -> dict[str, int]:
    out = {"n_ended": 0, "up_ended": 0, "n_booked": 0, "up_booked": 0}
    for key, c in table.get("cells", {}).items():
        parts = dict(zip(DIMENSIONS, key.split("|")))
        if all(parts[d] == v for d, v in want.items()):
            for k in out:
                out[k] += c.get(k, 0)
    return out


def _rate(up: int, n: int, small_below: int) -> dict[str, Any]:
    return {"n": n, "up": up, "rate": round(up / n, 4) if n else None, "ci95": wilson(up, n), "small_sample": n < small_below}


def lookup(table: dict[str, Any] | None, b: dict[str, str]) -> dict[str, Any]:
    """The channel's measured record for bucket ``b``: every level from the finest to every idea, and the ``shown`` one (the
    finest level whose both outcomes have at least min_sample trades; else the largest level, labelled a small sample)."""
    floor = min_sample()
    if not table or not table.get("cells"):
        return {"state": "NOT_BUILT", "label": "UNCALIBRATED", "reason": "no measured record is built yet: run the base-rate build on the audit store"}
    levels = []
    for name, dims in LEVELS:
        c = _sum(table, {d: b[d] for d in dims})
        levels.append({"level": name, "dimensions": list(dims), "bucket": {d: b[d] for d in dims},
                       "ended_up": _rate(c["up_ended"], c["n_ended"], floor), "booked_up": _rate(c["up_booked"], c["n_booked"], floor)})
    shown = next((l for l in levels if l["ended_up"]["n"] >= floor and l["booked_up"]["n"] >= floor), None)
    small = shown is None
    if small:
        shown = max(levels, key=lambda l: l["ended_up"]["n"])
    return {"state": "OK", "label": "UNCALIBRATED", "measured_on": table.get("source"), "built_at": table.get("built_at"),
            "basis": table.get("basis"), "band_note": table.get("band_note"), "min_sample": floor, "bucket": b,
            "levels": levels, "shown": shown, "small_sample": small,
            "words": f"measured on the channel's own posts, not a forecast; {BAND_NOTE}"}


def table_paths() -> list[Path]:
    """Where a built table may live, first found wins: AIAD_CHANNEL_BASE_RATES, then the host-written read-only eval folder the AI
    container already mounts (AIAD_MODEL_EVAL_DIR: local-data/models/eval on the host, aggregates only), then the ai data folder."""
    out: list[Path] = []
    override = os.environ.get("AIAD_CHANNEL_BASE_RATES", "").strip()
    if override:
        out.append(Path(override))
    eval_dir = os.environ.get("AIAD_MODEL_EVAL_DIR", "").strip()
    if eval_dir:
        out.append(Path(eval_dir) / "channel_base_rates.json")
    from aiad.storage.db import default_data_dir
    out.append(default_data_dir() / "channel_base_rates.json")
    return out


def table_path() -> Path:
    """The file a build writes by default: the first place of ``table_paths``."""
    return table_paths()[0]


def load_table(path: Path | None = None) -> dict[str, Any] | None:
    """The built table, or None (not built, unreadable or another schema)."""
    for candidate in [path] if path else table_paths():
        try:
            table = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(table, dict) and table.get("schema") == SCHEMA:
            return table
    return None


def build_from_audit(audit_dir: Path, clock: Any, out: Path | None = None) -> dict[str, Any]:
    """Read trades.json and verified.json of the audit store, count them into buckets and write the table."""
    trades = json.loads((audit_dir / "trades.json").read_text(encoding="utf-8"))
    verified = json.loads((audit_dir / "verified.json").read_text(encoding="utf-8"))["rows"]
    context = {r["id"]: r.get("underlying_context") or {} for r in verified}
    table = build_table(trades, context, clock, f"R-117 audit store, {len(trades)} trades")
    target = out or table_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(table, sort_keys=True), encoding="utf-8")
    return table


def main(argv: list[str] | None = None) -> int:
    """``build <audit dir> [--out FILE]``: write the base-rate table. Needs shared.session on the path (core/ on PYTHONPATH)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 2 or args[0] != "build":
        print("usage: python -m aiad.channel_watch.base_rates build <audit dir> [--out FILE]", file=sys.stderr)
        return 2
    from aiad.channel_watch.window import Clock
    out = Path(args[args.index("--out") + 1]) if "--out" in args else None
    table = build_from_audit(Path(args[1]), Clock(), out)
    print(f"built {table['trades_counted']} judged trades into {len(table['cells'])} buckets -> {out or table_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
