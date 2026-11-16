"""Workstream A8 (review C, 17 Nov 2026): compare a Test-a-day replay of the options lane with what the live lane did
that session. SIMULATED replay against the LIVE record; read-only on both; no Kite, no order.

For each alert the live lane recorded (the first ALERTED row of each trigger in the ideas store's ``option_lane_log``,
mode LIVE) it says whether the replay produced it: MATCHED = the replay alerted the same trigger (symbol, side, family,
candle) on the same contract within one 1-minute close (``CLOSE_S``) of the live alert; DIFFERENT = the replay alerted
the trigger on another contract or more than one close apart; LIVE ONLY = the replay did not alert it, with the
replay's own first decision of that trigger as the reason (its check's words), or "the replay never saw this trigger".
Every replay alert with no live alert of its trigger is REPLAY ONLY, with the live lane's first decision of the trigger
as the reason, or "the live lane never logged this trigger". Bar-priced replay alerts ("bar-priced, checks estimated")
are counted apart.

    python -m backtest.sandbox.replay_vs_live --session 2026-11-16 --run <replay run folder> [--db <ideas store>]

writes ``<repo>/local-data/live-checks/<session>-replay-vs-live.md`` (+ ``.json``) unless ``--out`` names a folder.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from shared.session import IST

CLOSE_S = 60   # one 1-minute close
LABEL = "SIMULATED replay against the LIVE lane record (read-only)"
MATCHED, DIFFERENT, LIVE_ONLY, REPLAY_ONLY = "MATCHED", "DIFFERENT", "LIVE ONLY", "REPLAY ONLY"


def _iso(value) -> str | None:
    if not value:
        return None
    at = datetime.fromisoformat(str(value))
    return (at if at.tzinfo else at.replace(tzinfo=IST)).astimezone(IST).isoformat()


def key(row: dict) -> tuple:
    """A trigger: symbol, side, family and its candle's close."""
    return str(row.get("symbol") or "").upper(), row.get("side"), row.get("family"), _iso(row.get("bar_close_at"))


def live_rows(store, session: str) -> list[dict]:
    """Every live lane decision of ``session``, oldest first (``store``: anything with ``connect()`` and ``mode``)."""
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT symbol, side, family, source, bar_close_at, fired_at, state, failed_check, words, tradingsymbol"
            " FROM option_lane_log WHERE mode=? AND session=? ORDER BY fired_at, id", (store.mode, session)).fetchall()
    return [{"symbol": r[0], "side": r[1], "family": r[2], "source": r[3], "bar_close_at": r[4], "fired_at": r[5],
             "state": r[6], "failed_check": r[7], "words": r[8], "contract": r[9]} for r in rows]


def replay_rows(run_dir: Path) -> list[dict]:
    """Every replay lane decision of a run folder (lane.jsonl), in the same shape."""
    from backtest.sandbox.lane_pass import read_lane
    return [{"symbol": r.get("symbol"), "side": r.get("side"), "family": r.get("family"), "source": r.get("source"),
             "bar_close_at": r.get("bar_close_at"), "fired_at": r.get("fired_at"), "state": r.get("state"),
             "failed_check": (r.get("check") or {}).get("failed_check"), "words": (r.get("check") or {}).get("words"),
             "contract": r.get("contract"), "tape": r.get("tape")} for r in read_lane(Path(run_dir))]


def _first(rows: list[dict], alerted: bool) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    for r in sorted(rows, key=lambda r: _iso(r["fired_at"]) or ""):
        if not alerted or r["state"] == "ALERTED":
            out.setdefault(key(r), r)
    return out


def _why(first: dict | None, never: str) -> str:
    if first is None:
        return never
    return f"{first['state'].lower().replace('_', ' ')} at {_iso(first['fired_at'])[11:19]}: {first.get('words') or '-'}"


