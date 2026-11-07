"""T-3200: the nightly job of the confidence label (ideas/alerts/alert_confidence.py): the seed plus the forward record, into alert_confidence.json beside the paper ledger. The alert reads that file; it states its session count.

Forward record: the paper ledger's closed LIVE option rows priced on a recorded quote, the same rows ``my_strategies.forward_results`` counts. First target before the stop: a target event on the idea's own record. Market regime: NIFTY's closed
days as stored by the ideas service, as read that morning (``filter_facts.market_regime``). Local data only, no Kite, never a rule or an order.

    python -m ideas.alert_confidence_job --session YYYY-MM-DD
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

from ideas.alerts import alert_confidence as ac

TARGET_EVENTS = ("TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "TARGET_HIT")
EXIT_CONFIG_ERROR = 2


def forward_rows(ledger_rows: list[dict], hits: set[str], tiers: dict[str, str], regimes: dict[str, str | None]) -> list[dict]:
    """Rows for ``alert_confidence.accumulate``: each forward trade once under ``all``, and again under the ladder option it passed, when it sounded under one."""
    from ideas import paper_scores
    from shared.contracts.kite_names import index_root
    from shared.contracts.provenance import counts_as_paper_proof
    out: list[dict] = []
    for row in ledger_rows:
        if row.get("kind") != "OPTION" or row.get("provenance") != paper_scores.LIVE or row.get("net_rupees_1_lot") is None or not counts_as_paper_proof(paper_scores.proof_provenance(row)):
            continue
        side = str(row.get("tradingsymbol") or "")[-2:]
        if side not in ("CE", "PE"):
            continue
        base = {"session": row["session"], "group": ac.family_group(row.get("family")), "is_index": index_root(row.get("symbol")) is not None, "side": side, "t1": row["idea_id"] in hits, "net_rs": row["net_rupees_1_lot"], "regime": regimes.get(row["session"])}
        out.append({**base, "tier": ac.ALL_TIERS})
        if tiers.get(row["idea_id"]):
            out.append({**base, "tier": tiers[row["idea_id"]]})
    return out


def rebuild(seed: dict, rows: list[dict], as_of: str) -> dict:
    """The table: the forward record over the seed, session by session; forward sessions are the record's, not the seed's."""
    cells = ac.merge(seed.get("cells") or {}, ac.accumulate(rows))
    return ac.build(cells, as_of, bool(seed.get("modelled")), float(seed.get("widen") or 1.0))


def write_atomic(path: Path, table: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".alert-confidence-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(table, handle)
    os.replace(tmp, path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--session", required=True)
    parser.add_argument("--db", default=None)
    parser.add_argument("--ledger", default=None)
    args = parser.parse_args(argv)
    from ideas.alerts.filter_facts import REGIME_WORDS, market_regime
    from ideas.config import trading_db_path
    from ideas.ideas.store import IdeaStore
    from ideas.paper_ledger import ledger_path
    from jobs.store_move import _read_only
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    db = Path(args.db) if args.db else trading_db_path()
    ledger = Path(args.ledger) if args.ledger else ledger_path(db)
    if not db.is_file() or not ledger.is_file():
        print(f"CONFIG: database not found: {db if not db.is_file() else ledger}", file=sys.stderr, flush=True)
        return EXIT_CONFIG_ERROR
    book = _read_only(ledger.resolve())
    book.row_factory = dict_row
    main_db = _read_only(db.resolve())
    main_db.row_factory = dict_row
    try:
        rows = book.execute("SELECT * FROM paper_ledger WHERE status='CLOSED'").fetchall()
        hits = {r["idea_id"] for r in main_db.execute(f"SELECT DISTINCT idea_id FROM idea_events WHERE type IN ({','.join('?' * len(TARGET_EVENTS))})", TARGET_EVENTS)}
        tiers = {}
        for r in main_db.execute("SELECT idea_id, detail_json FROM idea_events WHERE detail_json LIKE ?", (f'%"{ac.DETAIL_KEY}"%',)):
            tier = (json.loads(r["detail_json"] or "{}").get(ac.DETAIL_KEY) or {}).get("tier")
            if tier and tier != ac.ALL_TIERS:
                tiers[r["idea_id"]] = tier
    finally:
        book.close()
        main_db.close()
    closes = [(b.session, b.close) for b in IdeaStore(db, "LIVE").daily_bars(INDEX_SPOT_NAMES["NIFTY"])]
    regimes = {s: REGIME_WORDS.get(market_regime(closes, date.fromisoformat(s))) for s in {r["session"] for r in rows}}
    seed = json.loads(ac.SEED.read_text(encoding="utf-8")) if ac.SEED.exists() else {}
    table = rebuild(seed, forward_rows(rows, hits, tiers, regimes), args.session)
    write_atomic(ledger.with_name(ac.TABLE_NAME), table)
    print(f"alert confidence {args.session}: {table['sessions']} sessions, {len(table['buckets'])} buckets", flush=True)
    return 0


def dict_row(cursor, row) -> dict:
    return {c[0]: v for c, v in zip(cursor.description, row)}


if __name__ == "__main__":
    raise SystemExit(main())
