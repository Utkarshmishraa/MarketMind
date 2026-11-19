"""T-3611 step 5 (owner 14 Nov 2026, market intelligence): the news context of each sent alert, on the ONE alert lifecycle
(ideas/alerts/service.py is its writer; no second alert system).

When a READY alert is sent (alert_sent_messages), this records what the AI service's news store knew AT THAT MOMENT
(GET {AIAD_URL}/v1/news/context?at=<sent_at>: a known-before-T read, aiad.news.context) and one context label:
SUPPORTING_CATALYST / CONFLICTING_CATALYST (an event whose effect on the alert's instrument is known, against the alert's
side), UNVERIFIED_BREAKING_NEWS (reported, not official), RELATED_NEWS (linked, effect unknown), NO_RELEVANT_NEWS (store
fresh, nothing linked), NEWS_STALE (store not fresh), NEWS_UNAVAILABLE (ai down, timed out or the store never ran).
HIGH_EVENT_RISK comes from core's own event window stored with the sent alert (ideas/ideas/event_check.py: a scheduled
release, RBI / Budget day or results before the option's expiry / within the hold). Until the read is done the alert says
PROCESSING_PENDING.

Never blocking: the reads run in one background thread (``kick``), each with a short timeout; the Desk pass never waits
and an alert is sent, shown and taken whatever the news says. Later material news (a new catalyst, unverified breaking
news or a HIGH-severity event linked to the instrument after the alert went out) adds ONE append-only update per event
(alert_updates state NEWS_UPDATE, a NOTE: never the alert's lifecycle state). The sent alert is never changed, suppressed
or invalidated by news: a news warning is worded apart from a technical invalidation ("News warning, not a change to the
setup"). Rows of alert_news_context are append-only (migration 14). Information only, never a gate (D-006, D-013).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import threading
from datetime import datetime
from typing import Callable, Iterable

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

AT_SEND, LATER = "AT_SEND", "LATER"
NEWS_UPDATE = "NEWS_UPDATE"            # the alert_updates NOTE state (service.NOTES): never a lifecycle state
PENDING, UNAVAILABLE = "PROCESSING_PENDING", "NEWS_UNAVAILABLE"
EVENT_RISK = "HIGH_EVENT_RISK"
FETCH_TIMEOUT_S = 2.0                  # technical: one context read never waits longer
RETRY_SECONDS = 300                    # technical: an unanswered alert is asked again at most this often
LATER_SECONDS = 300                    # technical: a sent alert's later-news check at most this often
MAX_READS_PER_RUN = 12                 # technical: one background run's reads (the rest wait for the next run)
# the order labels are shown in (the first is the card's chip)
ORDER = ("CONFLICTING_CATALYST", EVENT_RISK, "UNVERIFIED_BREAKING_NEWS", "SUPPORTING_CATALYST", UNAVAILABLE,
         "NEWS_STALE", "RELATED_NEWS", "NO_RELEVANT_NEWS", PENDING)
WORDS = {"SUPPORTING_CATALYST": "News backs this side", "CONFLICTING_CATALYST": "News against this side",
         EVENT_RISK: "Big event before exit", "UNVERIFIED_BREAKING_NEWS": "Fresh report, not confirmed",
         "RELATED_NEWS": "News on it, direction unclear", "NO_RELEVANT_NEWS": "No linked news",
         "NEWS_STALE": "News feed not fresh", UNAVAILABLE: "News not available", PENDING: "News check pending"}
TONES = {"CONFLICTING_CATALYST": "act", EVENT_RISK: "act", "UNVERIFIED_BREAKING_NEWS": "act",
         "SUPPORTING_CATALYST": "info", "RELATED_NEWS": "info"}
NOTE = "News is a warning beside the alert, never a change to the setup: the alert stands as it was sent."
MAX_LINKS = 3

_tried: dict[str, float] = {}          # alert_id -> monotonic time of its last unanswered read
_checked: dict[str, float] = {}        # alert_id -> monotonic time of its last later-news read
_run_lock = threading.Lock()



def configured() -> bool:
    """True when this machine has an AI client token (the news context can be asked for)."""
    from shared.contracts.ai_client import client_token
    try:
        return bool(client_token())
    except Exception:  # noqa: BLE001 - an unreadable token file: not set up
        return False


def has_table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_news_context'").fetchone() \
        is not None


# ── the read of the AI service (the only network call; a fake is passed in tests) ──

async def _get(params: dict) -> dict | None:
    from ideas.loopback_url import service_client
    from shared.contracts.ai_client import client_token
    token = client_token()
    if not token:
        return None
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    async with service_client(FETCH_TIMEOUT_S) as client:
        r = await client.get(f"{base}/v1/news/context", params=params, headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


def fetch(at: str, symbol: str, side: str | None) -> dict | None:
    """The AI service's context of ``symbol`` known before ``at``; None when not set up, down, slow or not 200."""
    params = {"at": at, "symbol": symbol, **({"side": side} if side else {})}
    try:
        body = asyncio.run(asyncio.wait_for(_get(params), FETCH_TIMEOUT_S + 0.5))
    except Exception as exc:  # noqa: BLE001 - information only: the alert says NEWS_UNAVAILABLE
        log.warning("alert_news_context_fetch_failed error=%s symbol=%s wait_s=%s retry_min=%s", type(exc).__name__,
                    symbol, FETCH_TIMEOUT_S, RETRY_SECONDS // 60)
        return None
    return body if isinstance(body, dict) and isinstance(body.get("labels"), list) else None


# ── what one sent alert is about ──

def subject(message: dict, evidence: dict) -> tuple[str | None, str | None]:
    """(underlying symbol, BULLISH / BEARISH / None) of a sent alert, from what was stored when it was sent."""
    symbol = evidence.get("underlying") or (evidence.get("contract") or {}).get("underlying") or message.get("symbol")
    side = {1: "BULLISH", -1: "BEARISH"}.get(evidence.get("direction"))
    return (str(symbol).strip().upper() or None) if symbol else None, side


def event_risk(evidence: dict) -> dict | None:
    """{detail} when core's event window stored with the alert holds an event (to expiry / within the hold)."""
    window = evidence.get("event_window") if isinstance(evidence.get("event_window"), dict) else {}
    if window.get("state") != "EVENT_IN_WINDOW":
        return None
    return {"detail": str(window.get("detail") or "an event is in the window"), "window": window.get("window")}


def _links(body: dict, only: Iterable[str] | None = None) -> list[dict]:
    wanted = set(only) if only is not None else None
    out = []
    for event in body.get("events") or []:
        if wanted is not None and event.get("event_id") not in wanted:
            continue
        for e in event.get("evidence") or []:
            if e.get("url") and len(out) < MAX_LINKS:
                out.append({"title": str(e.get("title") or "")[:160], "url": str(e["url"]), "source": e.get("source_id"),
                            "official": bool(e.get("official")), "relation": event.get("relation")})
    return out


# ── the writer (the background run; tests call ``attach_in`` directly with a fake fetch and a fixed clock) ──

def _write(conn, msg: dict, phase: str, read_for: str, now: datetime, labels: list[str], body: dict | None,
           words: str) -> None:
    conn.execute("INSERT INTO alert_news_context (alert_id, session, idea_id, phase, read_for, read_at, label,"
                 " labels_json, store_status, context_json, words) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (msg["alert_id"], msg["session"], msg["idea_id"], phase, read_for, now.isoformat(), labels[0],
                  json.dumps(labels), (body or {}).get("store_status") or "UNAVAILABLE",
                  json.dumps(body or {}, ensure_ascii=False, default=str), words[:300]))