def compare(live: list[dict], replay: list[dict]) -> dict:
    """The comparison (module docstring): {"rows": [...], "replay_only": [...], "counts": {...}}."""
    live_alert, replay_alert = _first(live, True), _first(replay, True)
    live_any, replay_any = _first(live, False), _first(replay, False)
    rows = []
    for k, a in live_alert.items():
        r = replay_alert.get(k)
        row = {"trigger": " ".join(str(x) for x in k[:3]) + f" candle {k[3][11:16] if k[3] else '?'}",
               "live_contract": a["contract"], "live_at": _iso(a["fired_at"]), "replay_contract": None, "replay_at": None}
        if r is None:
            rows.append({**row, "status": LIVE_ONLY, "why": _why(replay_any.get(k), "the replay never saw this trigger")})
            continue
        gap = abs((datetime.fromisoformat(_iso(r["fired_at"])) - datetime.fromisoformat(_iso(a["fired_at"]))).total_seconds())
        row.update(replay_contract=r["contract"], replay_at=_iso(r["fired_at"]), tape=r.get("tape"))
        if r["contract"] == a["contract"] and gap <= CLOSE_S:
            rows.append({**row, "status": MATCHED, "why": None})
        else:
            parts = ([f"replay chose {r['contract']}"] if r["contract"] != a["contract"] else []) + \
                    ([f"{gap:.0f} s apart (more than one close)"] if gap > CLOSE_S else [])
            rows.append({**row, "status": DIFFERENT, "why": "; ".join(parts)})
    replay_only = [{"trigger": " ".join(str(x) for x in k[:3]) + f" candle {k[3][11:16] if k[3] else '?'}",
                    "replay_contract": r["contract"], "replay_at": _iso(r["fired_at"]), "tape": r.get("tape"),
                    "status": REPLAY_ONLY, "why": _why(live_any.get(k), "the live lane never logged this trigger")}
                   for k, r in replay_alert.items() if k not in live_alert]
    counts = {s: sum(1 for x in rows if x["status"] == s) for s in (MATCHED, DIFFERENT, LIVE_ONLY)}
    counts.update({REPLAY_ONLY: len(replay_only), "live_alerts": len(live_alert), "replay_alerts": len(replay_alert),
                   "replay_bar_priced": sum(1 for r in replay_alert.values() if r.get("tape") == "BARS")})
    return {"label": LABEL, "close_s": CLOSE_S, "rows": rows, "replay_only": replay_only, "counts": counts}


def markdown(session: str, result: dict) -> str:
    c = result["counts"]
    out = [f"# Replay against live: options lane, {session}", "", f"{LABEL}. Matched = same trigger, same contract, within "
           f"one 1-minute close ({result['close_s']} s).", "",
           f"Live alerts {c['live_alerts']}: matched {c[MATCHED]}, different {c[DIFFERENT]}, live only {c[LIVE_ONLY]}. "
           f"Replay alerts {c['replay_alerts']} (bar-priced, checks estimated: {c['replay_bar_priced']}); replay only "
           f"{c[REPLAY_ONLY]}.", "", "## Each live alert", "",
           "| Trigger | Live contract | Live at | Replay contract | Replay at | Result | Why |", "|---|---|---|---|---|---|---|"]
    for r in result["rows"]:
        out.append(f"| {r['trigger']} | {r['live_contract']} | {(r['live_at'] or '-')[11:19]} | {r['replay_contract'] or '-'} | "
                   f"{(r['replay_at'] or '-')[11:19]} | {r['status']} | {r['why'] or '-'} |")
    out += ["", "## Replay only", "", "| Trigger | Replay contract | Replay at | Priced | Live lane's decision |",
            "|---|---|---|---|---|"]
    for r in result["replay_only"]:
        out.append(f"| {r['trigger']} | {r['replay_contract']} | {(r['replay_at'] or '-')[11:19]} | "
                   f"{'bar-priced, checks estimated' if r.get('tape') == 'BARS' else 'recorded quote'} | {r['why']} |")
    return "\n".join(out) + "\n"


def default_out() -> Path:
    from backtest.core import CORE_ROOT
    return CORE_ROOT.parent / "local-data" / "live-checks"


def main(argv: list[str] | None = None) -> int:
    from backtest.research.scorecard import ReadOnly
    parser = argparse.ArgumentParser(description="Compare a lane replay with the live lane record (read-only).")
    parser.add_argument("--session", required=True)
    parser.add_argument("--run", required=True, help="the replay run folder (holds lane.jsonl)")
    parser.add_argument("--db", help="the ideas store (default ORCHESTRATOR_DB_PATH)")
    parser.add_argument("--out", help="the folder to write to (default <repo>/local-data/live-checks)")
    args = parser.parse_args(argv)
    db = Path(args.db or os.getenv("ORCHESTRATOR_DB_PATH", ""))
    if not db.is_file():
        print(f"CONFIG: idea database not found: {db}", file=sys.stderr)
        return 2
    if not (Path(args.run) / "lane.jsonl").is_file():
        print(f"CONFIG: no lane.jsonl in {args.run}", file=sys.stderr)
        return 2
    result = compare(live_rows(ReadOnly(db), args.session), replay_rows(Path(args.run)))
    out = Path(args.out) if args.out else default_out()
    out.mkdir(parents=True, exist_ok=True)
    md = out / f"{args.session}-replay-vs-live.md"
    md.write_text(markdown(args.session, result), encoding="utf-8")
    (out / f"{args.session}-replay-vs-live.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    c = result["counts"]
    print(f"{args.session}: live {c['live_alerts']} (matched {c[MATCHED]}, different {c[DIFFERENT]}, live only "
          f"{c[LIVE_ONLY]}), replay only {c[REPLAY_ONLY]} -> {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
