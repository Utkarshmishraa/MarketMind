"""T-3365: the modelled-premium haircut split by what drives it. RESEARCH, a measurement: no setting changes, no Kite call.

The proof rule's haircut (backtest.yaml ``modelled_premium_benchmark``, T-3009) is ONE pooled figure (Rs 180 a trade,
6 Nov benchmark). This tool measures the same per-trade gap (model net - recorded net rupees, ``iv_benchmark.flip_one``:
the engine's own labeller on the same minutes and costs, the model at its configured IV) for every REAL_OPTION trade
of one or more trades files (deduplicated on family, contract, entry minute), and splits it by:

- the backtest row the proof rule reads (``FAMILY|SIDE``, the key of ``backtest_summary.summarize`` rows) and
  INDEX / STOCK,
- moneyness at the entry minute (``iv_benchmark.MONEYNESS``), calendar days to expiry (``iv_benchmark.DTE``),
- entry premium band (``PREMIUM_BANDS`` rupees),
- market direction: the row's own ``market_trend`` where the trades file carries it, else ``UNKNOWN``.

Per group: n, sessions, mean gap with its session-bootstrap 95 % interval (``study_common._paired_bootstrap``), the gap
as % of the entry premium value (entry x quantity), and ``basis`` MEASURED (n >= ``MIN_TRADES`` and sessions >=
``MIN_SESSIONS``) or THIN (labelled UNCALIBRATED by readers). ``--until`` drops every trade after that session (the
T-3011 forward test holds 5 - 24 Nov 2026 and T-3017 holds sessions from 5 Nov: use 2026-11-04 to read neither).

    python -m backtest.tools.haircut_split --trades A.jsonl[.gz] [--trades B.jsonl.gz] --root DATA --until 2026-11-04
        --out split.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from backtest.core import engine, load_config
from backtest.core.data import Cache, _read_candles, bars_from_kite, file_name
from backtest.tools import iv_benchmark as ivb
from backtest.tools.study_common import _paired_bootstrap

PREMIUM_BANDS = ((0.0, 10.0, "<10"), (10.0, 50.0, "10-50"), (50.0, 200.0, "50-200"), (200.0, math.inf, "200+"))
MIN_TRADES = 100      # T-3017 pre-registration's minimum development trades for a group's own figure
MIN_SESSIONS = 10     # fewer sessions than this: the bootstrap interval is not worth reading


def premium_band(price: float) -> str:
    return next(name for lo, hi, name in PREMIUM_BANDS if lo <= price < hi)


def _open(path: str):
    return gzip.open(path, "rt", encoding="utf-8") if path.endswith(".gz") else open(path, encoding="utf-8")


def read_rows(paths: list[str], until: date | None) -> list[dict]:
    """REAL_OPTION rows with a net, newest file first wins on (family, contract, entry_at)."""
    seen: dict[tuple, dict] = {}
    for path in reversed(paths):
        with _open(path) as handle:
            for line in handle:
                if '"REAL_OPTION"' not in line:
                    continue
                row = json.loads(line)
                if row.get("layer") != engine.REAL_OPTION or row.get("net_rupees") is None:
                    continue
                if until and date.fromisoformat(row["session"]) > until:
                    continue
                seen.setdefault((row["family"], row["contract"], row["entry_at"]), row)
    return sorted(seen.values(), key=lambda r: (r["symbol"], r["session"], r["entry_at"]))


def option_bars(ctx, contract: str) -> list:
    """The contract's recorded Kite minute bars; a volume copy stores the legacy file gzipped (<name>.json.gz)."""
    got = ctx.cache.option_minutes(contract)
    if got:
        return got
    path = ctx.cache.own / "options_minute" / f"{file_name(contract)}.json.gz"
    return bars_from_kite(_read_candles(path)) if path.is_file() else []


