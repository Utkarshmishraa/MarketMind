"""T-3480: what one backtest pool worker holds, measured on a synthetic data root (no production data, no Kite).

Builds (once) a deterministic data root under ``--root``: ``--years`` of 1-minute, 5-minute and daily bars for NIFTY 50,
one stock (AAA, also an F&O underlying) and INDIA VIX, in the backtest's own yearly gzip store, plus ``--snapshots``
daily NFO catalogue snapshots of ~90k contracts each (the size of the real ones). Then, in a fresh process, it runs what
a pool worker runs (``incremental.init_worker`` and ``run_unit``) for the F&O units NIFTY and AAA at 5minute + minute
(MODELLED) and the EQUITY unit AAA, and prints the process's peak resident memory (ru_maxrss) after each unit and a
sha256 digest of every unit's trades, rejected candidates, NOT_EVALUATED rows and parts, so two code versions can be
compared for both memory and identical results.

    python -m backtest.tools.worker_memory --root /var/tmp/worker-memory          # from core/, Linux (WSL)

``backtest.yaml parallel.worker_memory_mb`` is set from this tool's result (see the comment there). Read-only for the
replay; it writes only under ``--root``.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import random
import subprocess
import sys
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path

END = date(2026, 11, 12)
TASKS = (("FO", "NIFTY", ["5minute", "minute"], ["MODELLED"]),
         ("FO", "AAA", ["5minute", "minute"], ["MODELLED"]),
         ("EQ", "AAA"))
SERIES = (("NIFTY 50", 8000.0, False, "CM_NONCAS"), ("AAA", 500.0, True, "CM_CAS"),
          ("INDIA VIX", 15.0, False, "CM_NONCAS"))   # (symbol, first price, volume, session segment)


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S+0530")


def sessions(years: float, end: date = END) -> list[date]:
    """The days that are or may be exchange sessions (shared.session.may_be_session) over ``years`` up to ``end``."""
    import shared.session
    out, day = [], end - timedelta(days=round(365 * years))
    while day <= end:
        if shared.session.may_be_session(day):
            out.append(day)
        day += timedelta(days=1)
    return out


def _write_gz(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=1) as handle:
        json.dump(payload, handle)


def build(root: Path, years: float = 10.0, snapshots: int = 20, names: int = 200, per_name: int = 450,
          end: date = END) -> None:
    """The synthetic data root (deterministic random walks, one 1-minute bar per minute of each session's continuous
    window in the session schedule: shared.session); skipped when built."""
    import shared.session
    from shared.session import IST
    schedule = shared.session.load()
    root = Path(root)
    if (root / "built.json").is_file():
        return
    days = sessions(years, end)
    for symbol, base, volume, segment in SERIES:
        rng = random.Random(sum(map(ord, symbol)) * 7919)
        price = base
        minute: dict[int, list] = {}
        five: dict[int, list] = {}
        daily: dict[int, list] = {}
        for s in days:
            o = hi = lo = price
            vd = 0
            bucket: list = []
            drift = rng.choice([-1, 0, 1, 1, 2]) * price * 0.00002
            opened = datetime.combine(s, shared.session.grid_open(s, segment, schedule), IST)
            for k in range(schedule.session_minutes(s, segment, any_day=True) or 0):
                start = opened + timedelta(minutes=k)
                c = max(1.0, price + drift + rng.gauss(0, price * 0.0008))
                h = max(price, c) + abs(rng.gauss(0, price * 0.0003))
                low = min(price, c) - abs(rng.gauss(0, price * 0.0003))
                v = int(20000 + rng.random() * 80000) if volume else 0
                row = [_stamp(start), round(price, 2), round(h, 2), round(low, 2), round(c, 2), v]
                minute.setdefault(s.year, []).append(row)
                if k % 5 == 0:
                    bucket = list(row)
                    five.setdefault(s.year, []).append(bucket)
                else:
                    bucket[2], bucket[3], bucket[4] = max(bucket[2], row[2]), min(bucket[3], row[3]), row[4]
                    bucket[5] += v
                hi, lo, vd, price = max(hi, h), min(lo, low), vd + v, c
            daily.setdefault(s.year, []).append([_stamp(datetime.combine(s, time.min, IST)), round(o, 2),
                                                 round(hi, 2), round(lo, 2), round(price, 2), vd])
        folder = symbol.replace(" ", "_")
        for kind, by_year in (("minute", minute), ("5minute", five), ("day", daily)):
            if symbol == "INDIA VIX" and kind != "day":
                continue
            for year, rows in by_year.items():
                _write_gz(root / "backtest" / kind / folder / f"{year}.json.gz", {"candles": rows})
    catalogue = root / "catalogue"
    (catalogue / "snapshots").mkdir(parents=True, exist_ok=True)
    current = [{"tradingsymbol": "NIFTY26DEC24000CE", "instrument_token": 1, "name": "NIFTY", "expiry": "2026-12-29",
                "strike": 24000.0, "option_type": "CE", "lot_size": 75},
               {"tradingsymbol": "AAA26DEC500CE", "instrument_token": 2, "name": "AAA", "expiry": "2026-12-29",
                "strike": 500.0, "option_type": "CE", "lot_size": 500}]
    (catalogue / "nfo_options.json").write_text(json.dumps({"fetched_at": "2026-10-14T00:00:00+00:00",
                                                            "rows": current}), encoding="utf-8")
    (catalogue / "nifty_total_market.json").write_text(json.dumps(
        {"fetched_at": "2016-01-01T00:00:00+00:00", "rows": [{"symbol": "AAA", "industry": "Test"}]}), encoding="utf-8")
    day = date(2026, 10, 14)   # the first real NFO snapshot; one a session after it, almost all contracts repeated
    for n in range(snapshots):
        rows = []
        for u in ["NIFTY", "AAA"] + [f"S{i:03d}" for i in range(names - 2)]:
            for k in range(per_name):
                expiry = date(2026, 11 + (k % 2), 24 + (k % 3)).isoformat()
                strike = 100.0 + 5 * (k // 2) + (n if k % 50 == 0 else 0)
                side = "CE" if k % 2 else "PE"
                rows.append({"tradingsymbol": f"{u}{expiry}{strike:g}{side}",
                             "instrument_token": sum(map(ord, u)) * 1000 + k, "name": u, "expiry": expiry,
                             "strike": strike, "option_type": side, "lot_size": 75, "exchange": "NFO",
                             "segment": "NFO-OPT", "tick_size": 0.05})
        (catalogue / "snapshots" / f"nfo_options_{day.strftime('%Y%m%d')}.json").write_text(
            json.dumps({"fetched_at": f"{day.isoformat()}T10:30:00+00:00", "rows": rows}), encoding="utf-8")
        day = shared.session.next_session(day)
    (root / "built.json").write_text(json.dumps({"years": years, "snapshots": snapshots, "sessions": len(days)}),
                                     encoding="utf-8")


def peak_rss_mb() -> float:
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024   # Linux: KiB


def measure(root: Path, tasks=TASKS, config: dict | None = None) -> dict:
    """Run ``tasks`` the way one pool worker does, in this process: peak RSS (MB) after each and the results' digest."""
    from backtest.core import incremental as inc
    from backtest.core import load_config
    config = config or load_config()
    config["engine"]["real_option"] = False   # the fixture has no recorded option minutes
    started = clock.monotonic()
    out: dict = {"start_peak_mb": round(peak_rss_mb(), 1), "units": []}
    digest = hashlib.sha256()
    inc.init_worker(config, str(root), None, True)
    try:
        for task in tasks:
            result = inc.run_unit(task)
            digest.update(json.dumps({k: result[k] for k in ("trades", "rejected", "gaps", "parts")},
                                     sort_keys=True, default=str).encode())
            out["units"].append({"task": list(task), "trades": len(result["trades"]),
                                 "peak_rss_mb": round(peak_rss_mb(), 1)})
            del result
    finally:
        import shared.session
        shared.session.unpin()
        inc._W.clear()
    out.update(peak_rss_mb=round(peak_rss_mb(), 1), digest=digest.hexdigest(),
               seconds=round(clock.monotonic() - started, 1))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="data root to build / read (never a production root)")
    parser.add_argument("--years", type=float, default=10.0)
    parser.add_argument("--snapshots", type=int, default=20)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.build_only:
        build(root, args.years, args.snapshots)
        return 0
    if not (root / "built.json").is_file():   # built in its own process, so the measurement starts clean
        subprocess.run([sys.executable, "-m", "backtest.tools.worker_memory", "--root", str(root), "--years",
                        str(args.years), "--snapshots", str(args.snapshots), "--build-only"], check=True,
                       env=os.environ.copy())
    print(json.dumps(measure(root), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
