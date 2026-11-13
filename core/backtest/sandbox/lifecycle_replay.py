"""T-3549 (owner 14 Nov 2026: "replay must run the new strategies"; never alert and then remove the alert): the alert
lifecycle of a recorded day, replayed with the live rule (ideas/alerts/lifecycle.step) over that day's Desk verdict log.

The live Desk worker pass records each idea's verdict whenever it changes (card_verdict_log, ideas/ideas/quiet_log.py:
TAKE / WATCH, the failing step, its words). ``block`` reads that log from a recorded day's store (a Test-a-day run's live
copy or a day snapshot), replays the lifecycle with the committed confirmation step (config/alerts.yaml lifecycle) and
reports, per idea: whether its READY alert would have sounded and when, every later update (no longer takeable, takeable
again, ended, expired), and the ideas that never confirmed (a flip that would have sounded before T-3549). When the
store also holds the live lifecycle (alert_updates, written from 16 Nov 2026 on), the replayed sends are compared with it.

RECONSTRUCTED: a change log has no pass count; each recorded change is one pass and a verdict that still held the
confirmation time later is observed once more then (lifecycle.replay). Read-only (mode=ro), SIMULATED, no Kite, no order.
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

from ideas.alerts import lifecycle

LABEL = "RECONSTRUCTED from the recorded Desk verdict log (SIMULATED replay of the alert lifecycle)"


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _has(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _session_end(session: date) -> datetime:
    """The end of the day's trading window (shared.session: the F&O close in the CAS era, the special session's own)."""
    import shared.session
    return shared.session.fetch_end(session)


def block(db: Path, session: date, cfg: dict | None = None) -> dict:
    """The lifecycle block of one recorded day (see the module docstring); a store without the verdict log says so."""
    cfg = cfg or lifecycle.load()
    day = session.isoformat()
    with _ro(db) as conn:
        if not _has(conn, "card_verdict_log"):
            return {"state": "UNAVAILABLE", "reason": "the recorded store has no Desk verdict log", "label": LABEL}
        verdicts = [dict(r) for r in conn.execute("SELECT idea_id, at, verdict, failing_check, reason, label FROM"
                                                  " card_verdict_log WHERE session=? ORDER BY id", (day,))]
        live = {}
        if _has(conn, "alert_updates"):
            for r in conn.execute("SELECT idea_id, at, state FROM alert_updates WHERE session=? AND state='READY'"
                                  " ORDER BY id", (day,)):
                live.setdefault(str(r["idea_id"]), r["at"])
    if not verdicts:
        return {"state": "EMPTY", "reason": "no Desk verdicts were recorded that day", "label": LABEL}
    got = lifecycle.replay(verdicts, cfg, day, end=_session_end(session))
    ideas = []
    for idea_id, one in sorted(got.items()):
        moves = one["transitions"]
        sent = next((m["at"] for m in moves if m["state"] == lifecycle.READY), None)
        ideas.append({"idea_id": idea_id, "label": one["track"].get("label") or "", "final": one["track"]["state"],
                      "sent_at": sent, "updates": [{"state": m["state"], "at": m["at"], "words": m["words"]} for m in moves],
                      **({"live_sent_at": live[idea_id]} if idea_id in live else {})})
    sent = [i for i in ideas if i["sent_at"]]
    flips = [i for i in sent if any(u["state"] == lifecycle.NO_LONGER_TAKEABLE for u in i["updates"])]
    compared = [i for i in ideas if i["idea_id"] in live]
    return {"state": "OK", "label": LABEL, "session": day,
            "confirm": {k: cfg[k] for k in ("confirm_passes", "confirm_seconds")},
            "counts": {"ideas": len(ideas), "sent": len(sent), "no_longer_takeable_after_send": len(flips),
                       "never_confirmed": sum(1 for i in ideas if i["final"] == lifecycle.NOT_CONFIRMED)},
            "live_compare": None if not live else {
                "live_sent": len(live), "same_send": sum(1 for i in compared if i["sent_at"]),
                "replay_only": sorted(i["idea_id"] for i in sent if i["idea_id"] not in live),
                "live_only": sorted(set(live) - {i["idea_id"] for i in sent})},
            "ideas": ideas}


def lines(out: dict) -> list[str]:
    """REPORT.md lines of the block."""
    head = ["## Alert lifecycle (RECONSTRUCTED)", ""]
    if out.get("state") != "OK":
        return [*head, f"- {out.get('reason') or out.get('state')}", ""]
    c = out["counts"]
    rows = [*head, f"- {out['label']}",
            f"- confirmation: {out['confirm']['confirm_passes']} passes over {out['confirm']['confirm_seconds']:g} s",
            f"- ideas {c['ideas']} · would sound {c['sent']} · no longer takeable after the sound {c['no_longer_takeable_after_send']}"
            f" · never confirmed (no sound) {c['never_confirmed']}"]
    if out.get("live_compare"):
        lc = out["live_compare"]
        rows.append(f"- live sounded {lc['live_sent']}; replay only {len(lc['replay_only'])}; live only {len(lc['live_only'])}")
    for i in out["ideas"][:40]:
        rows.append(f"- {i['label'] or i['idea_id']}: " + "; ".join(u["words"] for u in i["updates"]))
    return [*rows, ""]
