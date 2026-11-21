"""T-4336 stage 3, study S9: what the RECORDED data say about the owner's advisory limits, the alert hold and the dry-run book. RESEARCH, read-only.

The method is fixed in ``core/backtest/studies/t4336s3_recorded_data_preregistration.json`` (committed first). Reads copies of the trade tracker's
database (the owner's own journal), the ideas service's alerts and the dry-run book; writes aggregates only (no order id, symbol or account).

    python -m backtest.tools.calibration_records --tracker <tracker.sqlite3[.gz]> --ideas <orchestrator.sqlite3[.gz]> --out <folder>

No Kite call, no setting change.
"""
from __future__ import annotations

import argparse
import gzip
import json
import shutil
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest.tools import calibration_common as cc  # noqa: E402
from shared.observability.sqlite_pool import pooled_connection  # noqa: E402
from shared.session import IST  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336s3_recorded_data_preregistration.json"
WINDOWS = (15, 30, 60, 90)
STREAKS = (2, 3, 4)
HOLDS = (3, 10, 30, 60, 300)
MIN_GROUP = 30
SOUNDING = ("NEW_IDEA", "READY_TO_TAKE", "APPROACHING")
WITHDRAWN = ("RESOLVED", "DISMISSED", "UPDATE_NO_LONGER_TAKEABLE")


def unpack(path: Path, tmp: Path) -> Path:
    """``path`` itself, or its unpacked copy in ``tmp`` when it is a .gz copy of the backup (the live file is never opened)."""
    if str(path).endswith(".gz"):
        out = tmp / Path(path).name[:-3]
        with gzip.open(path, "rb") as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst)
        return out
    return path


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def legs(conn: sqlite3.Connection) -> list[dict]:
    """The closed legs of the journal: open and close time, profit or loss, underlying and side, IST session."""
    out = []
    for opened, closed, payload in conn.execute("select opened_at, closed_at, payload from personal_positions where status = 'CLOSED'"):
        try:
            p = json.loads(payload)
            pnl = p.get("leg_pnl")
            if pnl is None or not opened or not closed:
                continue
            under = p.get("underlying") or (p.get("levels") or {}).get("underlying") or str(p.get("display_name") or "").split(" ")[0]
            out.append({"opened": _time(opened), "closed": _time(closed), "pnl": float(pnl), "underlying": under, "side": p.get("option_type") or p.get("kind"),
                        "session": _time(opened).astimezone(IST).date().isoformat()})
        except (ValueError, TypeError):
            continue
    return sorted(out, key=lambda r: r["opened"])


def flags(rows: list[dict]) -> dict[str, list[bool]]:
    """Per leg: after_loss_W, streak_k and flip_W as pre-registered (the legs of the same session closed before this leg opened)."""
    out: dict[str, list[bool]] = defaultdict(list)
    for i, leg in enumerate(rows):
        before = sorted((r for r in rows[:i] + rows[i + 1:] if r["session"] == leg["session"] and r["closed"] <= leg["opened"]), key=lambda r: r["closed"])
        for w in WINDOWS:
            span = timedelta(minutes=w)
            out[f"after a loss within {w} min"].append(any(r["pnl"] < 0 and leg["opened"] - r["closed"] <= span for r in before))
            out[f"flip within {w} min"].append(any(r["pnl"] < 0 and r["underlying"] == leg["underlying"] and r["side"] != leg["side"] and leg["opened"] - r["closed"] <= span for r in before))
        for k in STREAKS:
            out[f"after {k} losses in a row"].append(len(before) >= k and all(r["pnl"] < 0 for r in before[-k:]))
    return out


def compare(rows: list[dict], flagged: list[bool], boot: int) -> dict:
    sessions = sorted({r["session"] for r in rows})
    idx = {s: i for i, s in enumerate(sessions)}
    tot, cnt, win = np.zeros((2, len(sessions))), np.zeros((2, len(sessions))), np.zeros((2, len(sessions)))
    for r, f in zip(rows, flagged):
        g, i = int(f), idx[r["session"]]
        tot[g, i] += r["pnl"]
        cnt[g, i] += 1
        win[g, i] += r["pnl"] > 0
    n = cnt.sum(axis=1)
    out = {"n_flagged": int(n[1]), "n_other": int(n[0])}
    if min(n) < MIN_GROUP:
        return {**out, "verdict": "INSUFFICIENT", "why": f"a group under {MIN_GROUP} legs"}
    draws = np.random.default_rng(cc.SEED).integers(0, len(sessions), size=(boot, len(sessions)))
    num, den = tot[:, draws].sum(axis=2), cnt[:, draws].sum(axis=2)
    ok = (den[0] > 0) & (den[1] > 0)
    d = num[1][ok] / den[1][ok] - num[0][ok] / den[0][ok]
    return {**out, "verdict": "EFFECT_MEASURED", "mean_pnl_flagged": float(tot[1].sum() / n[1]), "mean_pnl_other": float(tot[0].sum() / n[0]),
            "win_share_flagged": float(win[1].sum() / n[1]), "win_share_other": float(win[0].sum() / n[0]),
            "difference": float(tot[1].sum() / n[1] - tot[0].sum() / n[0]), "ci95": [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))]}


