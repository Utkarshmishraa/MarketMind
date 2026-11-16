"""After-close job ``mood_history`` (config/batches.yaml; jobs container, off-market, one heavy step at a time):
rebuilds the option-positioning part of the mood at each fixed read point of past sessions from market-data's verified
nightly chain archive (shared.contracts.snapshot_archive, read-only), with what followed, into jobs-state
``mood/mood_history.sqlite3`` (record.history_path; the ideas service reads it read-only).

Only option positioning can be rebuilt: the archive holds the chains and the index spot, not the breadth quotes, India
VIX, GIFT NIFTY or the news of that moment. So a rebuilt read carries that one part (its label says Not enough data);
it feeds that part's own record ("when option positioning read bearish at 10:15, NIFTY closed higher on a of b"),
never the overall label's record, which counts live reads only.

Premium change of a rebuilt leg = its price at the read minus its price at the previous archived session's last
snapshot (same expiry and strike); without that session the build-up votes are left out. Outcomes: the close = the
underlying at the session's last archived snapshot; the next hour = at the next archived session's open + next_hour_minutes.
At most ``--max-days`` sessions per run, oldest first, each one streamed (only the needed snapshots' rows are kept).
Exit 0 always for a normal result (nothing new is normal); 2 = config unreadable. No Kite call, never an order.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from ideas.mood import compose as comp
from ideas.mood import config as mood_config
from ideas.mood import parts as P
from ideas.mood import record as rec


def archived_days(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    out = []
    for d in root.iterdir():
        try:
            date.fromisoformat(d.name)
        except ValueError:
            continue
        if d.is_dir():
            out.append(d.name)
    return sorted(out)


def _hhmm(stamp: str) -> str:
    return str(stamp)[11:16]


def _mins(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def pick_snapshots(heads: list[dict], points: list[str], max_age_minutes: int = 5) -> dict:
    """{root: {"points": {point: head}, "last": head, "by_minute": {...}}} choosing, per root and minute, the nearest
    expiry; a point takes the newest snapshot at or before it, at most ``max_age_minutes`` old (a recorder gap leaves the
    point empty: a 10:00 chain is never labelled 12:45)."""
    by_root: dict[str, list[dict]] = {}
    for h in heads:
        if P.real(h.get("spot")) and h.get("expiry"):
            by_root.setdefault(h["symbol"], []).append(h)
    out = {}
    for root, hs in by_root.items():
        hs.sort(key=lambda h: (str(h["captured_at"]), str(h["expiry"])))
        nearest: dict[str, dict] = {}
        for h in hs:   # the nearest expiry per minute (sorted: the first of each minute)
            nearest.setdefault(str(h["captured_at"]), h)
        minutes = sorted(nearest)
        picks = {}
        for point in points:
            before = [m for m in minutes if _hhmm(m) <= point and _mins(point) - _mins(_hhmm(m)) <= int(max_age_minutes)]
            if before:
                picks[point] = nearest[before[-1]]
        out[root] = {"points": picks, "last": nearest[minutes[-1]] if minutes else None, "first": nearest[minutes[0]] if minutes else None}
    return out


def chain_of(rows: list[dict], prev_ltp: dict) -> dict:
    """The served chain shape (market_data/options.py) from archived rows of one snapshot."""
    strikes: dict[float, dict] = {}
    for r in rows:
        k = float(r["strike"])
        side = str(r["side"]).upper()
        ltp = r.get("ltp")
        before = prev_ltp.get((k, side))
        strikes.setdefault(k, {"strikePrice": k})[side] = {
            "openInterest": r.get("oi"), "changeinOpenInterest": r.get("oi_change"), "totalTradedVolume": r.get("volume"),
            "impliedVolatility": r.get("iv"), "lastPrice": ltp,
            "change": round(ltp - before, 2) if P.real(ltp) and P.real(before) else None}
    return {"strikes": [strikes[k] for k in sorted(strikes)]}


def rebuild_day(day: str, heads: list[dict], rows_by_id: dict, prev_last_ltp: dict, cfg: dict, points: list[str]) -> list[dict]:
    """The rebuilt reads of one session: [{symbol, point, mood, spot, close_spot}] (pure; fixture-tested)."""
    from ideas import market_context as mc
    picks = pick_snapshots(heads, points, int(cfg["record"].get("max_snapshot_age_minutes", 5)))
    out = []
    cfg_bu = {"buildup": {"atm_strikes_each_side": int(cfg["positioning"]["buildup_strikes_each_side"])}}
    for root, got in picks.items():
        last = got["last"]
        for point, h in got["points"].items():
            chain = chain_of(rows_by_id.get(h["snapshot_id"], []), prev_last_ltp.get((root, h["expiry"]), {}))
            atm = h.get("atm") if P.real(h.get("atm")) else h["spot"]
            band = mc.pcr_band(h.get("pcr"))
            pos = P.positioning(chain, atm, cfg, pcr_bias=(band or {}).get("bias"),
                                buildup=mc.atm_buildup(chain, atm, cfg_bu), max_pain=h.get("max_pain"),
                                source="archived option chain (rebuilt)", as_of=str(h["captured_at"]))
            mood = {**comp.compose([pos], cfg), "parts": [pos]}
            out.append({"symbol": root, "point": point, "mood": mood, "spot": float(h["spot"]),
                        "close_spot": float(last["spot"]) if last else None, "read_at": str(h["captured_at"])})
    return out


def _load_day(day: str, root: Path, want_ids: set | None = None):
    from shared.contracts import snapshot_archive as sa
    heads = sa.day_rows(day, "chain_snapshots", root)
    rows: dict = {}
    if want_ids is None:
        return heads, rows
    for r in sa.read_jsonl_gz(sa.verified_file(day, "chain_rows", root)):
        if r.get("snapshot_id") in want_ids:
            rows.setdefault(r["snapshot_id"], []).append(r)
    return heads, rows


def run(max_days: int, cfg: dict | None = None, archive_root: Path | None = None, store: rec.MoodStore | None = None,
        out=sys.stdout) -> dict:
    from shared.contracts import snapshot_archive as sa
    cfg = cfg or mood_config.load()
    root = archive_root or sa.archive_dir()
    store = store or rec.MoodStore(rec.history_path())
    sched = shared.session.load()
    days = archived_days(root)
    with store.connect() as conn:
        conn.execute(DAYS_TABLE)
        ledger = conn.execute("SELECT day, state, reason FROM mood_history_days").fetchall()
    # a day skipped because its archive did not exist yet is tried again once the archive is there (its manifest is
    # written last); a day skipped for any other reason (a broken file) stays skipped, with why
    done = {d for d, state, reason in ledger
            if not (state == "SKIPPED" and str(reason).startswith("no option-chain archive") and sa.read_manifest(d, root))}
    todo = [d for d in days if d not in done][: int(max_days)]
    minutes = float(cfg["record"]["next_hour_minutes"])
    summary = {"archived_days": len(days), "rebuilt_days": [], "skipped": [], "reads": 0}
    for day in todo:
        try:
            pts = [label for label, _ in mood_config.read_points(cfg, date.fromisoformat(day), sched)]
            heads, _ = _load_day(day, root)
            picks = pick_snapshots(heads, pts, int(cfg["record"].get("max_snapshot_age_minutes", 5)))
            want = {h["snapshot_id"] for g in picks.values() for h in g["points"].values()}
            _, rows = _load_day(day, root, want)
            prev = previous_last_ltp(days, day, root)
            built = rebuild_day(day, heads, rows, prev, cfg, pts)
        except sa.SnapshotArchiveUnavailable as exc:
            summary["skipped"].append(f"{day}: {exc}")
            mark_day(store, day, "SKIPPED", str(exc))   # never retried every night (a day stays skipped, with why)
            continue
        for b in built:
            store.put_read(day=day, point=b["point"], symbol=b["symbol"], basis=rec.REBUILT, read_at=b["read_at"],
                           mood=b["mood"], spot=b["spot"])
            if b["close_spot"]:
                store.set_close(day, b["symbol"], b["close_spot"])
        mark_day(store, day, "REBUILT" if built else "NO_READS", f"{len(built)} reads")
        summary["rebuilt_days"].append(day)
        summary["reads"] += len(built)
        fill_previous_next_hour(store, days, day, root, minutes, sched)
    print(f"mood history: {summary['reads']} reads rebuilt over {len(summary['rebuilt_days'])} sessions; "
          f"{len(days)} sessions archived; {len(summary['skipped'])} skipped", file=out)
    for line in summary["skipped"]:
        print(f"  skipped {line}", file=out)
    return summary


DAYS_TABLE = ("CREATE TABLE IF NOT EXISTS mood_history_days (day TEXT PRIMARY KEY, state TEXT NOT NULL, "
              "reason TEXT NOT NULL)")


def mark_day(store: rec.MoodStore, day: str, state: str, reason: str) -> None:
    with store.connect() as conn:
        conn.execute(DAYS_TABLE)
        conn.execute("INSERT OR REPLACE INTO mood_history_days VALUES (?,?,?)", (day, state, reason[:300]))


def previous_last_ltp(days: list[str], day: str, root: Path) -> dict:
    """{(root, expiry): {(strike, side): ltp}} of the previous archived session's last snapshot per root and expiry."""
    from shared.contracts import snapshot_archive as sa
    earlier = [d for d in days if d < day]
    if not earlier:
        return {}
    prev = earlier[-1]
    try:
        heads = sa.day_rows(prev, "chain_snapshots", root)
    except sa.SnapshotArchiveUnavailable:
        return {}
    last: dict = {}
    for h in heads:
        key = (h["symbol"], h["expiry"])
        if key not in last or str(h["captured_at"]) > str(last[key]["captured_at"]):
            last[key] = h
    ids = {h["snapshot_id"]: key for key, h in last.items()}
    out: dict = {}
    for r in sa.read_jsonl_gz(sa.verified_file(prev, "chain_rows", root)):
        key = ids.get(r.get("snapshot_id"))
        if key and P.real(r.get("ltp")):
            out.setdefault(key, {})[(float(r["strike"]), str(r["side"]).upper())] = r["ltp"]
    return out


