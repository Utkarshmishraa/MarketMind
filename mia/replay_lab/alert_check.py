"""T-1027: replay past sessions through the idea engine AND the one alert service, and check every alert against the
written rules (TEST / HISTORICAL REPLAY only; no dummy data on a real run, no orders, no network, no live store).

    python -m replay_lab.alert_check --sessions 2026-10-16 [more] [--data-root PATH] [--warmup N]

What it does, in order:

1. Replays the idea engine (``replay_lab.replay_ideas.run``) over the recorded sessions, cached bars only (no fetch),
   persisting into a FRESH temporary SQLite file under TMPDIR. ``IdeaStore.save_ideas`` builds the inbox rows exactly
   as the live engine does (category, status, payload, event time). The live Orchestrator database and the shared
   replay database are never opened.
2. Creates a second fresh SQLite file with the production schema (``IdeaStore.initialize``: inbox + the numbered
   persistence migrations that create the alert tables) and feeds those inbox rows, in event-time order, through the
   production path ``orchestrator.alerts.service.report_inbox_row`` with ``now`` = the row's own replayed event time,
   calling ``expire_due`` at each step, so cooldown, expiry and supersede act on replayed time. (``Inbox.accept_in``
   reports with the wall clock, so step 1's own alert rows are ignored; the service functions already take ``now``,
   so no service change was needed.) A THIN option entry card is read through ``service.withdraw_watch_only`` at the
   same instant, as the live card read does; a historical day has no recorded live verdict, so only callers that
   supply one (the tests) exercise it.
3. Independently of the service code, ``expected_alerts`` derives what SHOULD happen from the written rules
   (config/alerts.yaml tiers / retired / service block, config/risk.yaml idea_gate.entry_events, the session close of
   config/ideas.yaml monitoring.approval_lapse.session_close).
4. Compares, per inbox row: MATCH, MISSING (expected, not raised), UNEXPECTED (raised, not expected),
   SUPPRESSED-AS-EXPECTED (cooldown), NO-ALERT-AS-EXPECTED, MISMATCH (both raised or both silent, but tier / expiry /
   decision differ); and per alert the state at each session close (expired / resolved / still open).
5. Writes ``alert_check_<first>_<last>.json`` and ``.md`` under ``replay_lab.paths.reports_dir()`` and prints a
   one-screen summary. Exit code 0 when nothing is MISSING / UNEXPECTED / MISMATCH, 1 otherwise.

Presentation and bookkeeping only: nothing here approves, sizes, sends or places an order.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

MIA = Path(__file__).resolve().parents[1]
ALERTS_YAML = MIA / "config" / "alerts.yaml"
RISK_YAML = MIA / "config" / "risk.yaml"
IDEAS_YAML = MIA / "config" / "ideas.yaml"
IST = timezone(timedelta(hours=5, minutes=30))
LABEL = "TEST / HISTORICAL REPLAY"

RAISE = ("FIRED", "REFIRED", "ESCALATED")   # decisions that show a new alert to the trader
RANK = {"info": 1, "action": 2, "critical": 3}
OPEN = ("FIRING", "ACKED")


def _parse(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _iso(at: datetime | None) -> str | None:
    return at.astimezone(timezone.utc).isoformat() if at else None


def _ist(at: datetime | str | None) -> str | None:
    at = _parse(at)
    return at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S IST") if at else None


# ── the written rules (read straight from the YAML files, not through the alert code) ────────────────────────────────

def load_rules(alerts_yaml: Path = ALERTS_YAML, risk_yaml: Path = RISK_YAML, ideas_yaml: Path = IDEAS_YAML) -> dict:
    alerts = yaml.safe_load(alerts_yaml.read_text(encoding="utf-8")) or {}
    risk = yaml.safe_load(risk_yaml.read_text(encoding="utf-8")) or {}
    ideas = yaml.safe_load(ideas_yaml.read_text(encoding="utf-8")) or {}
    tiers, svc = alerts["tiers"], alerts["service"]
    up = lambda xs: {str(x).upper() for x in xs or []}  # noqa: E731
    return {
        "critical": up(tiers["critical"]["events"]), "action": up(tiers["action"]["events"]),
        "idea_action_events": up(tiers["idea_action"]["events"]),
        "idea_action_categories": set(tiers["idea_action"]["categories"]),
        "held_categories": set(tiers["held"]["categories"]), "retired": up(alerts["retired"]["events"]),
        "entry_events": up((risk.get("idea_gate") or {}).get("entry_events")),
        "ttl": dict(svc["ttl_seconds"]), "ttl_by_kind": {str(k).upper(): v for k, v in (svc.get("ttl_by_kind") or {}).items()},
        "cooldown_default": float(svc["cooldown_seconds"]["default"]),
        "cooldown_by_kind": {str(k).upper(): float(v) for k, v in (svc["cooldown_seconds"].get("by_kind") or {}).items()},
        "supersedes": {str(k).upper(): up(v) for k, v in (svc.get("supersedes") or {}).items()},
        "session_close_spec": ((ideas.get("monitoring") or {}).get("approval_lapse") or {}).get("session_close"),
    }


def session_close(day: date, rules: dict) -> datetime | None:
    """The IST close the action TTL runs to (alerts.yaml: "until the IST session close"), resolved from the session
    schedule anchor in ideas.yaml monitoring.approval_lapse.session_close (NSE circular-sourced schedule)."""
    spec = rules.get("session_close_spec")
    if not spec:
        return None
    import market_schedule
    try:
        at = market_schedule.resolve_time(spec, day)
    except Exception:  # noqa: BLE001 - unknown close: the rule below falls back
        return None
    return datetime.combine(day, at, tzinfo=IST) if at else None


def _row_time(row: dict) -> datetime:
    return _parse(row.get("event_at")) or _parse(row.get("received_at"))


def expected_alerts(rows: list[dict], rules: dict, thin_ideas: frozenset = frozenset()) -> dict:
    """What SHOULD happen for each inbox row, from the written rules only. Returns ``{"rows": {event_id: expectation},
    "alerts": {key: final record}, "timeline": [...]}``. Each expectation names the rule it applied:

    R1  a retired alert type (alerts.yaml retired.events) is never an alert.
    R2  a WATCHLIST / INDEX_PLAN row is a watch card, never an alert.
    R3  a row held by the backtest gate (HELD_BACKTEST) or info-only (INFO_ONLY) is never an alert.
    R4  an entry event (risk.yaml idea_gate.entry_events) is an entry alert only while it can be approved
        (PENDING_APPROVAL); entry alerts are ACTION tier (visible, no sound: T-911 / R-090).
    R5  any other row: about a held position (tiers.held.categories, or a position_id) -> critical / action by
        tiers.critical / tiers.action, else info; not held -> ACTION when the type is in tiers.idea_action.events for an
        idea of tiers.idea_action.categories (T-502) that the trader tracks (AT-8: an approved link), else INFO.
    R6  one alert per (type, subject, IST session); the subject of an idea row is the idea.
    R7  the first report fires; a repeat while the alert is open refreshes it (no new alert; expiry stretches to
        repeat time + TTL) unless its tier is higher (escalates).
    R8  after the alert ended (expired / resolved): a higher tier escalates; a critical one fires again; otherwise the
        same alert is SUPPRESSED until service.cooldown_seconds (by kind, else default) after it ended, then fires again.
    R9  expiry = fire time + service.ttl_by_kind[type], else ttl_seconds[tier]; session_end = the session close, and at
        least 30 minutes after the fire time.
    R10 when a type fires, open alerts of the types it supersedes (service.supersedes) on the same subject and session
        are resolved (SUPERSEDED).
    R11 an entry card whose live quote is THIN is watch-only, never an entry alert (T-976): the entry alert raised
        for it is withdrawn when the card is read (resolved WATCH_ONLY_THIN), so it is never left open.
    """
    alerts: dict[tuple, dict] = {}
    out: dict[str, dict] = {}
    timeline: list[dict] = []

    def expire(now: datetime) -> None:   # R9: an open alert past its expiry is history
        for rec in alerts.values():
            if rec["state"] in OPEN and rec["expires_at"] <= now:
                rec.update(state="EXPIRED", ended_at=rec["expires_at"], end_reason="ttl")

    def ttl_until(kind: str, tier: str, fired: datetime) -> datetime:
        ttl = rules["ttl_by_kind"].get(kind, rules["ttl"].get(tier, rules["ttl"]["info"]))
        if ttl == "session_end":
            close = session_close(fired.astimezone(IST).date(), rules)
            floor = fired + timedelta(minutes=30)
            return max(close, floor) if close is not None else fired + timedelta(hours=8)
        return fired + timedelta(seconds=float(ttl))

    for row in rows:
        t = _row_time(row)
        expire(t)
        payload = row.get("payload") or {}
        kind = str(payload.get("event_type") or payload.get("decision") or "").upper()
        category, status = row.get("category"), row.get("status")
        base = {"event_id": row["event_id"], "kind": kind, "at": _iso(t)}

        def none(rule: str, why: str) -> None:
            out[row["event_id"]] = {**base, "decision": "NOT_ALERT", "rule": rule, "why": why}

        if not kind:
            none("R2", "row has no event type")
            continue
        if kind in rules["retired"]:
            none("R1", "retired alert type")
            continue
        if category in ("WATCHLIST", "INDEX_PLAN") or kind == "WATCHLIST":
            none("R2", "watch card")
            continue
        if status in ("HELD_BACKTEST", "INFO_ONLY"):
            none("R3", f"status {status}")
            continue
        held = category in rules["held_categories"] or bool(payload.get("position_id"))
        entry = kind in rules["entry_events"] and not held
        if entry and status != "PENDING_APPROVAL":
            none("R4", f"entry card not approvable (status {status})")
            continue
        if entry:
            tier, tier_rule = "action", "R4"
        elif held:
            tier = "critical" if kind in rules["critical"] else "action" if kind in rules["action"] else "info"
            tier_rule = "R5 held"
        else:
            # AT-8 (T-1042): ACTION only for an idea the trader tracks (approved: a WAITING_ENTRY / ENTERED link); a
            # historical replay has no approvals, so an unheld idea's STOP_HIT is INFO, like its TARGET_HIT
            tracked = bool(payload.get("tracked"))
            idea_action = (kind in rules["idea_action_events"] and category in rules["idea_action_categories"]
                           and bool(payload.get("idea_id")) and tracked)
            tier, tier_rule = ("action" if idea_action else "info"), "R5 not held"
        subject = (f"idea:{payload['idea_id']}" if payload.get("idea_id") else
                   f"pos:{payload['position_id']}" if payload.get("position_id") else f"ref:{row['event_id']}")
        session = t.astimezone(IST).date().isoformat()
        key = (kind, subject, session)
        rec = alerts.get(key)
        if rec is None:
            decision, rule = "FIRED", "R7 first report"
        elif rec["state"] in OPEN:
            if RANK[tier] > RANK[rec["tier"]]:
                decision, rule = "ESCALATED", "R7 higher tier while open"
            else:
                decision, rule = "REFRESHED", "R7 repeat while open"
        elif RANK[tier] > RANK[rec["tier"]]:
            decision, rule = "ESCALATED", "R8 higher tier after end"
        elif tier == "critical":
            decision, rule = "REFIRED", "R8 critical is never suppressed"
        else:
            until = rec["ended_at"] + timedelta(seconds=rules["cooldown_by_kind"].get(kind, rules["cooldown_default"]))
            decision, rule = (("SUPPRESSED", f"R8 cooldown until {_ist(until)}") if t < until
                              else ("REFIRED", "R8 cooldown passed"))
        exp = {**base, "decision": decision, "rule": f"{tier_rule}; {rule}", "tier": tier, "subject": subject,
               "session": session, "key": "|".join(key)}
        if decision in RAISE:
            rec = alerts.setdefault(key, {"key": "|".join(key), "kind": kind, "subject": subject, "session": session,
                                          "fires": 0})
            rec.update(tier=tier, state="FIRING", fired_at=t, expires_at=ttl_until(kind, tier, t), ended_at=None,
                       end_reason=None, fires=rec["fires"] + 1, idea_id=payload.get("idea_id"))
            exp["expires_at"] = _iso(rec["expires_at"])
            for lower in rules["supersedes"].get(kind, ()):   # R10
                other = alerts.get((lower, subject, session))
                if other and other["state"] in OPEN:
                    other.update(state="RESOLVED", ended_at=t, end_reason="SUPERSEDED")
                    timeline.append({"at": _iso(t), "key": other["key"], "change": f"RESOLVED SUPERSEDED by {kind}",
                                     "rule": "R10"})
            if entry and payload.get("idea_id") in thin_ideas:   # R11
                rec.update(state="RESOLVED", ended_at=t, end_reason="WATCH_ONLY_THIN")
                exp.update(decision="WITHDRAWN_THIN", rule=f"{exp['rule']}; R11 THIN card is watch-only")
                timeline.append({"at": _iso(t), "key": rec["key"], "change": "RESOLVED WATCH_ONLY_THIN", "rule": "R11"})
        elif decision == "REFRESHED":
            rec["expires_at"] = max(rec["expires_at"], ttl_until(kind, rec["tier"], t))
            exp["expires_at"] = _iso(rec["expires_at"])
        out[row["event_id"]] = exp
    return {"rows": out, "alerts": alerts, "timeline": timeline, "expire": expire}


def expected_state_at(alerts: dict, at: datetime) -> dict[str, dict]:
    """Expected state of every alert of the model at ``at`` (an open alert past its expiry reads EXPIRED)."""
    out = {}
    for rec in alerts.values():
        state, reason = rec["state"], rec["end_reason"]
        if state in OPEN and rec["expires_at"] <= at:
            state, reason = "EXPIRED", "ttl"
        out[rec["key"]] = {"state": state, "reason": reason}
    return out


# ── the production path, on replayed time ────────────────────────────────────────────────────────────────────────────

def _forbidden_paths() -> set[Path]:
    """Live / shared stores a check must never write: the Orchestrator database and the configured replay database."""
    out = {(MIA / "orchestrator" / "data" / "orchestrator.sqlite3").resolve()}
    if os.getenv("ORCHESTRATOR_DB_PATH", "").strip():
        out.add(Path(os.environ["ORCHESTRATOR_DB_PATH"]).expanduser().resolve())
    try:
        from orchestrator.test_mode import status
        out.add(Path(status()["database"]).resolve())
    except Exception:  # noqa: BLE001 - the replay settings path is also guarded by the fresh-file check
        pass
    return out


def _fresh_db(path: Path) -> Path:
    path = Path(path).resolve()
    if path in _forbidden_paths():
        raise SystemExit(f"refusing to write a live store: {path}")
    if path.exists():
        raise SystemExit(f"refusing to reuse an existing database: {path} (the check needs a fresh file)")
    return path


def inbox_rows(database: Path) -> list[dict]:
    """The inbox rows a replay persisted, in event-time order (ties in arrival order), as the inbox reads them."""
    conn = sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM notification_inbox ORDER BY COALESCE(event_at, received_at), rowid").fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
        item["test"] = bool(item.get("test"))
        item["history"] = json.loads(item.pop("history_json", None) or "[]")
        out.append(item)
    out.sort(key=lambda r: _row_time(r))   # stable: equal times keep arrival order
    return out


def replay_events(database: Path) -> dict:
    """What the replayed idea engine produced (all events, and which entry events stayed out of the inbox and why)."""
    conn = sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True)
    try:
        events = Counter(r[0] for r in conn.execute("SELECT type FROM idea_events"))
        silent = Counter((r[0] or "unknown") for r in conn.execute(
            "SELECT reason FROM idea_notify_log WHERE shown=0"))
        ideas = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
    finally:
        conn.close()
    return {"ideas": ideas, "events_by_type": dict(events), "entry_events_kept_out_of_inbox": dict(silent)}


EXITS = ("TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "TIME_EXIT",
         "EXPIRY_EXIT", "PLAN_EXIT", "CONVERTED", "IDEA_EXPIRED", "IDEA_CANCELLED", "IDEA_WITHDRAWN", "UNDERLYING_INVALIDATION")


def idea_summaries(database: Path, sessions: list[date]) -> list[dict]:
    """T-1054 (owner 18 Oct: "are we hiding the results where stop loss was hit?"): every idea the replay opened on the
    asked sessions with its levels and how it ended, wins and losses alike. An idea still open when the replayed data
    ends is OPEN_AT_END (outcome unknown), never dropped; an idea held out of the alert queue says why (e.g. min_score)."""
    wanted = {s.isoformat() for s in sessions}
    conn = sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True)
    try:
        ideas = conn.execute("SELECT idea_id, kind, symbol, side, family, status, opened_session, entry_at, payload_json "
                             "FROM ideas ORDER BY entry_at, idea_id").fetchall()
        events: dict[str, list] = {}
        for idea_id, kind, at, price in conn.execute("SELECT idea_id, type, at, price FROM idea_events ORDER BY at"):
            events.setdefault(idea_id, []).append((kind, at, price))
        held = {r[0]: r[1] for r in conn.execute("SELECT idea_id, reason FROM idea_notify_log WHERE shown=0")}
        shown = {r[0] for r in conn.execute("SELECT idea_id FROM idea_notify_log WHERE shown=1")}
    finally:
        conn.close()
    out = []
    for idea_id, kind, symbol, side, family, status, opened, entry_at, payload_json in ideas:
        if opened not in wanted:
            continue
        p = json.loads(payload_json or "{}")
        evs = events.get(idea_id, [])
        exit_ev = next((e for e in reversed(evs) if str(e[0]).upper() in EXITS), None)
        contract = p.get("contract") or {}
        out.append({"idea_id": idea_id, "symbol": symbol, "kind": kind, "side": side, "family": family,
                    "horizon": p.get("horizon"), "contract": contract.get("tradingsymbol"), "fired_at": _ist(entry_at),
                    "strike": contract.get("strike"), "option_type": contract.get("option_type") or contract.get("instrument_type"),
                    "fired_at_iso": _iso(_parse(entry_at)), "entry": p.get("entry"), "stop": p.get("stop"),
                    "targets": p.get("targets") or [], "outcome": str(exit_ev[0]).upper() if exit_ev else "OPEN_AT_END",
                    "outcome_at": _ist(exit_ev[1]) if exit_ev else None, "outcome_price": exit_ev[2] if exit_ev else None,
                    "alerted": idea_id in shown, "held_out": held.get(idea_id) if idea_id not in shown else None,
                    "events": [{"type": t, "at": _ist(a), "price": pr} for t, a, pr in evs]})
    return out


def through_service(rows: list[dict], alert_db: Path, thin_ideas: frozenset = frozenset(),
                    closes: list[datetime] = ()) -> dict:
    """Feed the rows through the production alert service in a fresh database, each at its own replayed time."""
    from orchestrator.alerts import service
    from orchestrator.ideas.store import IdeaStore
    store = IdeaStore(_fresh_db(alert_db), "REPLAY")   # same schema and migrations as production
    store.initialize()
    actual: dict[str, dict] = {}
    checkpoints: dict[str, dict] = {}
    pending = sorted(closes)

    def checkpoint(at: datetime) -> None:
        with store.connect() as conn:
            service.expire_due(conn, at)
            checkpoints[_iso(at)] = {v["alert_id"]: {"state": v["state"], "reason": v["resolve_reason"]}
                                     for v in service.read(conn, open_only=False, now=at, limit=5000)}

    for row in rows:
        t = _row_time(row)
        while pending and pending[0] <= t:
            checkpoint(pending.pop(0))
        with store.connect() as conn:
            expired = service.expire_due(conn, t)
            result = service.report_inbox_row(conn, row, t, None)
            alert = service.get(conn, result["alert_id"]) if result else None
        rec = {"decision": result["decision"] if result else "NOT_ALERT", "reason": result["reason"] if result else None,
               "alert_id": result["alert_id"] if result else None, "expired_before": expired}
        if alert:
            rec.update(tier=alert["severity"], fired_at=alert["fired_at"], expires_at=alert["expires_at"],
                       data_age_s=alert["data_age_s"], data_as_of=alert["data_as_of"], data_source=alert["data_source"])
        if result and result["decision"] in RAISE and (row.get("payload") or {}).get("idea_id") in thin_ideas:
            withdrawn = service.withdraw_watch_only(store, row, t)   # the live card read, at the same instant
            with store.connect() as conn:
                after = service.get(conn, result["alert_id"])
            rec.update(thin_withdrawn=withdrawn, state_after_read=after["state"] if after else None,
                       resolve_reason_after_read=after["resolve_reason"] if after else None)
        actual[row["event_id"]] = rec
    for at in pending:
        checkpoint(at)
    return {"rows": actual, "checkpoints": checkpoints}


# ── comparison and report ────────────────────────────────────────────────────────────────────────────────────────────

def _same_time(a, b, slack: float = 1.0) -> bool:
    a, b = _parse(a), _parse(b)
    return (a is None and b is None) or (a is not None and b is not None and abs((a - b).total_seconds()) <= slack)


def classify(expected: dict, actual: dict) -> tuple[str, list[str]]:
    """One row's verdict and the differences behind it."""
    exp, act = expected["decision"], actual["decision"]
    if exp == "WITHDRAWN_THIN":
        if act in RAISE and actual.get("state_after_read") == "RESOLVED" \
                and actual.get("resolve_reason_after_read") == "WATCH_ONLY_THIN":
            return "MATCH", []
        if act in RAISE:
            return "UNEXPECTED", ["THIN watch-only card left an open entry alert"]
        return "MISSING", [f"entry not reported as expected (service said {act})"]
    if exp in RAISE:
        if act not in RAISE:
            return "MISSING", [f"service said {act} ({actual.get('reason')})"]
        diffs = []
        if actual.get("tier") != expected["tier"]:
            diffs.append(f"tier {actual.get('tier')} != expected {expected['tier']}")
        if not _same_time(actual.get("expires_at"), expected.get("expires_at")):
            diffs.append(f"expires {_ist(actual.get('expires_at'))} != expected {_ist(expected.get('expires_at'))}")
        if not _same_time(actual.get("fired_at"), expected["at"]):
            diffs.append(f"fired {_ist(actual.get('fired_at'))} != event time {_ist(expected['at'])}")
        if act != exp:
            diffs.append(f"decision {act} != expected {exp}")
        return ("MISMATCH" if diffs else "MATCH"), diffs
    if act in RAISE:
        return "UNEXPECTED", [f"expected {exp} ({expected.get('rule')}); service raised {act} ({actual.get('reason')})"]
    if exp == act:
        return ("SUPPRESSED-AS-EXPECTED" if exp == "SUPPRESSED" else "NO-ALERT-AS-EXPECTED"), []
    return "MISMATCH", [f"expected {exp} ({expected.get('rule')}); service said {act} ({actual.get('reason')})"]


