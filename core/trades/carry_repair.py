"""T-407 / T-405: audited one-off repair of carried personal legs stored before the carried-leg fix.

What the old code stored for a position carried overnight (NRML) and closed on a later day D (live 6-8 Oct 2026):
  * the earlier session's record R (the real entry: entry time, levels at entry, PERSONAL_OPENED) was closed on D
    either with D's carried-leg figures on the retired Kite-`realised` basis (a false 0: carry price = exit price) or
    with an unknown P&L (UNKNOWN_NO_FILLS: seen flat before the exit fill, or closed and reopened at the first sync of
    D because its stored leg number differed from D's renumbered carried leg 1, T-405);
  * AND a second record S of session D for the same carried leg (backfilled, or reopened by T-405). The position was
    listed twice in the closed trades.

The repair keeps ONE record per carried leg: R (the record of the real entry) gets the leg's figures recomputed from
the broker fills captured by the server (FILLS_FIFO_V1 across the sessions of the leg); S is marked SUPERSEDED (kept,
with a pointer to R, never deleted, never counted). Nothing is guessed:
  * the carried quantity C comes from S (its carried leg's opened quantity less D's same-side fills inside the leg);
  * walking R's session fills backwards from C must reach flat at or before R was first seen (the leg's start);
  * the fills of the leg must build exactly ONE closed leg (fills_basis.build_legs) ending on D;
  * where a Kite-derived figure exists it must agree: S's carry derived from Kite `pnl` (D's realised) or R's carry
    derived from Kite's net average (the entry average). A pair that fails any check is reported and left alone.

Pure functions (no broker call) plus apply_with_backup, the --apply step of the holdings-sale repair CLI
(trades.holdings_sale_repair; dry run by default)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from trades import fills_basis

from shared.session import IST
PLAN_VERSION = "T-407/1"
SUPERSEDED = "SUPERSEDED"
CARRY_BASIS = "FILLS_FIFO_EARLIER_SESSION"   # carry price = the earlier session's own fills (FIFO remainder)
KITE_CARRY_BASES = ("DERIVED_FROM_KITE_PNL", "DERIVED_FROM_KITE_NET_AVERAGE", "KITE_NET_AVERAGE_NO_DAY_FILLS")
TOL = 0.011   # rupees / price ticks: figures are rounded to paise


def connect_ro(path: str | Path) -> sqlite3.Connection:
    """Read-only connection (WAL-aware; never writes): `mode=ro` + busy_timeout, as the project's helpers set."""
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA query_only = 1")
    conn.row_factory = sqlite3.Row
    return conn


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _day(value: str) -> str:
    return _parse(value).astimezone(IST).date().isoformat()


def session_day(pos: dict) -> str:
    return pos.get("session_date") or _day(pos["first_seen"])


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def dump(pos: dict) -> str:
    """The Tracker's own payload encoding (PersonalTracker._save)."""
    return json.dumps(pos, sort_keys=True, allow_nan=False)


def load_records(conn) -> list[dict]:
    out = []
    for row in conn.execute("SELECT id, status, payload FROM personal_positions ORDER BY first_seen").fetchall():
        pos = json.loads(row["payload"])
        pos["_row_status"], pos["_raw"] = row["status"], row["payload"]
        out.append(pos)
    return out


def _signed(fill: dict) -> int:
    return fill["quantity"] if fill["side"] == "BUY" else -fill["quantity"]


def _sorted(fills: list[dict]) -> list[dict]:
    return sorted(fills, key=lambda f: (f["at"], str(f.get("trade_id"))))


def _carried_quantity(dup: dict, day_fills: list[dict]) -> int | None:
    """C = the carried leg's opened quantity (S) less D's same-side fills inside that leg, at the first point where
    D's opposite-side fills reach the opened quantity (the leg's end)."""
    total = abs(int(dup.get("closed_quantity") or dup.get("quantity") or 0))
    side = dup.get("side")
    adds = closed = 0
    for fill in day_fills:
        if fill["side"] == side:
            adds += fill["quantity"]
        else:
            closed += fill["quantity"]
            if closed >= total:
                return total - adds if closed == total and total - adds > 0 else None
    return None


