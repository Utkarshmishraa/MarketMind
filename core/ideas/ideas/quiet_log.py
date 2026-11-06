"""T-3111 (owner 6 Nov 2026 evening: "why was this quiet at 10:30" could not be answered; the Desk's verdict and why_none
were computed per read and lost, and a strike refusal lived in memory): the stored record of why an idea was quiet.

* ``card_verdict_log``: one row per card each time its Desk verdict changes (desk_action.stamp: TAKE, or the failing
  check), written by the monitor worker pass only. A GET never writes (T-442).
* ``desk_pass_counts``: the counts of why_none whenever they change, and the lane counters of a screening pass.
* ``strike_first_refusals``: the first strike refusal of a session per "<underlying> <side>" (T-3003), so a late entry
  still says when it was first held back after a restart.
* ``day_story``: the end-of-day read: what fired, what it did on paper, why anything was held.

Recording and reading only: nothing here decides, approves, sizes or places anything. Tables: persistence migration 9.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any, Iterable

from ideas import clock as clk
from ideas.ideas.journal import TEXT_MAX
from ideas.ideas.series import IST

_log = logging.getLogger(__name__)
LANE_COUNTERS = ("fast_universe", "fast_checked", "fast_skipped", "fast_hot", "fast_screened", "fast_armed", "fast_screen",
                 "fast_screen_skipped", "screen_oldest_wait_s", "fast_no_bars", "fast_no_prior_day", "scanner_listed",
                 "scanner_checked")


def _session(now: datetime) -> str:
    return now.astimezone(IST).date().isoformat()


def _last_verdicts(conn, session: str) -> dict[str, str]:
    """{idea id: its newest stored check} of the session (TAKE rows store the group ``take``)."""
    rows = conn.execute("SELECT idea_id, failing_check FROM card_verdict_log WHERE id IN"
                        " (SELECT MAX(id) FROM card_verdict_log WHERE session=? GROUP BY idea_id)", (session,)).fetchall()
    return {r[0]: r[1] for r in rows}


def record_verdicts(store, seen: Iterable[tuple[dict, str | None]], why: dict, now: datetime) -> int:
    """One row per card whose check changed since its last row, plus the pass's counts when they changed. ``seen`` =
    desk_action.stamp's (row, why group) pairs. Returns the card rows written; never raises into the worker pass."""
    session = _session(now)
    try:
        with store.connect() as conn:
            last = _last_verdicts(conn, session)
            written = 0
            for item, group in seen:
                pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
                idea_id = pay.get("idea_id")
                if not idea_id or group is None or last.get(str(idea_id)) == group:
                    continue
                last[str(idea_id)] = group
                contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
                conn.execute("INSERT INTO card_verdict_log (session, idea_id, event_id, symbol, label, at, verdict,"
                             " failing_check, reason) VALUES (?,?,?,?,?,?,?,?,?)",
                             (session, str(idea_id), item.get("event_id"), pay.get("symbol") or item.get("symbol"),
                              contract.get("display_name") or contract.get("label") or contract.get("tradingsymbol"),
                              now.isoformat(), str(item.get("desk_action") or ""), group,
                              str(item.get("watch_reason") or item.get("why_take") or "")[:TEXT_MAX]))
                written += 1
            counts = {"setups": why.get("setups"), "ready": why.get("ready"), "counts": why.get("counts") or []}
            text = json.dumps(counts, sort_keys=True, separators=(",", ":"))
            before = conn.execute("SELECT counts_json FROM desk_pass_counts WHERE session=? AND lane='desk'"
                                  " ORDER BY id DESC LIMIT 1", (session,)).fetchone()
            if counts["setups"] and (before is None or before[0] != text):
                conn.execute("INSERT INTO desk_pass_counts (session, lane, at, counts_json) VALUES (?,?,?,?)",
                             (session, "desk", now.isoformat(), text))
        return written
    except Exception:  # noqa: BLE001 - recording only; the next pass writes what is still different
        _log.warning("card_verdict_log_failed", exc_info=True)
        return 0


def record_lane_pass(store, timeliness: dict, now: datetime) -> None:
    """The screening lane's counters of one pass (ideas.service state.timeliness), which otherwise live in memory until
    the next restart. Never raises into the pass."""
    counts = {k: timeliness.get(k) for k in LANE_COUNTERS}
    try:
        with store.connect() as conn:
            conn.execute("INSERT INTO desk_pass_counts (session, lane, at, counts_json) VALUES (?,?,?,?)",
                         (_session(now), "fast", now.isoformat(), json.dumps(counts, sort_keys=True, separators=(",", ":"))))
    except Exception:  # noqa: BLE001 - recording only
        _log.warning("lane_pass_counts_failed", exc_info=True)


def remember_refusals(store, first: dict, session: date) -> None:
    """Keep the session's first strike refusals (service.note_first_refusals' dict). The first row of a key wins, so a
    pass after a restart never moves it later."""
    day = session.isoformat()
    rows = [(day, key, str(rec.get("at") or ""), json.dumps(rec, sort_keys=True, default=str))
            for key, rec in first.items() if isinstance(rec, dict) and rec.get("session") == day]
    if not rows:
        return
    try:
        with store.connect() as conn:
            conn.executemany("INSERT OR IGNORE INTO strike_first_refusals (session, side_key, first_at, record_json)"
                             " VALUES (?,?,?,?)", rows)
    except Exception:  # noqa: BLE001 - recording only: the memory copy still answers until a restart
        _log.warning("strike_first_refusals_write_failed", exc_info=True)


