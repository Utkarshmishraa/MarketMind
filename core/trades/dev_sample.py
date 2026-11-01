"""T-2585: a few closed SIMULATED trades for the LOCAL copy's Trades pages (a fresh clone has no Kite and no fills).

    python -m trades.dev_sample --db <tracker sqlite3 of the dev stack>

`mm dev up` (deploy/docker/Run-Docker.ps1, dev stack only) runs it in a one-off container of the dev trades image over
the dev stack's own tracker-state volume. It writes nothing when the file holds any personal trade already (so it never
mixes with or replaces real rows) and nothing when the database is not the dev stack's (refused unless the caller
passes --dev-stack, which only the dev branch of Run-Docker does).

The rows are made by the Tracker's own leg builder (fills_basis.build_legs -> PersonalTracker._leg_record -> _save), so
every figure on the page is computed the way a real leg's is. They are honest about what they are: the contract name
and display name end "(SIMULATED)", the fills' order and trade ids start "SIM-", and the record carries
``simulated: true`` and ``sample`` notes. They are dated in the past (closed), so nothing ever looks live. Nothing here
reads Kite or the network, and nothing places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shared.session import IST   # the one IST zone
from trades import fills_basis
from trades.personal_trades import PersonalTracker
from trades.storage import TradeRepository

SESSION = "2026-10-23"
NOTE = "SAMPLE: made-up trades for the local copy (SIMULATED), not a Kite record"
TRADES = (   # (name, lot size, lots, entry, exit, entry minute after 09:15, exit minute)
    ("NIFTY 25000 CE", 75, 1, 112.0, 131.5, 40, 95),
    ("BANKNIFTY 56000 PE", 35, 1, 248.0, 221.0, 120, 160),
    ("NIFTY 24900 PE", 75, 2, 96.0, 104.25, 210, 260),
)


def _at(minutes: int) -> str:
    return (datetime.fromisoformat(f"{SESSION}T09:15:00").replace(tzinfo=IST) + timedelta(minutes=minutes)).isoformat()


def seed(db: Path, now: datetime | None = None) -> int:
    """Write the sample closed trades into an empty Tracker file; returns how many were written (0 = left as it was)."""
    now = now or datetime.now(timezone.utc)
    repo = TradeRepository(db)
    repo.initialize()
    tracker = PersonalTracker(repo)
    tracker.initialize()
    with repo.connect() as conn:
        if conn.execute("SELECT 1 FROM personal_positions LIMIT 1").fetchone():
            return 0
    written = 0
    for n, (name, lot, lots, entry, exit_, opened, closed) in enumerate(TRADES, 1):
        symbol = f"{name} (SIMULATED)"
        qty = lot * lots
        base = {"exchange": "NFO", "tradingsymbol": symbol, "product": "MIS"}
        fills = [{**base, "at": _at(opened), "side": "BUY", "quantity": qty, "price": entry,
                  "order_id": f"SIM-{n}-1", "trade_id": f"SIM-{n}-1"},
                 {**base, "at": _at(closed), "side": "SELL", "quantity": qty, "price": exit_,
                  "order_id": f"SIM-{n}-2", "trade_id": f"SIM-{n}-2"}]
        key = fills_basis.contract_key(base)
        leg = fills_basis.build_legs(fills)[key][0]
        row = {**base, "kind": "OPTION", "underlying": name.split()[0], "option_type": name.split()[-1],
               "strike": float(name.split()[1]), "display_name": symbol, "lot_size": lot, "lots": lots, "quantity": 0}
        pos = tracker._leg_record(key, leg, row, datetime.fromisoformat(_at(closed)), SESSION)
        pos.update(simulated=True, sample_note=NOTE)
        with repo.connect() as conn:
            tracker._save(conn, pos, now)
        written += 1
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--dev-stack", action="store_true", help="required: this is the dev stack's own Tracker file")
    a = ap.parse_args(argv)
    if not a.dev_stack:
        print("refused: the sample trades are for the dev stack only (pass --dev-stack)")
        return 2
    n = seed(a.db)
    print(f"sample trades: {n} closed SIMULATED trade(s) written" if n else
          "sample trades: the Tracker file holds trades already, nothing written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