def fill_previous_next_hour(store: rec.MoodStore, days: list[str], day: str, root: Path, minutes: float, sched) -> None:
    """The previous archived session's rebuilt reads get their next-hour outcome from this session's spot at
    open + minutes (only when this session is that one's next trading session)."""
    from shared.contracts import snapshot_archive as sa
    earlier = [d for d in days if d < day]
    if not earlier:
        return
    prev = earlier[-1]
    if shared.session.next_session(date.fromisoformat(prev), schedule=sched).isoformat() != day:
        return
    opened = shared.session.session_open_at(date.fromisoformat(day), "CM_CAS", sched)
    if opened is None:
        return
    target = f"{(opened + timedelta(minutes=minutes)):%H:%M}"
    try:
        heads = sa.day_rows(day, "chain_snapshots", root)
    except sa.SnapshotArchiveUnavailable:
        return
    for sym, got in pick_snapshots(heads, [target]).items():
        h = got["points"].get(target)
        if h:
            store.set_next_hour(prev, sym, day, float(h["spot"]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ideas.mood.history_job")
    ap.add_argument("--max-days", type=int, default=20)
    args = ap.parse_args(argv)
    try:
        cfg = mood_config.load()
    except mood_config.MoodConfigError as exc:
        print(f"mood history: {exc}", file=sys.stderr)
        return 2
    run(args.max_days, cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