def _leg_start(earlier: list[dict], carried: int) -> int | None:
    """Index in `earlier` (sessions before D, oldest first) of the fill that opened the carried leg: walking back
    from the signed carried quantity, the first fill before which the contract was flat. None if never flat."""
    pos = carried
    for i in range(len(earlier) - 1, -1, -1):
        pos -= _signed(earlier[i])
        if pos == 0:
            return i
    return None


def _close(a, b) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= TOL


def plan_pair(keep: dict, dups: list[dict], fills: list[dict]) -> dict:
    """One carried leg: the corrected KEEP record and the SUPERSEDED duplicates, or a refusal with the reason."""
    from trades.personal_rules import lots_of   # same lots rule as the Tracker

    key, side = keep["position_key"], keep.get("side")
    close_day = _day(keep["closed_at"])
    out = {"position_key": key, "keep": keep["id"], "supersede": [d["id"] for d in dups], "close_day": close_day}
    if not dups:
        return {**out, "ok": False, "reason": "no carried record of the closing day: nothing to deduplicate"}
    if any(d.get("_row_status") != "CLOSED" or d.get("side") != side for d in dups):
        return {**out, "ok": False, "reason": "a carried record is not CLOSED or is on the other side"}
    mine = _sorted([f for f in fills if fills_basis.contract_key(f) == key])
    day_fills = [f for f in mine if _day(f["at"]) == close_day]
    earlier = [f for f in mine if _day(f["at"]) < close_day]
    dup = max(dups, key=lambda d: session_day(d))
    carried = _carried_quantity(dup, day_fills)
    if carried is None:
        return {**out, "ok": False, "reason": "carried quantity not derivable from the carried record and D's fills"}
    sign = 1 if side == "BUY" else -1
    start = _leg_start(earlier, sign * carried)
    if start is None:
        return {**out, "ok": False, "reason": f"the earlier fills never reach flat walking back from {carried}"}
    first = earlier[start]
    seen = _parse(keep.get("first_seen"))
    if _day(first["at"]) != session_day(keep) or _parse(first["at"]) > seen + timedelta(seconds=60):
        return {**out, "ok": False, "reason": "the carried leg did not start in the kept record's session before it "
                                              "was first seen"}
    leg_fills = earlier[start:] + day_fills
    legs = fills_basis.build_legs(leg_fills).get(key) or []
    if not legs or legs[0]["status"] != "CLOSED" or legs[0]["side"] != side or _day(legs[0]["exit_at"]) != close_day:
        return {**out, "ok": False, "reason": "the leg's fills do not build one leg closed on the closing day"}
    leg = legs[0]
    if not leg["realised_known"]:
        return {**out, "ok": False, "reason": "the leg's realised figure is unknown"}
    before_legs = fills_basis.build_legs(earlier[start:]).get(key) or []
    if len(before_legs) != 1 or before_legs[0]["status"] != "OPEN" or before_legs[0]["open_quantity"] != carried:
        return {**out, "ok": False, "reason": "the earlier sessions' fills do not leave the carried quantity open"}
    before = round(before_legs[0]["realised"], 2)   # partial exits of this leg booked before D
    today = round(leg["realised"] - before, 2)
    carry_price = before_legs[0]["open_avg"]        # FIFO remainder at the start of D, at the leg's own prices
    checks = []
    if dup.get("carry_basis") == "DERIVED_FROM_KITE_PNL":
        checks.append({"evidence": "Kite pnl of the flat row on D (carried record)", "kite": dup.get("realised"),
                       "fills": today, "ok": _close(dup.get("realised"), today)})
    if keep.get("carry_basis") in ("DERIVED_FROM_KITE_NET_AVERAGE", "KITE_NET_AVERAGE_NO_DAY_FILLS"):
        checks.append({"evidence": "Kite net average on D (kept record, while open)", "kite": keep.get("entry_price"),
                       "fills": leg["entry_avg"], "ok": _close(keep.get("entry_price"), leg["entry_avg"])})
    if not all(c["ok"] for c in checks):
        return {**out, "ok": False, "reason": "fills disagree with the Kite-derived figure", "kite_checks": checks}
    after = {k: v for k, v in keep.items() if not k.startswith("_")}
    previous = {k: keep.get(k) for k in ("status", "realised", "pnl_basis", "carry_basis", "entry_price", "avg_price",
                                         "exit_price", "exit_price_basis", "closed_at", "leg_no", "quantity",
                                         "closed_quantity")}
    after.update(
        status="CLOSED", closed_at=leg["exit_at"], exit_price=leg["exit_avg"], exit_price_basis="FILLS_AVERAGE_EXIT",
        realised=today, unrealised=0.0, pnl=0.0, leg_pnl=today, avg_price=leg["entry_avg"],
        entry_price=leg["entry_avg"], closed_quantity=leg["opened_qty"], max_quantity=leg["max_quantity"], leg_no=1,
        quantity=sign * leg["opened_qty"], avg_basis=fills_basis.BASIS, pnl_basis=fills_basis.BASIS,
        lots=lots_of(leg["opened_qty"], keep.get("lot_size")), leg_fills=leg["fills"], carry_basis=CARRY_BASIS,
        order_values=leg.get("order_values"), buy_value=leg.get("buy_value"), sell_value=leg.get("sell_value"),
        fill_list=leg.get("fill_list"), carried_into=close_day,
        carry_in={"day": close_day, "from_session": session_day(keep), "from_leg_no": keep.get("leg_no"),
                  "overnight_quantity": sign * carried, "carry_price": carry_price, "basis": CARRY_BASIS,
                  "realised_before": before})
    after["repaired"] = {"plan": PLAN_VERSION, "from": previous, "previous": keep.get("repaired"),
                         "superseded": [d["id"] for d in dups],
                         "reason": "T-407 audited repair: one record per carried leg; figures from the broker fills "
                                   "of the leg across sessions (FILLS_FIFO_V1)"}
    if after.get("anchor_entry") is None:
        after["anchor_entry"] = leg["first_entry_price"]
    changes = [{"id": keep["id"], "role": "KEEP", "status_before": keep["_row_status"], "status_after": "CLOSED",
                "closed_at_after": after["closed_at"], "before": keep["_raw"], "after": dump(after)}]
    for d in dups:
        sup = {k: v for k, v in d.items() if not k.startswith("_")}
        sup["status"] = SUPERSEDED
        sup["superseded"] = {"plan": PLAN_VERSION, "by": keep["id"], "status_before": d["_row_status"],
                             "reason": "duplicate record of the same carried leg (T-405); the kept record holds it"}
        changes.append({"id": d["id"], "role": "SUPERSEDE", "status_before": d["_row_status"],
                        "status_after": SUPERSEDED, "closed_at_after": d.get("closed_at"), "before": d["_raw"],
                        "after": dump(sup)})
    total = round(leg["realised"], 2)
    return {**out, "ok": True, "carried_quantity": carried, "carry_price": carry_price, "leg_realised": total,
            "realised_today": today, "realised_before": before, "kite_checks": checks or
            [{"evidence": "none on file (retired Kite-realised basis); fills only", "ok": True}], "changes": changes}