def check_rows(rows: list[dict], work_dir: Path, thin_ideas=frozenset(), rules: dict | None = None,
               sessions: list[date] | None = None) -> dict:
    """Expected vs the production service for these inbox rows (the core of the check; the tests call it directly)."""
    from orchestrator.alerts.model import alert_id
    rules = rules or load_rules()
    thin_ideas = frozenset(thin_ideas)
    days = sorted(set(sessions or []) | {_row_time(r).astimezone(IST).date() for r in rows})
    closes = [c for c in (session_close(d, rules) for d in days) if c is not None]
    model = expected_alerts(rows, rules, thin_ideas)
    actual = through_service(rows, Path(work_dir) / "alerts_replay.sqlite3", thin_ideas, closes)
    verdicts, per_row = Counter(), []
    for row in rows:
        exp, act = model["rows"][row["event_id"]], actual["rows"][row["event_id"]]
        verdict, diffs = classify(exp, act)
        verdicts[verdict] += 1
        payload = row.get("payload") or {}
        per_row.append({"verdict": verdict, "differences": diffs, "event_id": row["event_id"],
                        "event_time": _ist(_row_time(row)), "symbol": row.get("symbol"), "idea_id": payload.get("idea_id"),
                        "event_type": exp["kind"], "category": row.get("category"), "status": row.get("status"),
                        "expected": {k: exp.get(k) for k in ("decision", "tier", "expires_at", "rule", "why")},
                        "actual": {k: act.get(k) for k in ("decision", "reason", "tier", "fired_at", "expires_at",
                                                           "data_age_s", "data_source", "alert_id")}})
    state_checks = []
    for at in closes:
        got = actual["checkpoints"].get(_iso(at), {})
        for key, want in expected_state_at(model["alerts"], at).items():
            kind, subject, session = key.split("|", 2)
            if session != at.astimezone(IST).date().isoformat():
                continue
            have = got.get(alert_id(kind, subject, session))
            ok = have is not None and have["state"] == want["state"] and (
                want["state"] in OPEN or (have["reason"] or "ttl") == want["reason"] or want["state"] == "EXPIRED")
            state_checks.append({"at": _ist(at), "alert": key, "expected": want, "actual": have, "ok": ok})
            if not ok:
                verdicts["MISMATCH"] += 1
    timing = [{"alert": r["actual"]["alert_id"], "symbol": r["symbol"], "event_type": r["event_type"],
               "tier": r["actual"]["tier"], "event_time": r["event_time"], "fired_at": _ist(r["actual"]["fired_at"]),
               "delay_s": round((_parse(r["actual"]["fired_at"]) - _parse(model["rows"][r["event_id"]]["at"]))
                                .total_seconds(), 1) if r["actual"]["fired_at"] else None,
               "data_age_s": r["actual"]["data_age_s"], "data_source": r["actual"]["data_source"],
               "expires_at": _ist(r["actual"]["expires_at"])}
              for r in per_row if r["actual"]["decision"] in RAISE]
    return {"verdicts": dict(verdicts), "rows": per_row, "state_checks": state_checks, "timing": timing,
            "expected_timeline": model["timeline"], "session_closes": [_ist(c) for c in closes],
            "alert_db": str(Path(work_dir) / "alerts_replay.sqlite3")}