def rows_of(conn: sqlite3.Connection, alert_ids: Iterable[str]) -> dict[str, list[dict]]:
    ids, out = sorted({str(a) for a in alert_ids if a}), {}
    if not ids or not has_table(conn):
        return {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        for r in conn.execute(f"SELECT alert_id, phase, read_for, read_at, label, labels_json, store_status, context_json,"
                              f" words FROM alert_news_context WHERE alert_id IN ({','.join('?' * len(chunk))}) ORDER BY id",
                              chunk).fetchall():
            out.setdefault(r[0], []).append({"phase": r[1], "read_for": r[2], "read_at": r[3], "label": r[4],
                                             "labels": json.loads(r[5] or "[]"), "store_status": r[6],
                                             "context": json.loads(r[7] or "{}"), "words": r[8]})
    return out


def _later_words(body: dict, new: list[dict]) -> str:
    first = new[0]
    title = next((e.get("title") for e in first.get("evidence") or [] if e.get("title")), "a linked report")
    kind = {"SUPPORTING": "backs this side", "CONFLICTING": "is against this side"}.get(first.get("relation"))
    what = (f"News after this alert {kind}" if kind else
            "Fresh report after this alert, not confirmed" if first.get("unverified_breaking") else
            "Important news after this alert, direction unclear")
    more = f" (+{len(new) - 1} more)" if len(new) > 1 else ""
    return f"{what}: {title}{more}. News warning, not a change to the setup."


def attach_in(conn: sqlite3.Connection, session: str, now: datetime, *, fetch: Callable = fetch,
              mono: float | None = None, budget: int = MAX_READS_PER_RUN) -> dict:
    """One run over ``session``'s sent alerts: the at-send context of each alert without one (retried while the AI
    service does not answer, NEWS_UNAVAILABLE recorded once), then the later-news check of each still-open alert.
    Returns counts. Stops asking for the run once the AI service fails (one outage, one failed read)."""
    from ideas.alerts import lifecycle, service
    counts = {"at_send": 0, "unavailable": 0, "later": 0, "reads": 0}
    if not has_table(conn) or not service.has_sent_messages(conn):
        return counts
    from ideas import clock
    mono = clock.monotonic() if mono is None else mono
    sent = service.sent_messages(conn, session=session)
    have = rows_of(conn, [m["alert_id"] for m in sent])
    states = {k[1]: v for k, v in service.lifecycle_of(conn, [(session, m["idea_id"]) for m in sent]).items()}
    down = False
    for msg in sent:
        aid, rows = msg["alert_id"], have.get(msg["alert_id"], [])
        if down or counts["reads"] >= budget:
            break
        symbol, side = subject(msg.get("message") or {}, msg.get("evidence") or {})
        done = [r for r in rows if r["phase"] == AT_SEND and r["label"] != UNAVAILABLE]
        if not done:
            if symbol is None or (aid in _tried and mono - _tried[aid] < RETRY_SECONDS):
                continue
            counts["reads"] += 1
            body = fetch(msg["sent_at"], symbol, side)
            if body is None:
                down, _tried[aid] = True, mono
                if not rows:   # one NEWS_UNAVAILABLE row per alert; a later answer adds the real one
                    _write(conn, msg, AT_SEND, msg["sent_at"], now, [UNAVAILABLE], None, WORDS[UNAVAILABLE])
                    counts["unavailable"] += 1
                continue
            _tried.pop(aid, None)
            _checked[aid] = mono   # the later-news check starts LATER_SECONDS after this read
            _write(conn, msg, AT_SEND, msg["sent_at"], now, list(body["labels"]) or [UNAVAILABLE], body,
                   WORDS.get(body["labels"][0], "") if body["labels"] else WORDS[UNAVAILABLE])
            counts["at_send"] += 1
            continue
        track = states.get(str(msg["idea_id"])) or {}
        if track.get("alert_id") == aid and track.get("state") in lifecycle.TERMINAL:
            continue   # the idea ended: no later news is added to a closed alert
        if symbol is None or (aid in _checked and mono - _checked[aid] < LATER_SECONDS):
            continue
        counts["reads"] += 1
        _checked[aid] = mono
        body = fetch(now.isoformat(), symbol, side)
        if body is None:
            down = True   # nothing is said on a failed read: no update claims anything
            continue
        known = {e.get("event_id") for r in rows for e in (r["context"].get("events") or [])}
        new = [e for e in body.get("events") or [] if e.get("material") and e.get("event_id") not in known]
        if not new:
            continue
        words = _later_words(body, new)
        _write(conn, msg, LATER, now.isoformat(), now, list(body["labels"]) or ["RELATED_NEWS"],
               {**body, "events": new}, words)
        service._write_update(conn, {"session": msg["session"], "idea_id": msg["idea_id"], "alert_id": aid,
                                     "episode": msg.get("episode")},
                              {"state": NEWS_UPDATE, "at": now.isoformat(), "reason": "later news", "group": None,
                               "words": words}, service.LIFECYCLE)
        counts["later"] += 1
    return counts


def kick(store, now: datetime, *, fetch: Callable = fetch) -> bool:
    """Start one background run (never two at once) and return at once: the Desk pass never waits for the AI
    service. False when a run is already going."""
    if not configured() or not _run_lock.acquire(blocking=False):
        return False   # no AI client here: nothing to ask (the alerts say NEWS_UNAVAILABLE)
    from ideas.clock import IST
    session = now.astimezone(IST).date().isoformat()

    def run() -> None:
        try:
            with store.connect() as conn:
                attach_in(conn, session, now, fetch=fetch)
        except Exception:  # noqa: BLE001 - information only: retried on the next pass
            log.warning("alert_news_context_run_failed", exc_info=True)
        finally:
            _run_lock.release()
    threading.Thread(target=run, name="alert-news-context", daemon=True).start()
    return True


# ── the readers (alerts and Desk rows): plain words, labels, links ──

def _ist_clock(stamp: str) -> str:
    """'10:02 IST' of a stored read time (the stamp itself when it is no time)."""
    from ideas.clock import IST
    try:
        return datetime.fromisoformat(stamp).astimezone(IST).strftime("%H:%M IST")
    except (TypeError, ValueError):
        return str(stamp)


def view(rows: list[dict] | None, evidence: dict | None, ai_set_up: bool = True) -> dict:
    """{label, labels, text, tone, links, later, read_for, note, kind, status, tried_at} of one sent alert
    (PROCESSING_PENDING while its at-send read is not done). ``status``: read / pending / unavailable (the news was not
    read: ``tried_at`` is when, and the text says so)."""
    rows = rows or []
    at_send = [r for r in rows if r["phase"] == AT_SEND]
    head = next((r for r in reversed(at_send) if r["label"] != UNAVAILABLE), at_send[-1] if at_send else None)
    labels = list(head["labels"]) if head else [PENDING if ai_set_up else UNAVAILABLE]
    risk = event_risk(evidence or {})
    if risk:
        labels.append(EVENT_RISK)
    labels = sorted(dict.fromkeys(labels), key=lambda x: ORDER.index(x) if x in ORDER else len(ORDER))
    text = " · ".join(WORDS.get(x, x.lower().replace("_", " ")) for x in labels[:2])
    if risk:
        text += f" ({risk['detail'][:120]})"
    from ideas import news_sentiment   # T-4119: the Drishti news flow known when the alert was sent, with its measured value
    flow = news_sentiment.alert_words(((head or {}).get("context") or {}).get("drishti"), (evidence or {}).get("direction"))
    if flow:
        text += f" · {flow}"
    # T-3900 (17 Nov: the news read timed out and the alert went out with nothing saying so): an alert built without
    # its news context says the news was not read, and when it was tried
    tried = head["read_at"] if head and head["label"] == UNAVAILABLE else None
    if tried:
        text += f" (news not read at {_ist_clock(tried)}; asked again every {RETRY_SECONDS // 60} min)"
    elif head is None and not ai_set_up:
        text += " (news not read: no AI service is set up on this machine)"
    later = [{"at": r["read_at"], "words": r["words"], "links": _links(r["context"])} for r in rows if r["phase"] == LATER]
    return {"kind": "news_warning", "label": labels[0], "labels": labels, "text": text,
            "tone": TONES.get(labels[0], "mute"), "links": _links(head["context"]) if head else [], "sentiment": flow,
            "read_for": head["read_for"] if head else None, "store_status": head["store_status"] if head else None,
            "status": "unavailable" if UNAVAILABLE in labels else "pending" if PENDING in labels else "read",
            "tried_at": tried, "later": later, "note": NOTE}


def views(conn: sqlite3.Connection, alert_ids: Iterable[str]) -> dict[str, dict]:
    """{alert_id: view} of the sent alerts among ``alert_ids`` (an alert never sent through the lifecycle has none)."""
    from ideas.alerts import service
    ids = [str(a) for a in alert_ids if a]
    if not ids or not has_table(conn):
        return {}
    sent = {m["alert_id"]: m for m in service.sent_messages(conn, alert_ids=ids)}
    rows = rows_of(conn, sent)
    ready = configured()
    return {aid: view(rows.get(aid), m.get("evidence"), ready) for aid, m in sent.items()}


def compact(v: dict | None) -> dict | None:
    """The feed's small form (the alert list's budget): label, text, tone, the first links."""
    if not v:
        return None
    return {"label": v["label"], "text": v["text"], "tone": v["tone"], "links": v["links"][:2],
            "later": [x["words"] for x in v["later"]][-1:]}


__all__ = ["attach_in", "kick", "fetch", "view", "views", "compact", "subject", "event_risk", "NEWS_UPDATE"]