def build_plan(records: list[dict], fills: list[dict], created_at: str) -> dict:
    """Every earlier-session record closed on a later day, paired with the carried records of that key and day."""
    pairs, already = [], []
    for keep in records:
        if keep.get("_row_status") != "CLOSED" or not keep.get("closed_at") or keep.get("leg_no") is None:
            continue
        close_day = _day(keep["closed_at"])
        if session_day(keep) >= close_day:
            continue
        dups = [d for d in records if d is not keep and d.get("position_key") == keep.get("position_key")
                and d.get("carried") and session_day(keep) < session_day(d) <= close_day
                and d.get("_row_status") in ("OPEN", "CLOSED")]
        if not dups and keep.get("carried_into") == close_day:
            already.append(keep["id"])   # one record already: repaired by an earlier run, or carried in by the Tracker
            continue
        pairs.append(plan_pair(keep, dups, fills))
    changes = [c for p in pairs if p["ok"] for c in p["changes"] if c["before"] != c["after"]]
    body = {"version": PLAN_VERSION, "created_at": created_at, "pairs": [
        {k: v for k, v in p.items() if k != "changes"} for p in pairs], "already_repaired": already,
        "changes": changes}
    body["checksum"] = checksum(changes)
    return body


def checksum(changes: list[dict]) -> str:
    return digest(json.dumps(changes, sort_keys=True, separators=(",", ":")))


