"""T-1336: score MIA's own entered option ideas by liquidity bucket (THIN / OK) with bid/ask fills and real costs.

REPLAY / RECORDED DATA, research only (pre-registration: docs/reviews/2026-10/t1336-hard-to-exit-backtest-prereg.md).
Nothing here decides, gates or alerts anything, no order is placed, modified or cancelled, and Kite is never
contacted. The orchestrator database is read from a read-only COPY (``copy_db``: sqlite3 backup API, source opened
``mode=ro``); the quote tapes are read with ``quote_tape.TapeReplay``.

Reused, not re-implemented:
* THIN label: ``replay_gate.replay_verdict`` (liquidity.build_quote on the taped quote at the card time, risk.yaml limits);
* fills: the ``paper_ledger.tape_entry_quote`` probe (nearest recorded side), window 120 s (T-496 amendment 1);
* costs: ``backtest.outcomes.costs_for`` (a taped side paid the spread: floor only, as paper_ledger.paper_row; a
  CANDLE side pays half the labelling quote's spread, else the costs.yaml fallback);
* Wilson interval: ``backtest.baseline.wilson_interval``; split: ``backtest.splits.chronological_split``.

    python -m backtest.tools.thin_backtest --db <orchestrator.sqlite3> --tapes <live_sessions> \\
        --sessions 2026-10-16 2026-10-19 2026-10-21 2026-10-22 --part development [--out results.json]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median

import shared.session
from quote_tape import IST, TAPE_FILES, TapeReplay
from backtest import splits
from backtest.baseline import wilson_interval
from backtest.outcomes import costs_for
from option_charges import load_costs
from backtest.tools import replay_gate

LABEL = "REPLAY / RECORDED DATA, PROVISIONAL: recorded quotes and the live idea outcomes; Kite never contacted"
WINDOW_S = 120
ENTRY_TYPES = ("IDEA", "NEW_IDEA", "ACTIVATED")
EXIT_TYPES = ("STOP_HIT", "TRAILING_STOP_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TARGET_HIT",
              "TIME_EXIT", "EXPIRY_EXIT", "IDEA_CANCELLED", "IDEA_EXPIRED", "IDEA_WITHDRAWN")
BUCKETS = ("THIN", "OK", "UNLABELLED")
ALREADY_SEEN = ("2026-10-16",)   # scored by T-496: development, never holdout


def copy_db(source: Path, target: Path) -> Path:
    """A consistent copy of the live database (backup API; the source is opened read-only and never written)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{Path(source).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def _at(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def nearest_side(tape, symbol: str | None, at: datetime | None, side: str, window_s: int = WINDOW_S) -> dict | None:
    """The recorded ask (``side`` BUY) or bid (SELL) of ``symbol`` nearest ``at`` within ``window_s``, or None.
    The ``paper_ledger.tape_entry_quote`` probe with a configurable window (test: equal to it at 60 s)."""
    if tape is None or not symbol or at is None:
        return None
    window = timedelta(seconds=window_s)
    key = "askPrice" if side == "BUY" else "bidprice"
    found = []
    for probe in (at, at + window):
        quote = tape.quote_at(symbol, probe, relabel=False)
        recorded = _at(((quote or {}).get("replay") or {}).get("recorded_at"))
        if recorded is None or abs((recorded - at).total_seconds()) > window_s:
            continue
        price = _num((quote.get("leg") or {}).get(key))
        if price is not None and price > 0:
            found.append((abs((recorded - at).total_seconds()), price, recorded))
    if not found:
        return None
    _, price, recorded = min(found, key=lambda f: f[0])
    return {"price": price, "at": recorded.isoformat()}


def label_card(card: dict, tape, limits: dict) -> dict:
    """THIN / OK / UNLABELLED from replay_gate, plus the labelling quote's spread (points) for CANDLE-side slippage."""
    replayed = replay_gate.replay_verdict(card, tape, limits)
    verdict = replayed.get("verdict")
    bucket = verdict if verdict in ("THIN", "OK") else "UNLABELLED"
    spread = None
    symbol = str((card.get("contract") or {}).get("tradingsymbol") or "").upper()
    shown = _at(card.get("shown_at"))
    if bucket != "UNLABELLED" and symbol and shown is not None:
        leg = (tape.quote_at(symbol, shown, relabel=False) or {}).get("leg") or {}
        bid, ask = _num(leg.get("bidprice")), _num(leg.get("askPrice"))
        if bid and ask and ask >= bid > 0:
            spread = round(ask - bid, 4)
    return {"bucket": bucket, "verdict": verdict, "reason": replayed.get("reason"), "spread_points": spread}


def exit_time(session: str, exit_at, exit_detected_at) -> tuple[datetime | None, str]:
    """X: the exit event's detection when it is on the session at or before the F&O close (config/session_schedule.yaml,
    resolved for that day's era), else the exit bar time. No schedule era for the day: the bar time (fail closed)."""
    detected = _at(exit_detected_at)
    if detected is not None:
        local = detected.astimezone(IST)
        close = shared.session.load().close_time(local.date(), "FO", any_day=True)   # F1: a recorded session
        if local.date().isoformat() == session and close is not None and local.time() <= close:
            return detected, "DETECTED"
    return _at(exit_at), "BAR"


def load_ideas(conn: sqlite3.Connection, session: str) -> list[dict]:
    """LIVE option ideas of ``session`` with their outcome row, entry card (inbox contract + time) and exit event."""
    rows = conn.execute(
        "SELECT o.idea_id, o.family, o.tradingsymbol, o.entry_detected_at, o.entry_price, o.initial_stop, o.target_1,"
        " o.risk_points, o.risk_per_lot, o.first_outcome, o.closed, o.exit_type, o.exit_at, o.exit_price, i.side"
        " FROM idea_outcomes o JOIN ideas i ON i.idea_id = o.idea_id"
        " WHERE o.mode = 'LIVE' AND i.kind = 'OPTION' AND o.session = ? ORDER BY o.entry_detected_at, o.idea_id",
        (session,)).fetchall()
    cols = ("idea_id", "family", "tradingsymbol", "entry_detected_at", "entry_price", "initial_stop", "target_1",
            "risk_points", "risk_per_lot", "first_outcome", "closed", "exit_type", "exit_at", "exit_price", "side")
    out = []
    for values in rows:
        idea = dict(zip(cols, values))
        events = conn.execute(
            "SELECT e.event_id, e.type, e.at, e.detected_at, n.received_at, n.payload_json FROM idea_events e"
            " LEFT JOIN notification_inbox n ON n.event_id = e.event_id"
            " WHERE e.idea_id = ? AND e.void_reason IS NULL ORDER BY e.detected_at, e.at", (idea["idea_id"],)).fetchall()
        entry = next((e for e in events if e[1] in ENTRY_TYPES), None)
        contract = {}
        if entry is not None and entry[5]:
            try:
                contract = (json.loads(entry[5]) or {}).get("contract") or {}
            except ValueError:
                contract = {}
        idea["card"] = {"event_id": entry[0] if entry else None,
                        "shown_at": (entry[4] or entry[3]) if entry else None,
                        "shown_basis": ("INBOX" if entry[4] else "DETECTED") if entry else None,
                        "contract": contract or {"tradingsymbol": idea["tradingsymbol"]}}
        exit_at = _at(idea["exit_at"])
        exit_event = next((e for e in events if e[1] in EXIT_TYPES and exit_at is not None and _at(e[2]) == exit_at), None)
        idea["exit_detected_at"] = exit_event[3] if exit_event else None
        out.append(idea)
    return out


def _lot_size(idea: dict) -> int | None:
    lot = _num((idea["card"]["contract"] or {}).get("lot_size"))
    if not lot and _num(idea.get("risk_per_lot")) and _num(idea.get("risk_points")):
        lot = round(float(idea["risk_per_lot"]) / float(idea["risk_points"]))
    return int(lot) if lot and lot > 0 else None


def score_idea(idea: dict, session: str, tape, limits: dict, costs_cfg: dict) -> dict:
    """One scored row: bucket, fills with their basis, costs and net R (bid/ask) beside the candle-only net R."""
    label = label_card(idea["card"], tape, limits) if tape is not None and idea["card"]["shown_at"] else \
        {"bucket": "UNLABELLED", "verdict": None, "reason": "no entry card or no tape", "spread_points": None}
    symbol = str(idea["card"]["contract"].get("tradingsymbol") or idea.get("tradingsymbol") or "").upper()
    row = {"idea_id": idea["idea_id"], "session": session, "family": idea.get("family") or "UNKNOWN",
           "tradingsymbol": symbol, "bucket": label["bucket"], "verdict": label["verdict"],
           "label_reason": label["reason"], "card_shown_basis": idea["card"]["shown_basis"],
           "first_outcome": idea.get("first_outcome"), "status": "CLOSED" if idea.get("closed") else "OPEN",
           "t1_before_stop": idea.get("first_outcome") == "T1"}
    card_entry, stop, exit_price = _num(idea.get("entry_price")), _num(idea.get("initial_stop")), _num(idea.get("exit_price"))
    lot = _lot_size(idea)
    risk = card_entry - stop if card_entry is not None and stop is not None and card_entry > stop else None
    if row["status"] != "CLOSED" or risk is None or lot is None or exit_price is None:
        row.update({"scored": False, "skip_reason": "open" if row["status"] != "CLOSED" else "levels, lot or exit missing"})
        return row
    entry_q = nearest_side(tape, symbol, _at(idea.get("entry_detected_at")), "BUY")
    x_at, x_basis = exit_time(session, idea.get("exit_at"), idea.get("exit_detected_at"))
    exit_q = nearest_side(tape, symbol, x_at, "SELL")
    entry_fill, entry_basis = (entry_q["price"], "TAPE") if entry_q else (card_entry, "CANDLE")
    exit_fill, exit_basis = (exit_q["price"], "TAPE") if exit_q else (exit_price, "CANDLE")
    half = label["spread_points"]   # costs_for halves it
    spread = {"entry": 0.0 if entry_basis == "TAPE" else half, "exit": 0.0 if exit_basis == "TAPE" else half}
    cost = costs_for(entry_fill, exit_fill, lot, 1, costs_cfg, spread, symbol=symbol)
    candle = costs_for(card_entry, exit_price, lot, 1, costs_cfg, None, symbol=symbol)
    net = (exit_fill - entry_fill) * lot - cost["total"] if cost["total"] is not None else None
    candle_net = (exit_price - card_entry) * lot - candle["total"] if candle["total"] is not None else None
    slip_basis = "+".join(sorted({"floor" if spread[s] == 0.0 else ("half_spread" if spread[s] else "fallback_pct")
                                  for s in ("entry", "exit")}))
    row.update({"scored": True, "lot_size": lot, "risk_points": round(risk, 4), "card_entry": card_entry,
                "entry_fill": entry_fill, "entry_basis": entry_basis, "exit_price": exit_price, "exit_fill": exit_fill,
                "exit_basis": exit_basis, "exit_time_basis": x_basis, "slippage_basis": slip_basis,
                "costs_rupees": cost["total"],
                "net_rupees": round(net, 2) if net is not None else None,
                "net_r": round(net / (risk * lot), 4) if net is not None else None,
                "candle_net_r": round(candle_net / (risk * lot), 4) if candle_net is not None else None})
    return row


def _cell(rows: list[dict]) -> dict:
    scored = [r for r in rows if r.get("scored")]
    k = sum(1 for r in scored if r["t1_before_stop"])
    nets = [r["net_r"] for r in scored if r["net_r"] is not None]
    candles = [r["candle_net_r"] for r in scored if r["candle_net_r"] is not None]
    gaps = [r["net_r"] - r["candle_net_r"] for r in scored if r["net_r"] is not None and r["candle_net_r"] is not None]
    return {"n": len(scored), "n_not_scored": len(rows) - len(scored), "t1": k,
            "t1_rate": round(k / len(scored), 4) if scored else None, "wilson95": wilson_interval(k, len(scored)),
            "net_r_mean": round(mean(nets), 3) if nets else None,
            "net_r_median": round(median(nets), 3) if nets else None,
            "net_r_sum": round(sum(nets), 3) if nets else None,
            "net_rupees_sum": round(sum(r["net_rupees"] for r in scored if r["net_rupees"] is not None), 2),
            "candle_net_r_mean": round(mean(candles), 3) if candles else None,
            "gap_r_mean": round(mean(gaps), 3) if gaps else None,
            "sessions": sorted({r["session"] for r in rows}),
            "basis": {k2: dict(Counter(r[k2] for r in scored)) for k2 in
                      ("entry_basis", "exit_basis", "exit_time_basis", "slippage_basis")}}


def summarise(rows: list[dict], min_n: int = 30) -> dict:
    """Cells by bucket over all families and by family x bucket; every cell below ``min_n`` is flagged."""
    by_bucket, by_family = defaultdict(list), defaultdict(list)
    for r in rows:
        by_bucket[r["bucket"]].append(r)
        by_family[(r["family"], r["bucket"])].append(r)
    flag = lambda c: {**c, "below_min_n": c["n"] < min_n}   # noqa: E731
    return {"by_bucket": {b: flag(_cell(by_bucket[b])) for b in BUCKETS if by_bucket.get(b)},
            "by_family": {f"{f} | {b}": flag(_cell(v)) for (f, b), v in sorted(by_family.items())}}


def split_sessions(sessions: list[str]) -> tuple[list[str], list[str]]:
    """(development, holdout): validation.yaml holdout fraction; 16 Oct (T-496) is never holdout."""
    calibration = splits.calibration_sessions() + list(ALREADY_SEEN)
    return splits.chronological_split(sessions, calibration=calibration)


def run(db: Path, tapes: Path, sessions: list[str], part: str = "development", limits: dict | None = None,
        costs_cfg: dict | None = None) -> dict:
    dev, hold = split_sessions(sessions)
    chosen = dev if part == "development" else hold
    limits = replay_gate.load_limits() if limits is None else limits
    costs_cfg = load_costs() if costs_cfg is None else costs_cfg
    conn = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    rows, tape_info = [], {}
    try:
        for session in chosen:
            folder = Path(tapes) / session
            paths = [folder / name for name in TAPE_FILES if (folder / name).exists()]
            tape = TapeReplay(paths) if paths else None
            tape_info[session] = {"files": len(paths), "bad_lines": tape.bad_lines if tape else None}
            rows += [score_idea(idea, session, tape, limits, costs_cfg) for idea in load_ideas(conn, session)]
    finally:
        conn.close()
    min_n = int((splits.load_validation().get("reporting") or {}).get("min_n", 30))
    return {"label": LABEL, "part": part, "development": dev, "holdout": hold, "scored_sessions": chosen,
            "already_seen": [s for s in chosen if s in ALREADY_SEEN], "limits": limits,
            "costs_version": costs_cfg.get("config_version"), "tapes": tape_info, "min_n": min_n,
            "ideas": len(rows), "summary": summarise(rows, min_n), "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path, help="a read-only COPY of the decisions database, passed by path (see --copy-from)")
    ap.add_argument("--copy-from", type=Path, help="the live decisions database file: copied read-only to --db first")
    ap.add_argument("--tapes", required=True, type=Path)
    ap.add_argument("--sessions", nargs="+", required=True)
    ap.add_argument("--part", choices=("development", "holdout"), default="development")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    if args.copy_from:
        copy_db(args.copy_from, args.db)
    report = run(args.db, args.tapes, args.sessions, args.part)
    if args.out:
        args.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
