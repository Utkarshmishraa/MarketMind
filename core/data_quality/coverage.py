"""Historical coverage report (master prompt 4.1): per symbol, sessions held, incomplete sessions and missing minutes,
judged against the effective-dated session schedule.

    python -m data_quality.coverage --history-dir replay_lab/data/minute_history/minute [--out report.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from data_quality.validate import parse_kite_ts, series_report


def file_report(path: Path) -> dict:
    meta = json.loads(path.read_text(encoding="utf-8"))
    kind = meta.get("kind") or "STOCK"
    stamps = []
    for row in meta.get("candles") or []:
        try:
            stamps.append(parse_kite_ts(row[0]))
        except (ValueError, TypeError, IndexError):
            continue
    rep = series_report(stamps, interval_minutes=1, kind=kind)
    worst = sorted(((d, s["missing"]) for d, s in rep["by_session"].items() if s["missing"]), key=lambda x: -x[1])[:3]
    return {"symbol": meta.get("symbol") or path.stem, "kind": kind, "from": meta.get("from"), "to": meta.get("to"),
            "sessions": rep["sessions"], "incomplete_sessions": rep["incomplete_sessions"],
            "duplicates": rep["duplicates"], "worst_sessions": worst,
            "refused_at_fetch": (meta.get("quality") or {}).get("refused")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--history-dir", required=True)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    files = sorted(Path(args.history_dir).glob("*.json"))
    rows = [file_report(p) for p in files]
    summary = {"symbols": len(rows), "sessions_max": max((r["sessions"] for r in rows), default=0),
               "symbols_with_incomplete_sessions": sum(1 for r in rows if r["incomplete_sessions"]),
               "incomplete_session_total": sum(r["incomplete_sessions"] for r in rows), "files": rows}
    text = json.dumps(summary, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "files"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