def stored_refusals(store, session: date) -> dict[str, dict]:
    """{side key: the first refusal record} stored for the session ({} when unreadable: the memory copy starts empty)."""
    try:
        with store.connect() as conn:
            rows = conn.execute("SELECT side_key, record_json FROM strike_first_refusals WHERE session=?",
                                (session.isoformat(),)).fetchall()
    except Exception:  # noqa: BLE001
        _log.warning("strike_first_refusals_read_failed", exc_info=True)
        return {}
    return {r[0]: json.loads(r[1]) for r in rows}


def _paper(ledger_row: dict | None, idea: dict, events: list[str], built: bool) -> dict:
    """What the idea did on paper: the nightly ledger row when built, else its stored last event. Always labelled."""
    if ledger_row is not None:
        return {"basis": "paper ledger (1 lot, net after costs)", "status": ledger_row.get("status"),
                "net_r": ledger_row.get("net_r"), "net_rupees_1_lot": ledger_row.get("net_rupees_1_lot"),
                "label": "PAPER / SIMULATED"}
    basis = ("not in the paper ledger" if built else "tonight's paper ledger not built yet: the idea's own last event")
    return {"basis": basis, "status": idea.get("status"), "last_event": events[-1] if events else None,
            "net_r": None, "net_rupees_1_lot": None, "label": "PAPER / SIMULATED"}


def day_story(store, ledger, session: date, now: datetime | None = None) -> dict[str, Any]:
    """The end-of-day read of one session, per idea with an alert or a stored verdict: what fired, what it did on paper,
    what held it (its last stored check, how many times the check changed), plus the last counts of the Desk and the
    screening lane. Read-only. An idea with neither an alert nor a verdict is in why_quiet's family counts, not here."""
    from ideas.alerts import service
    from ideas.day_review import _ledger_rows
    from ideas.ideas.desk_action import NOT_READY_WORDS
    day = session.isoformat()
    with store.connect() as conn:
        alerts = [a for a in service.read(conn, open_only=False, day=day, limit=5000, now=now) if a.get("idea_id")]
        rows = conn.execute("SELECT idea_id, label, symbol, at, verdict, failing_check, reason FROM card_verdict_log"
                            " WHERE session=? ORDER BY id", (day,)).fetchall()
        passes = conn.execute("SELECT lane, at, counts_json FROM desk_pass_counts WHERE session=? ORDER BY id", (day,)).fetchall()
    fired: dict[str, list[dict]] = {}
    for a in sorted(alerts, key=lambda x: str(x.get("first_fired_at") or x.get("fired_at") or "")):
        fired.setdefault(str(a["idea_id"]), []).append({"kind": a["kind"], "at": a.get("first_fired_at") or a.get("fired_at"),
                                                        "tier": a["tier"], "title": a.get("title")})
    verdicts: dict[str, list] = {}
    for r in rows:
        verdicts.setdefault(r[0], []).append(r)
    ids = sorted({*fired, *verdicts})
    ideas = store.ideas_by_id(ids)
    try:
        ledger_rows, built_at = _ledger_rows(ledger, day)
    except Exception as exc:  # noqa: BLE001 - the story is still told, without the ledger, and says so
        _log.warning("day_story_ledger_unreadable error=%s", type(exc).__name__)
        ledger_rows, built_at = None, None
    out = []
    for idea_id in ids:
        idea = ideas.get(idea_id) or {}
        contract = idea.get("contract") if isinstance(idea.get("contract"), dict) else {}
        history = verdicts.get(idea_id) or []
        last = history[-1] if history else None
        events = [str(e.get("type")) for e in idea.get("events") or []]
        check = last[5] if last else None
        out.append({"idea_id": idea_id, "symbol": idea.get("symbol") or (last[2] if last else None),
                    "contract": contract.get("display_name") or contract.get("label") or (last[1] if last else None),
                    "fired": fired.get(idea_id, []),
                    "paper": _paper((ledger_rows or {}).get(idea_id), idea, events, ledger_rows is not None),
                    "held": None if last is None else {
                        "ready": check == "take", "check": check,
                        "words": "ready to take" if check == "take" else NOT_READY_WORDS.get(check, str(check).replace("_", " ")),
                        "reason": last[6], "since": last[3], "changes": len(history)}})
    out.sort(key=lambda r: str((r["fired"][0]["at"] if r["fired"] else (r["held"] or {}).get("since")) or ""))
    desk = next((json.loads(p[2]) for p in reversed(passes) if p[0] == "desk"), None)
    lane = next((json.loads(p[2]) for p in reversed(passes) if p[0] == "fast"), None)
    return {"session": day, "as_of": (now or clk.now()).astimezone(IST).isoformat(), "ideas": out, "desk_counts": desk, "lane_counts": lane,
            "lane_passes": sum(p[0] == "fast" for p in passes), "ledger_built_at": built_at,
            "basis": "Every idea with an alert or a stored Desk verdict. Paper figures are simulated, never a trade. "
                     "The verdict is stored when it changes; before 7 Nov 2026 nothing was stored."}