def table(plan: dict) -> list[str]:
    """Before/after per record: leg id, symbol, qty, entry, exit, realised, basis, status."""
    head = f"{'record':16} {'role':9} {'':6} {'symbol':22} {'leg':>3} {'qty':>6} {'entry':>10} {'exit':>10} " \
           f"{'realised':>11} {'basis':40} status"
    lines = [head, "-" * len(head)]
    for c in plan["changes"]:
        for tag, raw in (("before", c["before"]), ("after", c["after"])):
            p = json.loads(raw)
            basis = f"{p.get('pnl_basis')}/{p.get('carry_basis')}"
            lines.append(f"{c['id']:16} {c['role']:9} {tag:6} {str(p.get('tradingsymbol')):22} "
                         f"{str(p.get('leg_no')):>3} {str(p.get('quantity')):>6} {str(p.get('entry_price')):>10} "
                         f"{str(p.get('exit_price')):>10} {str(p.get('realised')):>11} {basis[:40]:40} "
                         f"{p.get('status')}")
    return lines


def apply_plan(conn, plan: dict, now_iso: str) -> dict:
    """Apply exactly the plan in ONE transaction (the caller has taken the backup). Each row must still hold the
    plan's `before` payload (or already its `after`: skipped, idempotent); anything else aborts with no change."""
    if checksum(plan["changes"]) != plan.get("checksum"):
        raise ValueError("plan checksum mismatch: the plan file was changed")
    applied, skipped = [], []
    conn.execute("BEGIN IMMEDIATE")
    try:
        for c in plan["changes"]:
            row = conn.execute("SELECT status, payload FROM personal_positions WHERE id=?", (c["id"],)).fetchone()
            if row is None:
                raise ValueError(f"{c['id']}: record missing")
            if row["payload"] == c["after"] and row["status"] == c["status_after"]:
                skipped.append(c["id"])
                continue
            if row["payload"] != c["before"] or row["status"] != c["status_before"]:
                raise ValueError(f"{c['id']}: record changed since the plan was made; make a new plan")
            conn.execute("UPDATE personal_positions SET status=?, closed_at=?, updated_at=?, payload=? WHERE id=?",
                         (c["status_after"], c["closed_at_after"], now_iso, c["after"], c["id"]))
            applied.append(c["id"])
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return {"applied": applied, "skipped": skipped}


def verify(conn, plan: dict) -> list[str]:
    """Ids whose stored payload/status is not the plan's `after`."""
    bad = []
    for c in plan["changes"]:
        row = conn.execute("SELECT status, payload FROM personal_positions WHERE id=?", (c["id"],)).fetchone()
        if row is None or row["payload"] != c["after"] or row["status"] != c["status_after"]:
            bad.append(c["id"])
    return bad


