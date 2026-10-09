"""T-643 / P0: parity check of our 15-minute NIFTY values against the user's Kite chart.

Prints, for every 15-minute candle of one session, the candle (O/H/L/C) and OUR EMA(44) and ATR(14) exactly as the
shadow rules compute them (the engine's bar builder ``bars.aggregate`` + streaming ``IndicatorSeries``: SMA-seeded EMA,
Wilder ATR), plus the V1 inputs (body / previous ATR, close location, EMA change over 3 candles). A last column checks
the same EMA/ATR against the hand-checked T-634 reference functions (``replay_lab/tools/user_conditions_study``).
Read only: a local minute-history file, no Kite call, no write.

    cd mia && /opt/mia/.venv/bin/python -m signal_engine.user_rules.parity --date 2026-10-09
    ... --symbol "NIFTY 50" --times 10:00,11:15 --history /path/NIFTY\\ 50.json --json

Compare EMA44 and ATR14 with the Kite chart (15-minute NIFTY 50, EMA 44 on close, ATR 14) on the SAME candles,
labelled by their START time as Kite does. Differences come from history depth (EMA seeding fades after about 3-4 x
44 candles) or a different ATR smoothing on the chart (Wilder/RMA here).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Optional, Sequence

from .. import bars as bars_mod
from ..indicators import IndicatorSeries

IST = bars_mod.IST


def parity_rows(bars_1m: Sequence, day: date, ema_len: int = 44, atr_len: int = 14, slope_bars: int = 3,
                reference: bool = True) -> list[dict]:
    """One dict per CLOSED 15-minute candle of ``day``, indicators computed on the continuous series before it."""
    b15 = bars_mod.aggregate(bars_1m, "15m", include_partial=False)
    if not b15:
        return []
    series = IndicatorSeries("15m", (ema_len,), 14, atr_len, 20, 3, keep=len(b15) + 1)
    series.seed(b15)
    snaps = series.snapshots(len(b15))
    ref_ema = ref_atr = None
    if reference:
        try:
            from orchestrator.ideas.series import Bar as RBar
            from replay_lab.tools import user_conditions_study as ref
            rb = [RBar(b.ts_open, b.o, b.h, b.l, b.c, b.v) for b in b15]
            ref_ema, ref_atr = ref.ema([b.c for b in b15], ema_len), ref.atr(rb, atr_len)
        except Exception:                                   # the reference is a cross-check only
            ref_ema = ref_atr = None
    field = {9: "ema9", 21: "ema21", 44: "ema44", 200: "ema200"}[ema_len]
    out = []
    for i, (b, s) in enumerate(zip(b15, snaps)):
        if b.ts_open.astimezone(IST).date() != day:
            continue
        e = getattr(s, field)
        prev_atr = snaps[i - 1].atr14 if i > 0 else None
        e_then = getattr(snaps[i - slope_bars], field) if i >= slope_bars else None
        rng = b.h - b.l
        row = {"start": b.ts_open.astimezone(IST).strftime("%H:%M"),
               "end": bars_mod.bucket_end(b.ts_open, "15m").astimezone(IST).strftime("%H:%M"),
               "open": b.o, "high": b.h, "low": b.l, "close": b.c,
               f"ema{ema_len}": None if e is None else round(e, 2),
               f"atr{atr_len}": None if s.atr14 is None else round(s.atr14, 2),
               "atr_prev": None if prev_atr is None else round(prev_atr, 2),
               "body_atr_prev": None if not prev_atr else round((b.c - b.o) / prev_atr, 3),
               "close_location_pct": None if rng <= 0 else round((b.c - b.l) / rng * 100, 1),
               f"ema_change_{slope_bars}": None if e is None or e_then is None else round(e - e_then, 2),
               "warm": s.warm, "candles_before": i}
        if ref_ema is not None and ref_atr is not None:
            de = None if e is None or ref_ema[i] is None else abs(e - ref_ema[i])
            da = None if s.atr14 is None or ref_atr[i] is None else abs(s.atr14 - ref_atr[i])
            row["ref_max_abs_diff"] = None if de is None or da is None else float(f"{max(de, da):.2e}")
        out.append(row)
    return out


def _load(symbol: str, day: date, history: Optional[Path], sessions: int) -> list:
    from ..config import MIA_ROOT
    from ..store import safe_symbol
    from ..warmup import load_minute_history
    path = history or (MIA_ROOT / "replay_lab" / "data" / "minute_history" / "minute" / f"{safe_symbol(symbol)}.json")
    store_root = None
    if history is None:                         # the engine's own files: also its Parquet store for missing sessions
        try:
            from ..config import load_config
            store_root = load_config().data_root
        except Exception:
            pass
    return load_minute_history(Path(path), day + timedelta(days=1), sessions, store_root)


def _fmt(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="P0 parity: our 15m EMA/ATR/candles vs your Kite chart (read only)")
    ap.add_argument("--date", required=True, help="session date YYYY-MM-DD")
    ap.add_argument("--symbol", default="NIFTY 50")
    ap.add_argument("--history", type=Path, default=None, help="minute-history JSON (default: the engine's file)")
    ap.add_argument("--sessions", type=int, default=30, help="prior sessions loaded for the warm-up (default 30)")
    ap.add_argument("--times", default="", help="only these candle START times, e.g. 10:00,11:15")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    day = date.fromisoformat(a.date)
    rows = parity_rows(_load(a.symbol, day, a.history, a.sessions), day)
    if a.times:
        want = {t.strip() for t in a.times.split(",") if t.strip()}
        rows = [r for r in rows if r["start"] in want]
    if a.json:
        print(json.dumps({"symbol": a.symbol, "date": a.date, "rows": rows}, indent=1))
        return 0 if rows else 1
    if not rows:
        print(f"no closed 15-minute candles for {a.symbol} on {a.date} in the history (is the session in the file?)")
        return 1
    cols = list(rows[0].keys())
    print(f"{a.symbol} 15-minute candles on {a.date} (start time as on Kite). EMA = SMA-seeded EMA of closes; ATR = Wilder.")
    print(" | ".join(cols))
    for r in rows:
        print(" | ".join(_fmt(r.get(c)) for c in cols))
    cold = [r["start"] for r in rows if not r["warm"]]
    if cold:
        print(f"WARNING: indicators not warm (fewer than 132 candles before) at {', '.join(cold)}: load more --sessions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