def journal(conn: sqlite3.Connection, boot: int) -> dict:
    rows = legs(conn)
    fl = flags(rows)
    return {"legs": len(rows), "sessions": len({r["session"] for r in rows}), "mean_pnl_all": float(np.mean([r["pnl"] for r in rows])) if rows else None,
            "flags": {name: compare(rows, v, boot) for name, v in fl.items()}}


def alert_lifecycle(conn: sqlite3.Connection) -> dict:
    kinds = ",".join(f"'{k}'" for k in SOUNDING)
    first = {a: _time(t) for a, t in conn.execute(f"select alert_id, first_fired_at from alerts where kind in ({kinds}) and first_fired_at is not null")}
    gone: dict[str, datetime] = {}
    marks = ",".join(f"'{w}'" for w in WITHDRAWN)
    for aid, at in conn.execute(f"select alert_id, at from alert_events where action in ({marks}) order by at"):
        if aid in first and aid not in gone:
            gone[aid] = _time(at)
    delays = sorted((gone[a] - first[a]).total_seconds() for a in gone)
    n = len(first)
    return {"alerts": n, "withdrawn_at_any_time": len(gone),
            "withdrawn_within_seconds": {str(t): {"alerts": sum(1 for d in delays if 0 <= d <= t), "share_of_all_alerts": (sum(1 for d in delays if 0 <= d <= t) / n) if n else None} for t in HOLDS},
            "median_seconds_to_withdrawal": float(np.median(delays)) if delays else None,
            "verdict": "EFFECT_MEASURED", "note": "what a hold of T seconds would have kept from sounding (never sounded, so never removed afterwards); passes are not recorded"}


def dry_run(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("select outcome, reason, planned_at, send_at, slippage_points from dry_run_orders").fetchall()
    outcomes: dict[str, int] = defaultdict(int)
    delays = []
    for outcome, reason, planned, sent, slip in rows:
        outcomes[outcome] += 1
        if planned and sent:
            delays.append((_time(sent) - _time(planned)).total_seconds())
    built = len(delays)
    return {"orders": len(rows), "outcomes": dict(outcomes), "with_a_send_time": built, "share_over_60_seconds": (sum(1 for d in delays if d > 60) / built) if built else None,
            "median_delay_seconds": float(np.median(delays)) if delays else None,
            "verdict": "INSUFFICIENT" if built < 20 else "EFFECT_MEASURED",
            "why": f"{built} orders have a send time (under 20): the dry-run book is still filling" if built < 20 else "measured"}


def run(tracker: Path, ideas: Path, boot: int = cc.BOOT) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        with pooled_connection(unpack(tracker, Path(tmp))) as t, pooled_connection(unpack(ideas, Path(tmp))) as o:
            return {"study": "T-4336 stage 3 S9: the owner's journal, the alert hold and the dry-run book", "label": "RESEARCH / RECORDED live sessions (15 Oct to 19 Nov 2026): aggregates only",
                    "prereg": PREREG.name, "prereg_sha256": cc.prereg_digest(PREREG), "S9a_journal": journal(t, boot), "S9b_alert_lifecycle": alert_lifecycle(o), "S9c_dry_run": dry_run(t)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tracker", type=Path, required=True)
    ap.add_argument("--ideas", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--boot", type=int, default=cc.BOOT)
    a = ap.parse_args(argv)
    result = run(a.tracker, a.ideas, a.boot)
    cc.write_json(a.out / "t4336s3_recorded_data.json", result)
    print(json.dumps({"legs": result["S9a_journal"]["legs"], "alerts": result["S9b_alert_lifecycle"]["alerts"], "dry_run": result["S9c_dry_run"]["outcomes"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