def apply_with_backup(tracker_db: str | Path, plan: dict, out_dir: str | Path, stamp: str, now_iso: str) -> int:
    """--apply of a dry-run plan (both repair CLIs): a SQLite backup of the Tracker DB first (VACUUM INTO, 0600, its
    integrity checked), then exactly the plan in ONE transaction (apply_plan: idempotent), then every row re-read
    (verify). Returns the exit code (0 = applied and verified)."""
    from trades.storage import TradeRepository

    if checksum(plan["changes"]) != plan.get("checksum"):
        raise SystemExit("plan checksum mismatch: the plan file was changed")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    repo = TradeRepository(Path(tracker_db))
    backup = out / f"tracker-before-{plan['version'].split('/')[0].lower()}-{stamp}.sqlite3"
    if backup.exists():
        raise SystemExit(f"backup target {backup} already exists; nothing applied")
    with repo.connect() as src:   # WAL + busy_timeout (project helper)
        if src.in_transaction:
            src.commit()
        src.execute("VACUUM INTO ?", (str(backup),))   # a consistent copy (the migrations' backup way)
    os.chmod(backup, 0o600)
    check = connect_ro(backup)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit(f"backup {backup} failed its integrity check; nothing applied")
    finally:
        check.close()
    print(f"backup {backup}")
    with repo.connect() as conn:
        level, conn.isolation_level = conn.isolation_level, None   # explicit BEGIN IMMEDIATE / COMMIT in apply_plan
        try:
            result = apply_plan(conn, plan, now_iso)
            bad = verify(conn, plan)
        finally:
            conn.isolation_level = level   # the pooled connection is shared by the thread
    print(f"applied {len(result['applied'])}, already applied {len(result['skipped'])}, checksum {plan['checksum']}")
    if bad:
        print(f"VERIFY FAILED for {bad}; restore from {backup}")
        return 1
    print("verified: every planned record holds its planned value")
    return 0


def write_private(path: Path, text: str) -> None:
    """A new file only the owner can read (plans hold account trade records)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def run_cli(argv: list[str] | None, *, prog: str, doc: str, version: str, plan_prefix: str, what: str, build) -> int:
    """The one command line of a stored-record repair (trades.repair_carried_fills, trades.repair_expiry_settlement):
    a dry run by default (``build(records, now)`` -> (plan, report lines); the plan is written as
    ``<plan_prefix>-<UTC stamp>.json``, nothing else is written), ``--apply --plan <file | latest>`` applies exactly a
    plan of this ``version``: refused while the change freeze holds (shared.session.live_data_write_refusal), a backup
    first, one transaction, every row re-read (``apply_with_backup``)."""
    import argparse
    from datetime import timezone

    import shared.session

    db = os.getenv("TRACKER_DB_PATH") or "/var/lib/core/tracker/tracker.sqlite3"
    ap = argparse.ArgumentParser(prog=f"python -m {prog}", description=doc.split("\n\n")[0])
    ap.add_argument("--db", default=db, help="the Tracker database (inside the trades container)")
    ap.add_argument("--out", default=None, help="folder for the plan and the backup (default: <db folder>/repairs)")
    ap.add_argument("--apply", action="store_true", help="apply --plan (a backup is taken first)")
    ap.add_argument("--plan", help="the plan file a dry run wrote (with --apply); 'latest' = the newest one in --out")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else Path(args.db).parent / "repairs"
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    if args.apply:
        if not args.plan:
            ap.error("--apply needs --plan")
        why = shared.session.live_data_write_refusal(now, f"{what} --apply")
        if why:
            raise SystemExit(why)
        plan_path = Path(args.plan)
        if args.plan == "latest":
            plans = sorted(out.glob(f"{plan_prefix}-*.json"))   # names carry a sortable UTC stamp
            if not plans:
                raise SystemExit(f"refused: no {plan_prefix}-*.json in {out}: run the dry run first")
            plan_path = plans[-1]
            print(f"plan {plan_path}")
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        if plan.get("version") != version:
            raise SystemExit(f"not a {version} plan")
        return apply_with_backup(args.db, plan, out, stamp, now.isoformat())
    conn = connect_ro(args.db)
    try:
        records = load_records(conn)
    finally:
        conn.close()
    plan, lines = build(records, now)
    path = out / f"{plan_prefix}-{stamp}.json"
    write_private(path, json.dumps(plan, indent=1, sort_keys=True))
    print("\n".join(lines))
    print(f"DRY RUN: nothing changed; plan {path}")
    return 0