@contextlib.contextmanager
def _data_root(root: Path | None):
    """Point the replay (and its catalogue reads) at a recorded data root for the duration of the check (read only)."""
    from replay_lab import replay_ideas
    from replay_lab.tools import catalogue
    if root is None:
        yield
        return
    saved = (replay_ideas.DATA, replay_ideas.UNIVERSE, catalogue.CATALOGUE_DIR, catalogue.SNAPSHOT_DIR)
    replay_ideas.DATA, replay_ideas.UNIVERSE = root, root / "universe"
    if (root / "catalogue").is_dir():
        catalogue.CATALOGUE_DIR, catalogue.SNAPSHOT_DIR = root / "catalogue", root / "catalogue" / "snapshots"
    try:
        yield
    finally:
        replay_ideas.DATA, replay_ideas.UNIVERSE, catalogue.CATALOGUE_DIR, catalogue.SNAPSHOT_DIR = saved


def default_data_root() -> Path | None:
    """The first recorded data root with universe bars: MIA_BACKTEST_DATA_DIR, then config/backtest.yaml data.roots."""
    candidates = []
    if os.getenv("MIA_BACKTEST_DATA_DIR", "").strip():
        candidates.append(Path(os.environ["MIA_BACKTEST_DATA_DIR"]))
    try:
        from replay_lab.backtest import load_config, resolve
        candidates += [resolve(r) for r in (load_config().get("data") or {}).get("roots") or []]
    except Exception:  # noqa: BLE001
        candidates.append(MIA / "replay_lab" / "data")
    for path in candidates:
        if (path / "universe" / "day").is_dir() and any((path / "universe" / "day").glob("*.json")):
            return path
    return None


