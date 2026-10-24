"""T-491: the evening budget report. How fast did each service answer its reads during one IST session day, against the
per-service p95 budget in mia/config/ui/perf-budget.json (`apiP95Ms`, the same number the release gate's T-1515
endpoint test uses)?

    python -m orchestrator.budget_report --session YYYY-MM-DD [--db PATH] [--out DIR]

Reads the Operations collector's `http_request` rows of that day from orchestrator-observability.sqlite3 (next to the
trading database; read only) and writes `budget-<session>.json` into `$MIA_BUDGET_REPORT_DIR` (T-1640, deployed: the
jobs-owned volume) or else `<db folder>/budget_reports`. Only GET requests count,
streaming answers and the /health probes do not. Fast successful GETs are recorded for a fraction only (each kept row
carries its `sampled` rate, market_observability.client), so every row is weighted 1 / rate: an unweighted p95 would
be too slow. A service with no recorded read that day says NO DATA, never WITHIN. Runs as the `budget_report` jobs
batch (mia/config/batches.yaml); local data only, no Kite, never an order.

Exit codes: 0 report written, 2 the observability database or the budget file is missing (configuration; not retried).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
BUDGET_FILE = Path(__file__).resolve().parents[1] / "config" / "ui" / "perf-budget.json"
EXIT_CONFIG_ERROR = 2
# Operations service id -> the perf-budget.json apiP95Ms key (the service names in deploy/docker/services.json)
SERVICES = {"ORCHESTRATOR": "decisions", "INSIGHT_DATA": "market-data", "TRACKER": "trades", "SERVER": "server"}
TOP_PATHS = 5
MIN_PATH_READS = 20     # a path needs this many (weighted) reads before its own p95 is listed as over budget

_ROWS = """
SELECT service, json_extract(payload, '$.data.path'), json_extract(payload, '$.data.duration_ms'),
       json_extract(payload, '$.data.sampled')
FROM operational_events
WHERE event = 'http_request' AND timestamp >= ? AND timestamp < ?
  AND json_valid(payload) AND json_extract(payload, '$.data.method') = 'GET'
  AND COALESCE(json_extract(payload, '$.data.streaming'), 0) IN (0, 'false')
  AND typeof(json_extract(payload, '$.data.duration_ms')) IN ('integer', 'real')
"""


def day_window(session: date, now: datetime | None = None) -> tuple[datetime, datetime]:
    """The IST calendar day of the session in UTC, cut at `now` when the day is not over yet."""
    start = datetime.combine(session, dtime(0, 0), IST).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return start, min(end, max(start, now))


def weighted_p95(samples: list[tuple[float, float]]) -> float | None:
    """p95 of (duration_ms, weight) pairs: the smallest duration whose cumulative weight reaches 95 % of the total."""
    total = sum(w for _, w in samples)
    if total <= 0:
        return None
    need, seen = 0.95 * total, 0.0
    for duration, weight in sorted(samples):
        seen += weight
        if seen >= need - 1e-9:
            return round(duration, 1)
    return round(max(d for d, _ in samples), 1)


def _weight(sampled) -> float:
    try:
        rate = float(sampled)
    except (TypeError, ValueError):
        return 1.0                      # no `sampled` field: the row was always kept
    return 1.0 / rate if 0 < rate < 1 else 1.0


def build(rows, budgets: dict[str, float], session: str, window: tuple[datetime, datetime]) -> dict:
    """The report from (service, path, duration_ms, sampled) rows. Pure."""
    per: dict[str, dict[str, list[tuple[float, float]]]] = {name: {} for name in SERVICES.values()}
    for service, path, duration, sampled in rows:
        name = SERVICES.get(str(service))
        path = str(path or "?")
        if name is None or path.startswith("/health"):
            continue
        per[name].setdefault(path, []).append((float(duration), _weight(sampled)))
    services = []
    for name in SERVICES.values():
        budget = budgets.get(name)
        paths = per[name]
        samples = [s for rows_ in paths.values() for s in rows_]
        p95 = weighted_p95(samples)
        verdict = "NO DATA" if p95 is None else "NOT BUDGETED" if budget is None else "WITHIN" if p95 <= budget else "OVER"
        slow = []
        if budget is not None:
            for path, rows_ in paths.items():
                path_p95 = weighted_p95(rows_)
                reads = sum(w for _, w in rows_)
                if path_p95 is not None and reads >= MIN_PATH_READS and path_p95 > budget:
                    slow.append({"path": path, "p95_ms": path_p95, "reads": round(reads)})
            slow.sort(key=lambda r: -r["p95_ms"])
        services.append({"service": name, "budget_p95_ms": budget, "p95_ms": p95, "verdict": verdict,
                         "reads": round(sum(w for _, w in samples)), "recorded_rows": len(samples),
                         "slow_paths": slow[:TOP_PATHS]})
    over = [s["service"] for s in services if s["verdict"] == "OVER"]
    nodata = [s["service"] for s in services if s["verdict"] == "NO DATA"]
    return {"format": "marketmind-budget-report/1", "session": session,
            "window_utc": [window[0].isoformat(), window[1].isoformat()],
            "budget_source": "mia/config/ui/perf-budget.json apiP95Ms",
            "basis": "GET reads, /health and streaming excluded, sampled rows weighted 1/rate",
            "verdict": "OVER" if over else "NO DATA" if len(nodata) == len(services) else "WITHIN",
            "over": over, "no_data": nodata, "services": services}


def summary(report: dict) -> str:
    parts = []
    for s in report["services"]:
        if s["p95_ms"] is None:
            parts.append(f"{s['service']} no data")
        else:
            parts.append(f"{s['service']} p95 {s['p95_ms']:g} ms / {s['budget_p95_ms']} ms {s['verdict']}")
    return f"budget report {report['session']}: {report['verdict']} ({'; '.join(parts)})"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="T-491 evening budget report (read-only; never an order).")
    parser.add_argument("--session", required=True, help="IST session date YYYY-MM-DD")
    parser.add_argument("--db", default=None, help="trading database (default: ORCHESTRATOR_DB_PATH or "
                                                   "orchestrator/data/orchestrator.sqlite3)")
    parser.add_argument("--out", default=None, help="report folder (default: $MIA_BUDGET_REPORT_DIR or <db folder>/budget_reports)")
    args = parser.parse_args(argv)
    session = date.fromisoformat(args.session)
    db = Path(args.db or os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
              or Path(__file__).resolve().parent / "data" / "orchestrator.sqlite3")
    from orchestrator.side_stores import observability_store, side_path, OBSERVABILITY
    if not side_path(db, OBSERVABILITY).is_file():
        print(f"CONFIG: observability database not found: {side_path(db, OBSERVABILITY)}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    try:
        budgets = {k: float(v) for k, v in json.loads(BUDGET_FILE.read_text(encoding="utf-8"))["apiP95Ms"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"CONFIG: budget file unreadable: {BUDGET_FILE} ({type(exc).__name__})", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    window = day_window(session)
    with observability_store(db).connect() as conn:
        rows = conn.execute(_ROWS, (window[0].isoformat(), window[1].isoformat())).fetchall()
    report = build(rows, budgets, session.isoformat(), window)
    out = Path(args.out or os.getenv("MIA_BUDGET_REPORT_DIR", "").strip() or db.parent / "budget_reports")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"budget-{session.isoformat()}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    tmp.replace(target)
    print(summary(report) + f" -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
