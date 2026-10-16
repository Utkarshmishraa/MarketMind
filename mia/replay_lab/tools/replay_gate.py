"""T-827: replay a recorded session's option quotes through the live liquidity check and compare with the live verdicts.

For every entry card the Desk showed in the session (idea_alert_snapshots: first_shown_at and the live quote verdict),
the contract comes from its inbox row and the quote from the session's tapes (Insight's and the Desk gate's), taken as
it stood at the moment the card was first shown. orchestrator.ideas.liquidity.build_quote runs on it with the same
risk.yaml option_quality limits, and the replayed verdict is compared with the live one. Read-only: the database is
opened read-only, nothing is written, and no network call is made (Kite is never contacted).

    python -m replay_lab.tools.replay_gate --session 2026-10-19 --db <orchestrator.sqlite3> --tapes <live_sessions>
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import yaml

from orchestrator.ideas import liquidity
from quote_tape import TAPE_FILES, TapeReplay

ROOT = Path(__file__).resolve().parents[2]


def load_limits(path: Path | None = None) -> dict:
    data = yaml.safe_load((path or ROOT / "config" / "risk.yaml").read_text(encoding="utf-8")) or {}
    return data.get("option_quality") or {}


def shown_cards(conn: sqlite3.Connection, session: str) -> list[dict]:
    """Entry cards first shown in the session with their live verdict and contract (inbox payload)."""
    rows = conn.execute(
        "SELECT s.event_id, s.first_shown_at, s.quote_verdict, s.quote_source, n.payload_json"
        " FROM idea_alert_snapshots s LEFT JOIN notification_inbox n ON n.event_id = s.event_id"
        " WHERE s.session = ? AND s.mode = 'LIVE' ORDER BY s.first_shown_at", (session,)).fetchall()
    out = []
    for event_id, shown_at, verdict, source, payload in rows:
        try:
            contract = (json.loads(payload or "{}") or {}).get("contract") or {}
        except ValueError:
            contract = {}
        out.append({"event_id": event_id, "shown_at": shown_at, "live_verdict": verdict, "live_source": source,
                    "contract": contract})
    return out


def replay_verdict(card: dict, tape: TapeReplay, limits: dict) -> dict:
    """The replayed liquidity verdict for one card (pure given the tape)."""
    contract = card["contract"]
    symbol = str(contract.get("tradingsymbol") or "").upper()
    at = datetime.fromisoformat(str(card["shown_at"]).replace("Z", "+00:00"))
    quote = tape.quote_at(symbol, at, relabel=False) if symbol else None
    if quote is None:
        return {"verdict": None, "reason": "no taped quote at or before the moment the card was shown"}
    chain = liquidity.chain_from_contract_quote(quote, str(contract.get("underlying") or ""))
    out = liquidity.build_quote(chain, contract, limits, now=at)
    return {"verdict": out["verdict"], "reason": "; ".join(out.get("reasons") or []), "recorded_at": quote["replay"]["recorded_at"]}


def run(session: str, db: Path, tapes: Path, limits: dict | None = None) -> dict:
    folder = tapes / session
    paths = [folder / name for name in TAPE_FILES if (folder / name).exists()]
    if not paths:
        raise FileNotFoundError(f"no option-quote tape for {session} in {folder}")
    tape = TapeReplay(paths)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        cards = shown_cards(conn, session)
    finally:
        conn.close()
    limits = load_limits() if limits is None else limits
    counts, rows = Counter(), []
    for card in cards:
        replayed = replay_verdict(card, tape, limits)
        if replayed["verdict"] is None:
            outcome = "NO_TAPE"
        elif replayed["verdict"] == card["live_verdict"]:
            outcome = "MATCH"
        else:
            outcome = "MISMATCH"
        counts[outcome] += 1
        rows.append({**{k: card[k] for k in ("event_id", "shown_at", "live_verdict", "live_source")},
                     "tradingsymbol": card["contract"].get("tradingsymbol"), "replayed": replayed, "outcome": outcome})
    return {"session": session, "label": f"REPLAY of {session}: recorded quotes, Kite never contacted",
            "cards": len(cards), "counts": dict(counts), "tape_bad_lines": tape.bad_lines, "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--session", required=True)
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--tapes", required=True, type=Path)
    args = ap.parse_args(argv)
    report = run(args.session, args.db, args.tapes)
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    for row in report["rows"]:
        if row["outcome"] != "MATCH":
            print(row["outcome"], row["tradingsymbol"], row["live_verdict"], "->", row["replayed"]["verdict"], row["replayed"]["reason"])
    return 0 if not report["counts"].get("MISMATCH") else 1


if __name__ == "__main__":
    sys.exit(main())
