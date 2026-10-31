"""After-market session review (board T-101 / T-107): what MIA did, why, what AI said, and what happened next.

Read-only: opens every database with mode=ro and never calls a broker. Outcomes come from the recorded idea
lifecycle (target/stop/expiry events) and from archived minute bars of the underlying (archive them first with
the merging `fetch_minute_history`). Moves are direction-adjusted (BUY / CE = up is good; SELL / PE = down is
good) and describe the underlying, not option premium. Small samples are reported as such; nothing here is a
measure of strategy edge.

    python -m backtest.tools.session_review --date 2026-10-05
    python -m backtest.tools.session_review --date 2026-10-01 --ideas-db <Test-a-day run>/sandbox/orchestrator.sqlite3 --mode REPLAY
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backtest.baseline import rate_block
from shared.data_dirs import BACKTEST_DATA_DIR, BROKER_DATA_DIR, IDEAS_DATA_DIR   # T-2519: the data folders

IST = timezone(timedelta(hours=5, minutes=30))
HORIZONS = (5, 10, 15, 30, 60)
EXIT_EVENTS = {"TARGET_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT", "EXPIRY_EXIT", "IDEA_EXPIRED"}


def _ro(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _ist_day(stamp: str) -> str:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(IST).date().isoformat()


def decisions_for(conn: sqlite3.Connection | None, day: str) -> dict:
    if conn is None or not _table(conn, "decisions"):
        return {"available": False}
    rows = [json.loads(r["payload_json"]) for r in conn.execute(
        "SELECT payload_json FROM decisions WHERE created_at >= ? AND created_at < ? ORDER BY created_at",
        ((date.fromisoformat(day) - timedelta(days=1)).isoformat(), (date.fromisoformat(day) + timedelta(days=1)).isoformat()))]
    rows = [d for d in rows if _ist_day(d["created_at"]) == day]
    ai = {}
    if _table(conn, "ai_validations"):
        ai = {r["decision_id"]: dict(r) for r in conn.execute("SELECT decision_id, status, error_code, model_used, latency_ms FROM ai_validations")}
    reasons = Counter(r for d in rows if d["decision"] == "NO_TRADE" for r in (d.get("reasons") or [])[:3])
    actionable = [{"time": datetime.fromisoformat(d["created_at"]).astimezone(IST).strftime("%H:%M"), "decision": d["decision"],
                   "data_confidence": d.get("data_confidence"), "conflict": d.get("data_conflict"),
                   "ai": ai.get(d["decision_id"])} for d in rows if d["decision"] != "NO_TRADE"]
    ai_rows = [a for a in (ai.get(d["decision_id"]) for d in rows) if a]
    latencies = [a["latency_ms"] for a in ai_rows if a.get("latency_ms")]
    return {"available": True, "total": len(rows), "by_decision": dict(Counter(d["decision"] for d in rows)),
            "conflicts": sum(1 for d in rows if d.get("data_conflict")),
            "data_confidence": dict(Counter(d.get("data_confidence") for d in rows)),
            "no_trade_reasons": reasons.most_common(8), "actionable": actionable,
            "ai": {"validated": len(ai_rows), "by_status": dict(Counter(a["status"] for a in ai_rows)),
                   "errors": dict(Counter(a["error_code"] for a in ai_rows if a.get("error_code"))),
                   "median_latency_s": round(statistics.median(latencies) / 1000, 1) if latencies else None}}


def _bars(minute_dir: Path, symbol: str) -> list[tuple[datetime, float, float, float]]:
    for name in (symbol, symbol.replace(" ", "_"), "NIFTY_50" if symbol.upper() in {"NIFTY", "NIFTY 50"} else symbol):
        path = minute_dir / f"{name}.json"
        if path.exists():
            candles = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
            return [(datetime.fromisoformat(c[0].replace("+0530", "+05:30")), float(c[2]), float(c[3]), float(c[4])) for c in candles]
    return []


def _direction(idea: dict) -> int:
    if idea.get("kind") == "OPTION":
        return 1 if str((idea.get("contract") or {}).get("option_type", "")).upper() == "CE" else -1
    return -1 if str(idea.get("side", "")).upper() == "SELL" else 1


def path_after(bars, start: datetime, direction: int) -> dict:
    after = [b for b in bars if b[0] >= start]
    if not after or after[0][0] - start > timedelta(minutes=5):  # no bar at the entry (day not archived)
        return {"bars": False}
    base = after[0][3]
    out = {"bars": True, "reference_price": base}
    for minutes in HORIZONS:
        at = [b for b in after if b[0] <= start + timedelta(minutes=minutes)]
        out[f"move_{minutes}m_pct"] = round(direction * (at[-1][3] - base) / base * 100, 2) if at else None
    window = [b for b in after if b[0] <= start + timedelta(minutes=60)]
    highs, lows = max(b[1] for b in window), min(b[2] for b in window)
    favourable, adverse = (highs - base, base - lows) if direction > 0 else (base - lows, highs - base)
    out["mfe_60m_pct"], out["mae_60m_pct"] = round(favourable / base * 100, 2), round(-adverse / base * 100, 2)
    return out


def ideas_for(conn: sqlite3.Connection | None, day: str, minute_dir: Path) -> dict:
    if conn is None or not _table(conn, "ideas"):
        return {"available": False, "items": []}
    ai = {}
    if _table(conn, "ai_validations"):
        for r in conn.execute("SELECT decision_id, status, error_code, latency_ms FROM ai_validations WHERE decision_id LIKE 'idea:%'"):
            ai[r["decision_id"].split(":")[1]] = {"status": r["status"], "error_code": r["error_code"], "latency_ms": r["latency_ms"]}
    ids = {r[0] for r in conn.execute("SELECT idea_id FROM ideas WHERE opened_session=?", (day,))}
    ids |= {r[0] for r in conn.execute("SELECT DISTINCT idea_id FROM idea_events WHERE substr(at,1,10)=?", (day,))}
    items = []
    for idea_id in sorted(ids):
        idea = json.loads(conn.execute("SELECT payload_json FROM ideas WHERE idea_id=?", (idea_id,)).fetchone()[0])
        events = [dict(e) for e in conn.execute("SELECT type, at, price FROM idea_events WHERE idea_id=? ORDER BY at, rowid", (idea_id,))]
        exits = [e for e in events if e["type"] in EXIT_EVENTS]
        entry = idea.get("entry")
        result = None
        if exits and entry and exits[-1].get("price") is not None and idea.get("kind") != "OPTION":
            result = round(_direction(idea) * (exits[-1]["price"] - entry) / entry * 100, 2)
        elif exits and entry and exits[-1].get("price") is not None:
            result = round((exits[-1]["price"] - entry) / entry * 100, 2)  # option premium, bought
        start = datetime.fromisoformat(str(idea.get("entry_at")).replace(" ", "T")) if idea.get("entry_at") else None
        underlying = idea.get("symbol", "")
        items.append({"idea_id": idea_id, "symbol": underlying, "kind": idea.get("kind"), "side": idea.get("side"),
                      "option_type": (idea.get("contract") or {}).get("option_type"), "family": idea.get("family"),
                      "entry": entry, "stop": idea.get("stop"), "targets": idea.get("targets"),
                      "entry_at": start.astimezone(IST).strftime("%H:%M") if start else None,
                      "events": [e["type"] for e in events], "outcome": exits[-1]["type"] if exits else (idea.get("status") or "OPEN"),
                      "result_pct": result, "notify": idea.get("notify", True), "ai": ai.get(idea_id),
                      "underlying_path": path_after(_bars(minute_dir, underlying), start, _direction(idea)) if start else {"bars": False}})
    def stats(kind: str) -> dict:
        group = [i for i in items if i["kind"] == kind]
        results = [i["result_pct"] for i in group if i["result_pct"] is not None]
        return {"ideas": len(group), "outcomes": dict(Counter(i["outcome"] for i in group)), "closed_with_result": len(results),
                "hit_rate": round(sum(1 for r in results if r > 0) / len(results), 2) if results else None,
                "median_result_pct": round(statistics.median(results), 2) if results else None,
                # T-293 (additive): this rate is "result > 0" on a few ideas, with no stop/target geometry here, so
                # no no-skill baseline exists: the block says so instead of showing a bare percentage.
                "baseline": rate_block(sum(1 for r in results if r > 0), len(results), label="hit rate"),
                "result_basis": "option premium" if kind == "OPTION" else "stock price"}
    return {"available": True, "items": items, "count": len(items),
            "by_kind": {k: stats(k) for k in sorted({i["kind"] for i in items if i["kind"]})},
            "bars_missing_for": sorted({i["symbol"] for i in items if not i["underlying_path"].get("bars")})}


def operator_evidence(session_dir: Path, day: str) -> dict:
    folder = session_dir / day
    def rows(name):
        path = folder / name
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []
    return {"notes": rows("notes.jsonl"), "screenshots": rows("screenshots.jsonl"), "confirmations": rows("confirmations.jsonl")}


def render(day: str, mode: str, d: dict, i: dict, ops: dict) -> str:
    lines = [f"# Session review — {day} ({mode})", "",
             "Read-only review. Moves describe the underlying (direction-adjusted), not option premium; small samples "
             "are not evidence of edge.", "", "## Decisions"]
    if not d.get("available"):
        lines.append("No decision database found.")
    else:
        lines += [f"- {d['total']} decisions: {d['by_decision']} · provider conflicts {d['conflicts']} · data confidence {d['data_confidence']}",
                  f"- AI validations: {d['ai']['validated']} {d['ai']['by_status']} · errors {d['ai']['errors']} · median latency {d['ai']['median_latency_s']} s"]
        if d["no_trade_reasons"]:
            lines += ["", "Why no idea was signalled (top NO_TRADE reasons):"] + [f"- {n}× {r}" for r, n in d["no_trade_reasons"]]
        if d["actionable"]:
            lines += ["", "| Time | Decision | Data | AI status | AI error | Model | Latency |", "|---|---|---|---|---|---|---|"]
            for a in d["actionable"]:
                ai = a["ai"] or {}
                lines.append(f"| {a['time']} | {a['decision']} | {a['data_confidence']} | {ai.get('status', '—')} | {ai.get('error_code') or ''} "
                             f"| {ai.get('model_used') or ''} | {round(ai['latency_ms'] / 1000, 1) if ai.get('latency_ms') else ''} |")
    lines += ["", "## Ideas and outcomes"]
    if not i.get("items"):
        lines.append("No ideas opened or updated on this day.")
    else:
        lines.append(f"- {i['count']} ideas")
        for kind, st in i["by_kind"].items():
            lines.append(f"- {kind}: {st['ideas']} ideas · outcomes {st['outcomes']} · closed with result {st['closed_with_result']} · "
                         f"{st['baseline']['text']} · median result {st['median_result_pct']} % ({st['result_basis']})")
        if i["bars_missing_for"]:
            lines.append(f"- Minute bars missing for: {', '.join(i['bars_missing_for'])} (archive them, then re-run)")
        lines += ["", "| Entry | Symbol | Kind | Side | AI | Outcome | Result % | +5m | +15m | +30m | +60m | MFE 60m | MAE 60m |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for x in i["items"]:
            p = x["underlying_path"]
            lines.append(f"| {x['entry_at']} | {x['symbol']} | {x['kind']} | {x['option_type'] or x['side']} | {(x['ai'] or {}).get('status', '—')} | {x['outcome']} | "
                         f"{'' if x['result_pct'] is None else x['result_pct']} | {p.get('move_5m_pct', '')} | {p.get('move_15m_pct', '')} | "
                         f"{p.get('move_30m_pct', '')} | {p.get('move_60m_pct', '')} | {p.get('mfe_60m_pct', '')} | {p.get('mae_60m_pct', '')} |")
    lines += ["", "## Operator evidence (Session control)",
              f"- Confirmations: {', '.join(c['step'] + ' ' + c['confirmed_at'][11:16] for c in ops['confirmations']) or 'none'}",
              f"- Notes: {len(ops['notes'])} · Liquide screenshots: {len(ops['screenshots'])}"]
    lines += [f"  - {n['recorded_at'][11:16]} [{n['category']}] {n['text']}" for n in ops["notes"]]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", required=True)
    parser.add_argument("--orchestrator-db", default=str(IDEAS_DATA_DIR / "orchestrator.sqlite3"))
    parser.add_argument("--ideas-db", default=None, help="default: the orchestrator database (live ideas)")
    parser.add_argument("--mode", default="LIVE")
    parser.add_argument("--minute-dir", default=str(BACKTEST_DATA_DIR / "minute_history" / "minute"))
    parser.add_argument("--session-dir", default=str(BROKER_DATA_DIR / "session"))
    parser.add_argument("--out", default=None, help="folder for SESSION_REVIEW.md/.json (default: print)")
    args = parser.parse_args()
    day = date.fromisoformat(args.date).isoformat()
    d = decisions_for(_ro(Path(args.orchestrator_db)), day)
    i = ideas_for(_ro(Path(args.ideas_db or args.orchestrator_db)), day, Path(args.minute_dir))
    ops = operator_evidence(Path(args.session_dir), day)
    report = render(day, args.mode, d, i, ops)
    if args.out:
        out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
        (out / "SESSION_REVIEW.md").write_text(report, encoding="utf-8")
        (out / "SESSION_REVIEW.json").write_text(json.dumps({"date": day, "decisions": d, "ideas": i, "operator": ops},
                                                            indent=2, default=str), encoding="utf-8")
        print(f"written {out / 'SESSION_REVIEW.md'}")
    else:
        print(report)


if __name__ == "__main__":
    main()