def available_sessions(root: Path | None, symbol: str = "RELIANCE") -> list[str]:
    path = (root or MIA / "replay_lab" / "data") / "universe" / "15minute" / f"{symbol}.json"
    if not path.is_file():
        files = sorted((path.parent).glob("*.json")) if path.parent.is_dir() else []
        if not files:
            return []
        path = files[0]
    candles = json.loads(path.read_text(encoding="utf-8")).get("candles") or []
    return sorted({str(c[0])[:10] for c in candles})


def replay(sessions: list[date], work_dir: Path, data_root: Path | None, warmup: int) -> tuple[dict, Path, int]:
    """Step 1: the idea replay into a fresh temporary database (cached bars only). Shrinks the warm-up when the
    catalogue has no snapshot for an earlier warm-up day (the replay refuses a later universe). Returns
    (replay report, idea database, warm-up used)."""
    from replay_lab import replay_ideas
    with _data_root(data_root):
        for used in range(warmup, -1, -1):
            database = _fresh_db(Path(work_dir) / f"ideas_replay_w{used}.sqlite3")
            try:
                report = asyncio.run(replay_ideas.run(sessions, fetch_missing=False, persist=True, warmup_sessions=used,
                                                      database=database, report_dir=Path(work_dir)))
                return report, database, used
            except ValueError as exc:
                if "catalogue snapshot" not in str(exc) or used == 0:
                    raise
    raise RuntimeError("unreachable")