def keys_of(item: dict) -> list[str]:
    """The groups one trade counts in."""
    fam, kind = f"{item['family']}|{item['side']}", item["kind"]
    return ["ALL", f"row={fam}", f"kind={kind}", f"side={item['side']}", f"m={item['money']}",
            f"dte={item['dte']}", f"premium={item['premium']}", f"trend={item['trend']}",
            f"kind={kind}|m={item['money']}", f"kind={kind}|dte={item['dte']}",
            f"kind={kind}|premium={item['premium']}", f"kind={kind}|trend={item['trend']}"]


def group_stats(items: list[dict]) -> dict:
    diffs: dict[str, list[float]] = defaultdict(list)
    for i in items:
        diffs[i["session"]].append(i["gap"])
    mean, ci, p = _paired_bootstrap(dict(diffs))
    value = sum(i["premium_value"] for i in items)
    n, sessions = len(items), len(diffs)
    return {"n": n, "sessions": sessions, "mean_gap_rs": mean, "ci95_rs": list(ci) if ci else None, "p": p,
            "gap_pct_of_premium": round(100 * sum(i["gap"] for i in items) / value, 2) if value else None,
            "recorded_net_rs": round(sum(i["recorded"] for i in items), 2),
            "model_net_rs": round(sum(i["model"] for i in items), 2),
            "basis": "MEASURED" if n >= MIN_TRADES and sessions >= MIN_SESSIONS else "THIN"}


def measure(rows: list[dict], ctx) -> dict:
    items, skipped = [], defaultdict(int)
    und = None
    for n, row in enumerate(rows):
        if n % 100 == 0:
            print(f"progress {n}/{len(rows)}", file=sys.stderr, flush=True)
        if und is None or und.underlying != row["symbol"]:
            und = ivb._Underlying(ctx, row["symbol"])
        got = ivb.flip_one(ctx, row, und, option_bars(ctx, row["contract"]), scales=())
        if isinstance(got, str):
            skipped[got] += 1
            continue
        rec, mod = got["recorded"].get("net_rupees"), got["model"].get("net_rupees")
        if rec is None or mod is None:
            skipped["unlabelled on the matched minutes"] += 1
            continue
        session = date.fromisoformat(row["session"])
        entry_at = datetime.fromisoformat(row["entry_at"])
        spots = [b for ts, b in sorted(und.by_ts.get(session, {}).items()) if ts <= entry_at]
        if not spots:
            skipped["no underlying bar at the entry"] += 1
            continue
        money = ivb.moneyness_bucket(ivb.moneyness(spots[-1].close, float(row["strike"]), row["side"]))
        entry = float(row.get("entry") or row["planned_entry"])
        items.append({"session": row["session"], "family": row["family"], "side": row["side"],
                      "kind": ivb.kind_of(row["symbol"], ctx.config), "money": money,
                      "dte": ivb.dte_bucket(session, date.fromisoformat(row["expiry"])),
                      "premium": premium_band(entry), "trend": str(row.get("market_trend") or "UNKNOWN"),
                      "gap": mod - rec, "recorded": rec, "model": mod,
                      "premium_value": entry * float(row.get("quantity") or row.get("lot_size") or 1)})
    groups: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        for key in keys_of(item):
            groups[key].append(item)
    sessions = sorted({i["session"] for i in items})
    return {"label": "RESEARCH: model net - recorded net per REAL_OPTION trade (T-3365); no setting changed",
            "trades": len(items), "skipped": dict(skipped),
            "sessions": {"first": sessions[0] if sessions else None, "last": sessions[-1] if sessions else None,
                         "count": len(sessions)},
            "min_trades": MIN_TRADES, "min_sessions": MIN_SESSIONS,
            "groups": {k: group_stats(v) for k, v in sorted(groups.items())}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trades", action="append", required=True, help="a trades file (repeat; newest last)")
    parser.add_argument("--root", required=True)
    parser.add_argument("--until", type=date.fromisoformat)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    config = load_config()
    ctx = engine.Context(config, Cache(Path(args.root), config))
    report = measure(read_rows(args.trades, args.until), ctx)
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"trades": report["trades"], "skipped": report["skipped"], "sessions": report["sessions"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
