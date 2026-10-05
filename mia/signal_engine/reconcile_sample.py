"""Engine bars versus Kite candles: the 30-minute reconcile SAMPLE report (T-281, design 3.5 / ``reconcile:`` block).

``compare_bar_sets`` is pure: it takes two sets of 1-minute bars (the engine's own and Kite's) and says how far they differ. It
never calls Kite, never writes anything and never changes a bar; ``bars.reconcile`` (the per-symbol comparison used by the
back-fill) does the minute-by-minute work. The live wiring (``Engine.reconcile_sample``, ``reconcile.live_enabled``, default OFF)
only feeds it the engine's own REST candle helper and keeps the last summary for /health; stored data is never replaced by it.

CLI (offline, two files, no network):

    python -m signal_engine.reconcile_sample --engine engine_bars.json --kite kite_candles.json [--out report.json]

Each file maps ``SYMBOL -> [[ts, o, h, l, c, v], ...]`` (Kite candle layout) or is one minute-history file
(``{"symbol": ..., "candles": [...]}``). Exit code 0 = compared (differences are reported, not failed), 1 = ``--fail-on-mismatch``
and a difference exists, 2 = unreadable input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .bars import reconcile, to_ist
from .types import Bar

TOP_EXAMPLES = 5


def pick_sample(symbols: Sequence[str], n: int, day: str, slot: int) -> list[str]:
    """Deterministic, rotating sample of ``n`` symbols: every ``slot`` (e.g. each 30-minute window) picks another set, so the whole
    universe is covered over a day instead of the same 20 symbols being checked every time. ``n <= 0`` -> none."""
    if n <= 0:
        return []
    keyed = sorted(set(symbols), key=lambda s: (hashlib.sha256(f"{day}|{slot}|{s}".encode()).hexdigest(), s))
    return keyed[: int(n)]


def _worst_pct(live: Bar, hist: Bar) -> float:
    worst = 0.0
    for a, b in ((live.o, hist.o), (live.h, hist.h), (live.l, hist.l), (live.c, hist.c), (float(live.v), float(hist.v))):
        if b:
            worst = max(worst, abs(a - b) / abs(b) * 100.0)
        elif a:
            worst = float("inf")
    return worst


def compare_bar_sets(engine: Mapping[str, Sequence[Bar]], kite: Mapping[str, Sequence[Bar]], *, tolerance_pct: float = 0.05,
                     volume_tolerance_pct: float = 2.0, upto: Optional[datetime] = None) -> dict:
    """Compare the engine's 1m bars with Kite's for every symbol present in ``kite``. Pure.

    Per symbol: ``compared`` minutes judged (those present in Kite's set, before ``upto``), ``matched``, ``mismatched`` (outside
    the price / volume tolerance), ``missing_in_engine`` (Kite has the minute, the engine does not) and the mismatching minutes with
    the reason letters (o/h/l/c/v). ``status`` of the whole report: ``NO_DATA`` (nothing compared), ``OK`` (all within tolerance and
    nothing missing) or ``MISMATCH``. Symbols the engine has no bars for at all are listed under ``engine_missing_symbols``."""
    rows: list[dict] = []
    examples: list[dict] = []
    totals = {"compared": 0, "matched": 0, "mismatched": 0, "missing_in_engine": 0}
    fields: dict[str, int] = {}
    missing_symbols: list[str] = []
    for sym in sorted(kite):
        hist = list(kite[sym])
        live = list(engine.get(sym, ()))
        if not live:
            missing_symbols.append(sym)
        rec = reconcile(live, hist, tolerance_pct, volume_tolerance_pct, upto)
        row = {"symbol": sym, "compared": rec.matched + len(rec.mismatches) + len(rec.backfill), "matched": rec.matched,
               "mismatched": len(rec.mismatches), "missing_in_engine": len(rec.backfill),
               "mismatches": [{"ts": to_ist(lv.ts_open).strftime("%H:%M"), "reason": why} for lv, _h, why in rec.mismatches]}
        rows.append(row)
        for k in ("compared", "matched", "mismatched", "missing_in_engine"):
            totals[k] += row[k]
        for lv, h, why in rec.mismatches:
            for letter in why.split(","):
                fields[letter] = fields.get(letter, 0) + 1
            examples.append({"symbol": sym, "ts": to_ist(lv.ts_open).strftime("%H:%M"), "reason": why,
                             "engine": [lv.o, lv.h, lv.l, lv.c, lv.v], "kite": [h.o, h.h, h.l, h.c, h.v],
                             "worst_pct": round(_worst_pct(lv, h), 4)})
    examples.sort(key=lambda e: (-e["worst_pct"], e["symbol"], e["ts"]))
    if totals["compared"] == 0:
        status = "NO_DATA"
    else:
        status = "OK" if totals["mismatched"] == 0 and totals["missing_in_engine"] == 0 else "MISMATCH"
    rate = (totals["mismatched"] + totals["missing_in_engine"]) / totals["compared"] if totals["compared"] else None
    return {"status": status, "symbols": len(rows), "tolerance_pct": tolerance_pct, "volume_tolerance_pct": volume_tolerance_pct,
            **totals, "difference_rate": None if rate is None else round(rate, 6), "mismatch_fields": dict(sorted(fields.items())),
            "engine_missing_symbols": missing_symbols, "worst": examples[:TOP_EXAMPLES], "per_symbol": rows}


def summary(report: dict) -> dict:
    """The small form kept for /health and the log event (no per-minute detail)."""
    keys = ("status", "symbols", "compared", "matched", "mismatched", "missing_in_engine", "difference_rate")
    return {k: report[k] for k in keys}


# --- CLI ---------------------------------------------------------------------------------------------------------------------
def _load(path: Path, source: str) -> dict[str, list[Bar]]:
    from .warmup import _candles_to_bars
    data: Any = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "candles" in data:
        data = {str(data.get("symbol") or Path(path).stem): data["candles"]}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping SYMBOL -> candles")
    return {sym: _candles_to_bars(sym, candles, source) for sym, candles in data.items()}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Compare engine 1m bars with Kite candles (offline, two files; no network).")
    ap.add_argument("--engine", required=True, help="the engine's bars (SYMBOL -> candles JSON)")
    ap.add_argument("--kite", required=True, help="Kite's candles for the same minutes (SYMBOL -> candles JSON)")
    ap.add_argument("--tolerance-pct", type=float, help="price tolerance (default: reconcile.tolerance_pct of signal_engine.yaml)")
    ap.add_argument("--volume-tolerance-pct", type=float, help="volume tolerance (default: reconcile.volume_tolerance_pct)")
    ap.add_argument("--config", help="signal_engine.yaml for the default tolerances")
    ap.add_argument("--out", help="write the full JSON report here (default: print the summary and the worst examples)")
    ap.add_argument("--fail-on-mismatch", action="store_true")
    args = ap.parse_args(argv)
    try:
        tol, vtol = args.tolerance_pct, args.volume_tolerance_pct
        if tol is None or vtol is None:
            from .config import load_config
            rc = load_config(args.config).reconcile
            tol = rc.tolerance_pct if tol is None else tol
            vtol = rc.volume_tolerance_pct if vtol is None else vtol
        report = compare_bar_sets(_load(Path(args.engine), "TICKS"), _load(Path(args.kite), "HIST"),
                                  tolerance_pct=float(tol), volume_tolerance_pct=float(vtol))
    except Exception as exc:
        print(f"cannot compare: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({**summary(report), "worst": report["worst"], "engine_missing_symbols": report["engine_missing_symbols"]},
                     indent=2, sort_keys=True))
    return 1 if args.fail_on_mismatch and report["status"] == "MISMATCH" else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