def run_check(sessions: list[date], *, data_root: Path | None = None, warmup: int = 5, work_dir: Path | None = None,
              out_dir: Path | None = None) -> tuple[dict, int]:
    from replay_lab.paths import reports_dir
    work = Path(work_dir or tempfile.mkdtemp(prefix="alert_check_"))
    work.mkdir(parents=True, exist_ok=True)
    root = data_root or default_data_root()
    replay_report, ideas_db, used = replay(sessions, work, root, warmup)
    every = inbox_rows(ideas_db)
    wanted = set(sessions)   # a carried-in idea also brings its warm-up-day rows; only the asked sessions are checked
    rows = [r for r in every if _row_time(r).astimezone(IST).date() in wanted]
    result = check_rows(rows, work, sessions=sessions)
    failing = sum(result["verdicts"].get(k, 0) for k in ("MISSING", "UNEXPECTED", "MISMATCH"))
    report = {"label": LABEL, "generated_at": datetime.now(timezone.utc).isoformat(),
              "sessions": [s.isoformat() for s in sessions], "data_root": str(root) if root else None,
              "warmup_sessions_requested": warmup, "warmup_sessions_used": used,
              "replay": {k: replay_report.get(k) for k in ("symbols_with_data", "fno_symbols", "ideas_in_window",
                                                           "ideas_notified", "outcomes", "notes", "option_history_fetch",
                                                           "warmup_sessions", "config_version", "algorithm_version")},
              "produced": replay_events(ideas_db), "inbox_rows": len(rows), "ideas": idea_summaries(ideas_db, sessions),
              "warmup_day_rows_not_checked": len(every) - len(rows),
              "thin_check": "not judged: a historical replay has no recorded live quote verdict per entry card",
              "work_dir": str(work), "result": result, "failing": failing}
    target = Path(out_dir) if out_dir else reports_dir()
    target.mkdir(parents=True, exist_ok=True)
    name = f"alert_check_{min(sessions)}_{max(sessions)}"
    (target / f"{name}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (target / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    report["files"] = [str(target / f"{name}.json"), str(target / f"{name}.md")]
    return report, (1 if failing else 0)


def _examples(rows: list[dict], verdict: str, n: int = 5) -> list[str]:
    return [f"{r['event_time']} {r['symbol']} {r['event_type']}: {'; '.join(r['differences']) or r['expected']['rule']}"
            for r in rows if r["verdict"] == verdict][:n]


def markdown(report: dict) -> str:
    res, v = report["result"], report["result"]["verdicts"]
    raised = sum(1 for r in res["rows"] if r["actual"]["decision"] in RAISE)
    expected = sum(1 for r in res["rows"] if r["expected"]["decision"] in RAISE + ("WITHDRAWN_THIN",))
    lines = [f"# Alert check: {', '.join(report['sessions'])} ({LABEL})", "",
             "## In plain words", "",
             f"We replayed {', '.join(report['sessions'])} through the idea engine and the alert service, using the "
             f"recorded market data, with the clock set to each event's own time.",
             f"The engine produced {report['produced']['ideas']} ideas and {report['inbox_rows']} alert-queue rows. "
             f"The alert service raised {raised} alerts; the written rules expected {expected}.",
             ("Every alert matched the rules." if not report["failing"] else
              f"{report['failing']} problems need a look: {v.get('MISSING', 0)} missing, {v.get('UNEXPECTED', 0)} "
              f"unexpected, {v.get('MISMATCH', 0)} different (tier, expiry or state)."),
             f"Thin-liquidity cards: {report['thin_check']}.", "",
             "## Counts", "", "| Verdict | Rows |", "|---|---|"]
    lines += [f"| {k} | {n} |" for k, n in sorted(v.items())]
    for verdict in ("MISSING", "UNEXPECTED", "MISMATCH"):
        ex = _examples(res["rows"], verdict)
        bad_states = [s for s in res["state_checks"] if not s["ok"]] if verdict == "MISMATCH" else []
        if ex or bad_states:
            lines += ["", f"## {verdict} (examples)", ""] + [f"- {e}" for e in ex]
            lines += [f"- state at {s['at']} of {s['alert']}: expected {s['expected']}, service {s['actual']}"
                      for s in bad_states[:5]]
    lines += ["", "## Details", "",
              f"- Data root: {report['data_root']}; warm-up sessions used: {report['warmup_sessions_used']} "
              f"(requested {report['warmup_sessions_requested']})",
              f"- Queue rows of warm-up days (carried-in ideas), not checked: {report['warmup_day_rows_not_checked']}",
              f"- Idea events by type (warm-up days included): {report['produced']['events_by_type']}",
              f"- Entry events kept out of the queue (notification budget etc.): "
              f"{report['produced']['entry_events_kept_out_of_inbox']}",
              f"- Session closes checked: {res['session_closes']}; alert states checked: {len(res['state_checks'])}",
              f"- Replay notes: {report['replay'].get('notes')}",
              f"- Work files (temporary, never a live store): {report['work_dir']}"]
    return "\n".join(lines) + "\n"


def summary(report: dict) -> str:
    res, v = report["result"], report["result"]["verdicts"]
    raised = sum(1 for r in res["rows"] if r["actual"]["decision"] in RAISE)
    expected = sum(1 for r in res["rows"] if r["expected"]["decision"] in RAISE + ("WITHDRAWN_THIN",))
    out = [f"ALERT CHECK {', '.join(report['sessions'])} [{LABEL}]",
           f"ideas {report['produced']['ideas']} | queue rows {report['inbox_rows']} | raised {raised} | expected {expected}",
           "verdicts: " + ", ".join(f"{k} {n}" for k, n in sorted(v.items())),
           f"state checks at session close: {sum(s['ok'] for s in res['state_checks'])}/{len(res['state_checks'])} ok"]
    for verdict in ("MISSING", "UNEXPECTED", "MISMATCH"):
        out += [f"  {verdict}: {e}" for e in _examples(res["rows"], verdict, 3)]
    out += [f"report: {f}" for f in report.get("files", [])]
    out.append("RESULT: " + ("PASS (no missing / unexpected / mismatched alerts)" if not report["failing"]
                             else f"FAIL ({report['failing']} findings)"))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sessions", nargs="+", required=True, help="YYYY-MM-DD sessions to replay")
    parser.add_argument("--data-root", type=Path, default=None, help="recorded data root (universe/, catalogue/)")
    parser.add_argument("--warmup", type=int, default=5, help="warm-up sessions before the first (shrunk if needed)")
    parser.add_argument("--work-dir", type=Path, default=None, help="fresh folder for the temporary databases")
    parser.add_argument("--out-dir", type=Path, default=None, help="report folder (default replay_lab.paths.reports_dir)")
    args = parser.parse_args(argv)
    sessions = sorted(date.fromisoformat(s) for s in args.sessions)
    root = args.data_root or default_data_root()
    try:
        report, code = run_check(sessions, data_root=root, warmup=args.warmup, work_dir=args.work_dir,
                                 out_dir=args.out_dir)
    except FileNotFoundError as exc:
        days = available_sessions(root)
        print(f"replay data missing: {exc}. Data root {root}; sessions with 15-minute bars: "
              f"{', '.join(days) if days else 'none'}", file=sys.stderr)
        return 2
    print(summary(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
