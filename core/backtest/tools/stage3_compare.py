"""T-1552 / T-1553 stage 3 proof: run one recorded day both ways and compare (docs/architecture/market-data-owner.md 4).

    python -m backtest.tools.stage3_compare --date 2026-10-26 --out /var/tmp/stage3/2026-10-26
    python -m backtest.tools.stage3_compare --date 2026-10-26 --out <dir> --source local-data/volume-backup/2026-10-26
    python -m backtest.tools.stage3_compare --date 2026-10-26 --out <dir> --bars-only

* **A** (``ideas.option_bars_source = kite_history``, today's behaviour): option contracts' bars from the recorded Kite
  history (``universe/options_minute``).
* **B** (``stream``): option contracts' session bars rebuilt from their recorded tick tapes by the engine's own lease
  code (backtest.sandbox.ports.TapeOptionBars: Kite history before the tape starts = the lease back-fill, tape-built
  bars after it); stocks and indices as A.

Both arms are ``backtest.sandbox.run_day`` (the live IdeasService passes on a simulated clock, fenced, no Kite, no
orders), each in its own process. The report (``<out>/compare.json``) lists:

* ``bars``: per contract with a tape, the session minutes compared (same OHLCV, different, only in Kite history, only
  in the stream) and the largest differences, from ``stream_from`` on;
* ``ideas`` / ``entries`` / ``exits``: the multiset of (family, symbol, kind, side, event type, bar time, price) of
  each run and what is only in A or only in B;
* ``verdict``: IDENTICAL (the switch may be proposed: owner rule), DIFFERENT (each difference must be explained by a
  recorded data difference before any switch) or NO_OPTION_TAPES (nothing to compare: the day recorded no option
  tape; the first such day is the first session after T-1553 is deployed).

Decision support only: replay data only, nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from backtest.sandbox.ports import TICKS, RecordedBars, ReplayCatalogue, tape_minutes

SCHEMA = "stage3_compare/1"
LABEL = "SIMULATED: stage-3 comparison of a recorded day (TEST / HISTORICAL REPLAY, not live)"
ENTRY_TYPES = ("NEW_IDEA", "ACTIVATED")
REPO = Path(__file__).resolve().parents[3]


def is_exit(kind: str) -> bool:
    return kind.endswith("_HIT") or kind.endswith("_EXIT") or kind in ("EXITED", "CLOSED")


def taped_contracts(data_dir: Path, session: date, contracts: set[str]) -> list[str]:
    """The option contracts with a recorded tick tape on ``session``."""
    base = Path(data_dir) / TICKS
    names = []
    for folder in sorted(base.glob("symbol=*")) if base.is_dir() else []:
        name = folder.name.removeprefix("symbol=")
        if name in contracts and (folder / f"date={session.isoformat()}").is_dir():
            names.append(name)
    return names


def _same(a, b) -> bool:
    return (abs(a.open - b.open) < 1e-9 and abs(a.high - b.high) < 1e-9 and abs(a.low - b.low) < 1e-9
            and abs(a.close - b.close) < 1e-9 and int(a.volume) == int(b.volume))


def bar_diff(data_dir: Path, session: date, names: list[str], examples: int = 5) -> dict:
    """Kite-history 1m bars vs the stream-built ones, per contract, from the minute the stream starts."""
    recorded = RecordedBars(data_dir, session, lookback_days=0)
    out: dict = {"contracts": {}, "totals": Counter()}
    for name in names:
        tape = tape_minutes(data_dir, session, name)
        if tape is None:
            continue
        cut = tape["stream_from"]
        hist = {c.open_time: c for c in recorded.minute(name) if c.open_time >= cut}
        stream = {c.open_time: c for c in tape["bars"]}
        row = Counter()
        worst = []
        for ts in sorted(set(hist) | set(stream)):
            h, s = hist.get(ts), stream.get(ts)
            if h is None:
                row["only_stream"] += 1
            elif s is None:
                row["only_history"] += 1
            elif _same(h, s):
                row["equal"] += 1
            else:
                row["different"] += 1
                worst.append((max(abs(h.open - s.open), abs(h.high - s.high), abs(h.low - s.low), abs(h.close - s.close)),
                              ts.isoformat(), [h.open, h.high, h.low, h.close, h.volume],
                              [s.open, s.high, s.low, s.close, s.volume]))
        worst.sort(reverse=True)
        out["contracts"][name] = {**row, "stream_from": cut.isoformat(), "ticks": tape["ticks"],
                                  "largest": [{"at": w[1], "history": w[2], "stream": w[3], "max_price_diff": w[0]}
                                              for w in worst[:examples]]}
        out["totals"].update(row)
    out["totals"] = dict(out["totals"])
    return out


def event_sets(events: list[dict]) -> dict[str, Counter]:
    """(family, symbol, kind, side, type, bar time, price) per stream: ideas (first event of each idea), entries, exits."""
    sets = {"ideas": Counter(), "entries": Counter(), "exits": Counter()}
    first: dict = {}
    for e in events:
        if e.get("stream") != "idea_event":
            continue
        key = (e.get("family"), e.get("symbol"), e.get("kind"), e.get("side"), e.get("type"), e.get("bar_time"),
               e.get("price"))
        first.setdefault(e.get("idea_id"), key)
        if e.get("type") in ENTRY_TYPES:
            sets["entries"][key] += 1
        elif is_exit(str(e.get("type") or "")):
            sets["exits"][key] += 1
    sets["ideas"].update(first.values())
    return sets


def diff_events(a: list[dict], b: list[dict]) -> dict:
    sa, sb = event_sets(a), event_sets(b)
    out = {}
    for name in sa:
        only_a, only_b = sa[name] - sb[name], sb[name] - sa[name]
        out[name] = {"a": sum(sa[name].values()), "b": sum(sb[name].values()),
                     "only_a": [list(k) for k in sorted(only_a.elements(), key=str)],
                     "only_b": [list(k) for k in sorted(only_b.elements(), key=str)]}
    out["identical"] = all(not v["only_a"] and not v["only_b"] for v in out.values() if isinstance(v, dict))
    return out


def read_events(run_dir: Path) -> list[dict]:
    lines = (Path(run_dir) / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines[1:] if line.strip()]   # line 1 is the label header


def run_arm(args, arm: str, source: str) -> Path:
    out = Path(args.out) / arm
    cmd = [sys.executable, "-m", "backtest.sandbox.run_day", "--date", args.date, "--out", str(out),
           "--option-bars", source, "--start", args.start, "--end", args.end]
    for flag, value in (("--source", args.source), ("--orchestrator-db", args.orchestrator_db),
                        ("--data-dir", args.data_dir)):
        if value:
            cmd += [flag, value]
    if args.allow_during_freeze:
        cmd.append("--allow-during-freeze")
    for pair in getattr(args, "override", None) or []:   # run_day's candidate mode, the same value in both arms
        cmd += ["--override", pair]
    subprocess.run(cmd, check=True, cwd=str(REPO / "core"))
    return out


def data_dir_of(args) -> Path:
    if args.data_dir:
        return Path(args.data_dir)
    source = Path(args.source) if args.source else REPO / "local-data" / "volume-backup" / args.date
    return source / "replay-data" / "data"


def compare(args) -> dict:
    session = date.fromisoformat(args.date)
    data = data_dir_of(args)
    contracts = {r["tradingsymbol"] for r in ReplayCatalogue(data, session).nfo() if r.get("tradingsymbol")}
    names = taped_contracts(data, session, contracts)
    report: dict = {"schema": SCHEMA, "label": LABEL, "session": args.date, "data_dir": str(data),
                    "option_contracts_in_master": len(contracts), "contracts_with_tape": len(names)}
    if not names:
        report.update(verdict="NO_OPTION_TAPES",
                      detail=f"{args.date} recorded no option-contract tick tape under {data / TICKS}: stage 3 cannot "
                             "be compared on this day (the first such day is the first session after T-1553 is live)")
        return report
    report["bars"] = bar_diff(data, session, names)
    if args.bars_only:
        report["verdict"] = "BARS_ONLY"
        return report
    a, b = run_arm(args, "A_kite_history", "kite_history"), run_arm(args, "B_stream", "stream")
    report["runs"] = {"A": str(a), "B": str(b)}
    report["events"] = diff_events(read_events(a), read_events(b))
    report["verdict"] = "IDENTICAL" if report["events"]["identical"] else "DIFFERENT"
    return report


def main(argv=None) -> int:
    from backtest.sandbox import run_day   # lazy, as lane_check: the replay's own window defaults
    parser = argparse.ArgumentParser(description="Stage 3 proof: one recorded day with option bars from Kite history "
                                                 "(A) and from the recorded tick tapes (B), compared (SIMULATED).")
    parser.add_argument("--date", required=True)
    parser.add_argument("--out", required=True, help="a new folder: A_kite_history/, B_stream/, compare.json")
    parser.add_argument("--source", help="an after-close volume backup (default local-data/volume-backup/<date>)")
    parser.add_argument("--orchestrator-db")
    parser.add_argument("--data-dir")
    # T-4121: run_day's window (shared.session anchors resolved for the day's era), never a copied clock time
    parser.add_argument("--start", default=run_day.DEFAULT_START)
    parser.add_argument("--end", default=run_day.DEFAULT_END)
    parser.add_argument("--bars-only", action="store_true", help="compare the bars only (no idea runs)")
    parser.add_argument("--allow-during-freeze", action="store_true", help="tests and fixture runs only")
    parser.add_argument("--override", action="append", metavar="KEY=VALUE",
                        help="run_day candidate mode for both arms (repeatable), e.g. option_lane.qualification.enabled=false")
    args = parser.parse_args(argv)
    report = compare(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "compare.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
    summary = {k: report.get(k) for k in ("verdict", "session", "contracts_with_tape")}
    summary["bars"] = (report.get("bars") or {}).get("totals")
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
