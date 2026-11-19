"""T-3651 (owner 15 Nov 2026): the market-data second opinion on every sent alert: its fact log, the model's score and
the Ideas card badge "Numbers + market data agree / disagree / measuring" with a small Act now sort tilt. Never a gate.

Order, so nothing waits: the alert fires on its rule at bar close and is sent by the lifecycle (ideas/alerts/service.py);
only AFTER that, one background thread (``kick``, beside the news context's) records for each sent alert what was known
before it fired (T = its sent time) and asks ai/ for the score. The Desk pass, the alert, its sound and the card never
wait for any of it: a card without a score says "measuring".

Facts (``FACTS_SCHEMA``), each from its owner through a shared reader, none read from another service's store:
  market_chain / own_chain  market-data's recorded option chain before T (GET /api/snapshots/chain-facts,
                            shared.contracts.market_data_client.chain_facts): PCR and its change, OI change, ATM IV and
                            its change, max-pain distance. NIFTY for every alert; the alert's own index chain for an index
                            alert (UNKNOWN for a stock: the recorder keeps index chains).
  news                      the alert's at-send news labels (ideas/alerts/news_context.py: ai's known-before-T read at T).
  similar                   the record of alerts like it (ideas/alerts/alert_confidence.py: the table built up to the
                            night before, so known before T).
A source that cannot be had is recorded as ``UNKNOWN`` with its reason, never as 0.

When the idea closes (idea_outcomes.closed, this store), its OUTCOME row joins (first target before the stop: the
model's target). Rows are append-only (alert_fact_log, migration 15): FACTS, SCORE (a score that came later), OUTCOME.
The backfill (``python -m ideas.alerts.second_opinion ...``) writes the same facts, source BACKFILL, for the alerts
already held, only from data stored before each alert's time.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)   # routed through shared.observability by the service setup

FACTS_SCHEMA = "second_opinion.facts/1"
UNKNOWN = "UNKNOWN"
FACTS, SCORE, OUTCOME = "FACTS", "SCORE", "OUTCOME"
LIVE, BACKFILL = "LIVE", "BACKFILL"
MARKET_SYMBOL = "NIFTY"
FETCH_TIMEOUT_S = 2.0          # technical: one read never waits longer
NEWS_WAIT_SECONDS = 600        # technical: the facts wait this long for the at-send news read, then news is UNKNOWN
RETRY_SECONDS = 300            # technical: an unanswered score is asked again at most this often
MAX_READS_PER_RUN = 12         # technical: one background run's alerts (the rest wait for the next run)
T1_OUTCOMES = ("T1",)          # idea_outcomes.first_outcome: the first target came before the stop
OUTCOME_CALC_VERSION = "outcome/2"   # T-3656: the three definitions apart (rows without it are outcome/1: label only)
# a chain's expiry is a contract term (a later date known in advance), never a fact dated after the alert (workstream C)
CONTRACT_TERMS = ("expiry",)
DEDUP_MINUTES = 30            # technical: alerts of one symbol, side and family this close are one opportunity
EXPLAIN_TIMEOUT_S = 2.0        # technical: the note is written by code in ai (T-3790: no model to wait for); read with the route's answer
RESEARCH_AI, NUMERIC = "research_ai", "numeric"   # T-3656: the two readers' prediction rows (phase SCORE), kept apart

AGREE, DISAGREE, MEASURING = "agree", "disagree", "measuring"
WORDS = {AGREE: "Numbers + market data agree", DISAGREE: "Numbers + market data disagree",
         MEASURING: "Numbers + market data: measuring"}
TONES = {AGREE: "ok", DISAGREE: "warn", MEASURING: "mute"}
TILT = {AGREE: 0, MEASURING: 1, DISAGREE: 2}   # Act now order inside equal rows: agree first, disagree last
NOTE = ("A second opinion from the option chain, news and past alerts, worked out after the alert went out. It never "
        "blocks, delays or silences an alert.")

_tried: dict[str, float] = {}
_run_lock = threading.Lock()


def has_table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_fact_log'").fetchone() is not None


def settings() -> dict:
    """{enabled, agree_margin} from alerts.yaml second_opinion (ideas.alert_budget). An unreadable file: on, 5 points."""
    try:
        from ideas.alerts import service
        cfg = (service.inbox_tiers() or {}).get("second_opinion")
    except Exception:  # noqa: BLE001 - the badge is a label: an unreadable config keeps the documented default
        cfg = None
    return cfg if isinstance(cfg, dict) else {"enabled": True, "agree_margin": 0.05}


def unknown(reason: str, **extra: Any) -> dict:
    return {"status": UNKNOWN, "reason": reason, **extra}


# ── the facts of one sent alert, known before T ──

def subject(msg: dict) -> dict:
    """symbol, side (CE / PE / UNKNOWN), direction (+1 / -1 / UNKNOWN), family, is_index of a sent alert, from what was
    stored when it was sent."""
    from ideas.alerts import news_context
    from shared.contracts.kite_names import index_root
    evidence = msg.get("evidence") or {}
    symbol, _side = news_context.subject(msg.get("message") or {}, evidence)
    contract = evidence.get("contract") or {}
    side = str(contract.get("option_type") or str(contract.get("tradingsymbol") or "")[-2:]).upper()
    family = (evidence.get("strategy") or {}).get("family")
    direction = evidence.get("direction")
    return {"symbol": symbol or UNKNOWN, "side": side if side in ("CE", "PE") else UNKNOWN,
            "direction": direction if direction in (1, -1) else UNKNOWN, "family": family or UNKNOWN,
            "is_index": bool(symbol) and index_root(symbol) is not None}


def news_fact(rows: list[dict] | None, sent_at: str) -> dict:
    """The at-send news labels (read for T = sent_at by the news context). Not read yet, not available or not fresh:
    UNKNOWN (nothing known is not "no news")."""
    head = next((r for r in reversed(rows or []) if r.get("phase") == "AT_SEND" and r.get("read_for") == sent_at), None)
    if head is None:
        return unknown("news check not done")
    if head["label"] in ("NEWS_UNAVAILABLE", "NEWS_STALE", "PROCESSING_PENDING"):
        return unknown(f"news {head['label'].lower().replace('_', ' ')}")
    return {"status": "OK", "label": head["label"], "labels": list(head.get("labels") or []),
            "store_status": head.get("store_status")}


def similar_fact(table: dict | None, family: str, is_index: bool, side: str) -> dict:
    """The record of alerts like it (alert_confidence buckets, every ladder tier); too few: UNKNOWN."""
    from ideas.alerts import alert_confidence as ac
    if side not in ("CE", "PE") or not table:
        return unknown("no record of alerts like it" if table else "the similar-alert record is not readable")
    found = ac.find(table, ac.family_group(None if family == UNKNOWN else family), ac.ALL_TIERS, is_index, side)
    if found is None:
        return unknown("too few alerts like this")
    return {"status": "OK", "win_pct": found.get("win_pct"), "alerts": found.get("alerts"),
            "sessions": found.get("sessions"), "bucket": found.get("bucket"), "as_of": table.get("last")}


def assemble(base: dict, at: str, session: str, market: dict, own: dict, news: dict, similar: dict) -> dict:
    """The one facts body (``FACTS_SCHEMA``), live and backfill alike."""
    return {"schema": FACTS_SCHEMA, "at": at, "session": session, **base, "market_chain": market, "own_chain": own,
            "news": news, "similar": similar}


def _unknown_chain(reason: str, symbol: str) -> dict:
    return unknown(reason, symbol=symbol)


def chains(base: dict, at: str, chain: Callable[[str, str], dict | None]) -> tuple[dict, dict]:
    market = chain(MARKET_SYMBOL, at) or _unknown_chain("market-data did not answer", MARKET_SYMBOL)
    if base.get("is_index") and base["symbol"] != UNKNOWN:
        own = market if base["symbol"] == MARKET_SYMBOL else (
            chain(base["symbol"], at) or _unknown_chain("market-data did not answer", base["symbol"]))
    else:
        own = _unknown_chain("no option chain recorded for stocks", base.get("symbol"))
    return market, own


# ── the reads (the only network calls; fakes are passed in tests) ──

async def _chain_get(symbol: str, at: str) -> dict:
    from ideas.loopback_url import service_client
    from shared.contracts import market_data_client
    async with service_client(FETCH_TIMEOUT_S) as client:
        return await market_data_client.chain_facts(client, symbol, at)


def fetch_chain(symbol: str, at: str) -> dict | None:
    try:
        return asyncio.run(asyncio.wait_for(_chain_get(symbol, at), FETCH_TIMEOUT_S + 0.5))
    except Exception as exc:  # noqa: BLE001 - information only: the fact is UNKNOWN
        log.warning("second_opinion_chain_failed symbol=%s error=%s", symbol, type(exc).__name__)
        return None


async def _ai_post(path: str, body: dict, timeout: float) -> dict | None:
    from ideas.loopback_url import service_client
    from shared.contracts.ai_client import client_token
    token = client_token()
    if not token:
        return None
    base = os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/")
    async with service_client(timeout) as client:
        r = await client.post(f"{base}{path}", json=body, headers={"Authorization": f"Bearer {token}"})
    return r.json() if r.status_code == 200 else None


def fetch_score(facts: dict) -> dict | None:
    """ai's score of one alert's facts; None when ai is not set up, down, slow or not 200."""
    try:
        body = asyncio.run(asyncio.wait_for(_ai_post("/v1/second_opinion/score", {"facts": facts}, FETCH_TIMEOUT_S),
                                            FETCH_TIMEOUT_S + 0.5))
    except Exception as exc:  # noqa: BLE001 - information only: the badge says measuring
        log.warning("second_opinion_score_failed error=%s", type(exc).__name__)
        return None
    return body if isinstance(body, dict) and "probability" in body else None


# ── the store (append-only) ──

def _write(conn: sqlite3.Connection, alert_id: str, session: str, idea_id: str, phase: str, source: str, fired_at: str,
           now: datetime, body: dict) -> None:
    conn.execute("INSERT INTO alert_fact_log (alert_id, session, idea_id, phase, source, fired_at, written_at, body_json)"
                 " VALUES (?,?,?,?,?,?,?,?)", (alert_id, session, idea_id, phase, source, fired_at, now.isoformat(),
                                                json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)))


def rows_of(conn: sqlite3.Connection, alert_ids: Iterable[str]) -> dict[str, list[dict]]:
    ids, out = sorted({str(a) for a in alert_ids if a}), {}
    if not ids or not has_table(conn):
        return {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        for r in conn.execute(f"SELECT alert_id, phase, source, fired_at, written_at, body_json, idea_id, session FROM"
                              f" alert_fact_log WHERE alert_id IN ({','.join('?' * len(chunk))}) ORDER BY id", chunk):
            out.setdefault(r[0], []).append({"phase": r[1], "source": r[2], "fired_at": r[3], "written_at": r[4],
                                             "body": json.loads(r[5] or "{}"), "idea_id": r[6], "session": r[7]})
    return out


def _outcome(conn: sqlite3.Connection, idea_id: str) -> dict | None:
    """The closed outcome of an idea (idea_outcomes, this store); None while it is open."""
    row = conn.execute("SELECT first_outcome, exit_type, realised_r, exit_at, closed FROM idea_outcomes WHERE idea_id=? AND"
                       " mode='LIVE'", (idea_id,)).fetchone()
    if not row or not row[4] or row[0] in (None, ""):
        return None
    return {"label": int(row[0] in T1_OUTCOMES), "first_outcome": row[0], "exit_type": row[1], "realised_r": row[2],
            "closed_at": row[3], "calc_version": OUTCOME_CALC_VERSION, "definitions": outcome_definitions(row[0], row[2])}


def outcome_definitions(first_outcome: str | None, realised_r: float | None) -> dict:
    """T-3656: the three outcome definitions of one closed idea, each its own label, never mixed. ``label`` above stays the
    first target before the stop (the second opinion's own). Net after costs is PROVISIONAL: the realised R is before
    charges until the cost path is verified. The line holding the day is a 20 EMA touch's, not an alert's."""
    net = (unknown("no realised result") if realised_r is None else
           {"label": int(float(realised_r) > 0), "provisional": True,
            "why": "realised R before charges: provisional until the cost path is verified"})
    return {"first_target_before_stop": {"label": int(first_outcome in T1_OUTCOMES), "provisional": False},
            "net_after_costs": net,
            "line_held_day": unknown("a 20 EMA touch's outcome, not measured for an alert")}


def attach_in(conn: sqlite3.Connection, session: str, now: datetime, *, chain: Callable = fetch_chain,
              score: Callable = fetch_score, table: dict | None = None, mono: float | None = None,
              budget: int = MAX_READS_PER_RUN) -> dict:
    """One background run over ``session``'s sent alerts: the FACTS row of each alert without one (once its at-send news
    read is in, or after NEWS_WAIT_SECONDS with news UNKNOWN), a SCORE row for a fact row ai had not scored, and the
    OUTCOME row of every fact row (live or backfill) whose idea has closed. Returns counts."""
    from ideas import clock
    from ideas.alerts import news_context, service
    counts = {"facts": 0, "scores": 0, "outcomes": 0, "waiting": 0}
    if not has_table(conn):
        return counts
    mono = clock.monotonic() if mono is None else mono
    sent = service.sent_messages(conn, session=session) if service.has_sent_messages(conn) else []
    have = rows_of(conn, [m["alert_id"] for m in sent])
    news = news_context.rows_of(conn, [m["alert_id"] for m in sent]) if news_context.has_table(conn) else {}
    reads = 0
    for msg in sent:
        aid, rows = msg["alert_id"], have.get(msg["alert_id"], [])
        if reads >= budget:
            break
        facts_row = next((r for r in rows if r["phase"] == FACTS), None)
        if facts_row is None:
            got_news = news_fact(news.get(aid), msg["sent_at"])
            age = (now - datetime.fromisoformat(msg["sent_at"])).total_seconds()
            if got_news["status"] == UNKNOWN and got_news["reason"] == "news check not done" and age < NEWS_WAIT_SECONDS \
                    and news_context.configured():
                counts["waiting"] += 1
                continue
            reads += 1
            base = subject(msg)
            market, own = chains(base, msg["sent_at"], chain)
            facts = assemble(base, msg["sent_at"], msg["session"], market, own, got_news,
                             similar_fact(table, base["family"], base["is_index"], base["side"]))
            got = score(facts)
            _tried[aid] = mono
            _write(conn, aid, msg["session"], str(msg["idea_id"]), FACTS, LIVE, msg["sent_at"], now,
                   {"facts": facts, "score": got})
            counts["facts"] += 1
            continue
        scored = any((r["body"].get("score") or {}).get("probability") is not None for r in rows if r["phase"] in (FACTS, SCORE))
        if not scored and not (aid in _tried and mono - _tried[aid] < RETRY_SECONDS):
            reads += 1
            _tried[aid] = mono
            got = score(facts_row["body"].get("facts") or {})
            if got and got.get("probability") is not None:
                _write(conn, aid, msg["session"], str(msg["idea_id"]), SCORE, LIVE, msg["sent_at"], now, {"score": got})
                counts["scores"] += 1
    counts["outcomes"] = join_outcomes(conn, now)
    return counts


def join_outcomes(conn: sqlite3.Connection, now: datetime, limit: int = 500) -> int:
    """Append the OUTCOME row of each fact row whose idea has closed since. Returns the rows written."""
    if not has_table(conn):
        return 0
    todo = conn.execute("SELECT f.alert_id, f.session, f.idea_id, f.source, f.fired_at FROM alert_fact_log f WHERE"
                        " f.phase='FACTS' AND NOT EXISTS (SELECT 1 FROM alert_fact_log o WHERE o.alert_id=f.alert_id AND"
                        " o.phase='OUTCOME') ORDER BY f.id LIMIT ?", (limit,)).fetchall()
    n = 0
    for aid, session, idea_id, source, fired_at in todo:
        got = _outcome(conn, idea_id)
        if got is not None:
            _write(conn, aid, session, idea_id, OUTCOME, source, fired_at, now, {"outcome": got})
            n += 1
    return n


def kick(store, now: datetime, *, chain: Callable = fetch_chain, score: Callable = fetch_score) -> bool:
    """Start one background run (never two at once) and return at once: the Desk pass never waits. False when the
    switch is off or a run is already going."""
    if not settings().get("enabled") or not _run_lock.acquire(blocking=False):
        return False
    from ideas.clock import IST
    session = now.astimezone(IST).date().isoformat()

    def run() -> None:
        try:
            table = _similar_table(getattr(store, "database_path", None))
            with store.connect() as conn:
                attach_in(conn, session, now, chain=chain, score=score, table=table)
        except Exception:  # noqa: BLE001 - information only: retried on the next pass
            log.warning("second_opinion_run_failed", exc_info=True)
        finally:
            _run_lock.release()
    threading.Thread(target=run, name="alert-second-opinion", daemon=True).start()
    return True


def _similar_table(db_path: Any) -> dict | None:
    from ideas.alerts import alert_confidence as ac
    try:
        from ideas.paper_ledger import ledger_path
        return ac.read_table(ledger_path(db_path) if db_path else None)
    except Exception:  # noqa: BLE001 - the similar record is then UNKNOWN
        return ac.read_table(None)


# ── the readers: the badge of a sent alert (precomputed; a missing score is "measuring") ──

def latest_score(rows: list[dict] | None) -> dict | None:
    for r in reversed(rows or []):
        got = r["body"].get("score") if r["phase"] in (FACTS, SCORE) else None
        if isinstance(got, dict) and got.get("probability") is not None:
            return got
    return None


MEASURED_SKILL = "BEATS_BASE_RATE"   # ai second_opinion.BEATS: the score's skill_state when its model has measured skill


def measured(got: dict | None) -> bool:
    """Review C F-4 / F-6 (17 Nov 2026): the one 'this score's model has measured skill' reading: ``beats_base`` AND the
    walk-forward skill state ai now sends. A score logged before that rule (no ``skill_state``) never counts."""
    return bool(got) and bool(got.get("beats_base")) and got.get("skill_state") == MEASURED_SKILL


def state_of(got: dict | None, margin: float) -> str:
    """agree / disagree / measuring: the model's chance against its base rate. No score, a model not ready or one whose
    measured record does not beat the base rate: measuring."""
    if not got or got.get("probability") is None or got.get("base_rate") is None or not measured(got):
        return MEASURING
    gap = float(got["probability"]) - float(got["base_rate"])
    return AGREE if gap >= margin else DISAGREE if gap <= -margin else MEASURING


def _basis(got: dict | None) -> str:
    if not got:
        return "Small data, measuring: no score for this alert yet."
    span = got.get("span") or {}
    dates = f", {span.get('first')} to {span.get('last')}" if span.get("first") else ""
    p, base = got.get("probability"), got.get("base_rate")
    chance = (f" Chance of the first target before the stop {float(p) * 100:.0f} % against {float(base) * 100:.0f} % for "
              "all alerts." if p is not None and base is not None else "")
    record = "" if measured(got) else " Its measured record does not beat the base rate yet, so it says measuring."
    return f"Small data, measuring: {got.get('n') or 0} past alerts{dates}.{chance}{record}"


def view(rows: list[dict] | None, margin: float) -> dict:
    got = latest_score(rows)
    state = state_of(got, margin)
    return {"kind": "second_opinion", "state": state, "text": WORDS[state], "tone": TONES[state],
            "basis": _basis(got), "note": NOTE, "rank": TILT[state]}


def views(conn: sqlite3.Connection, alert_ids: Iterable[str], cfg: dict | None = None) -> dict[str, dict]:
    """{alert_id: badge} of the given sent alerts (``measuring`` when no score is stored); {} while the switch is off.
    One indexed read; never waits for a score."""
    cfg = cfg if cfg is not None else settings()
    ids = [str(a) for a in alert_ids if a]
    if not cfg.get("enabled") or not ids:
        return {}
    rows = rows_of(conn, ids)
    return {aid: view(rows.get(aid), float(cfg.get("agree_margin", 0.05))) for aid in ids}


# ── the training set (the weekly retrain sends it to ai/) ──

def training_rows(conn: sqlite3.Connection) -> list[dict]:
    """[{alert_id, session, at, source, facts, label}] of every fact row whose outcome has joined."""
    if not has_table(conn):
        return []
    facts, labels = {}, {}
    for aid, phase, session, fired_at, source, body in conn.execute(
            "SELECT alert_id, phase, session, fired_at, source, body_json FROM alert_fact_log WHERE phase IN"
            " ('FACTS','OUTCOME') ORDER BY id"):
        b = json.loads(body or "{}")
        if phase == FACTS and aid not in facts:
            facts[aid] = {"alert_id": aid, "session": session, "at": fired_at, "source": source, "facts": b.get("facts")}
        elif phase == OUTCOME:
            labels[aid] = (b.get("outcome") or {}).get("label")
    return [{**f, "label": labels[a]} for a, f in facts.items() if labels.get(a) in (0, 1)]


# ── T-3656: unique opportunities, the research predictor's snapshots and its predictions (logged apart) ──

def snapshot_sha(facts: dict) -> str:
    """The id of an immutable entry-time snapshot (the FACTS body as written: canonical JSON, sorted keys); ai's
    alert_research.snapshot_sha is the same formula and refuses a snapshot whose sha no longer matches."""
    import hashlib
    return hashlib.sha256(json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def opportunity_ids(rows: list[dict]) -> dict[str, tuple[str, bool]]:
    """{alert_id: (opportunity_id, duplicate)}. Raw alerts are not opportunities: every alert of one idea in a session, and
    any alert of the same symbol, side and family within DEDUP_MINUTES of an opportunity's first alert, is that
    opportunity; only its first alert is not a duplicate. ``rows``: {alert_id, idea_id, session, fired_at, facts}."""
    import hashlib
    out: dict[str, tuple[str, bool]] = {}
    by_idea: dict[tuple, str] = {}
    open_by_key: dict[tuple, tuple[str, datetime]] = {}
    for r in sorted(rows, key=lambda r: (r["fired_at"], r["alert_id"])):
        f = r.get("facts") or {}
        at = datetime.fromisoformat(str(r["fired_at"]))
        key = (r["session"], f.get("symbol"), f.get("side"), f.get("family"))
        opp = by_idea.get((r["session"], r["idea_id"]))
        if opp is None:
            held = open_by_key.get(key)
            if held and (at - held[1]).total_seconds() <= DEDUP_MINUTES * 60:
                opp = held[0]
        if opp is None:
            opp = "opp:" + hashlib.sha1("|".join(map(str, (*key, r["fired_at"]))).encode()).hexdigest()[:12]
            open_by_key[key] = (opp, at)
            out[r["alert_id"]] = (opp, False)
        else:
            out[r["alert_id"]] = (opp, True)
        by_idea[(r["session"], r["idea_id"])] = opp
    return out


def research_export(conn: sqlite3.Connection) -> list[dict]:
    """One line per LIVE alert snapshot for the after-close research scorer (ai alert_research): the FACTS body as
    logged, its sha, the numeric score stored with it, the opportunity id and duplicate flag, and the newest outcome
    (separate rows; None while open). Nothing written after the alert enters the snapshot itself."""
    if not has_table(conn):
        return []
    facts, outcomes, scores = {}, {}, {}
    for aid, phase, session, idea_id, fired_at, body in conn.execute(
            "SELECT alert_id, phase, session, idea_id, fired_at, body_json FROM alert_fact_log WHERE source='LIVE' ORDER BY id"):
        b = json.loads(body or "{}")
        if phase == FACTS and aid not in facts:
            facts[aid] = {"alert_id": aid, "session": session, "idea_id": idea_id, "fired_at": fired_at,
                          "facts": b.get("facts") or {}}
            if (b.get("score") or {}).get("probability") is not None:
                scores[aid] = b["score"]
        elif phase == SCORE and (b.get("score") or {}).get("probability") is not None:
            scores.setdefault(aid, b["score"])
        elif phase == OUTCOME:
            outcomes[aid] = b.get("outcome")
    opps = opportunity_ids(list(facts.values()))
    return [{**f, "snapshot_sha": snapshot_sha(f["facts"]), "numeric": scores.get(a), "opportunity_id": opps[a][0],
             "duplicate": opps[a][1], "outcomes": outcomes.get(a)} for a, f in facts.items()]


def research_import(conn: sqlite3.Connection, preds: list[dict], now: datetime) -> int:
    """Append, per scored snapshot, the AI research prediction and the numeric one as two separate SCORE rows (kind
    research_ai / numeric), once each; a prediction whose snapshot sha is not the logged snapshot's is refused."""
    held = {(r[0], r[1]) for r in conn.execute(
        "SELECT alert_id, json_extract(body_json, '$.kind') FROM alert_fact_log WHERE phase='SCORE' AND"
        " json_extract(body_json, '$.kind') IN (?, ?)", (RESEARCH_AI, NUMERIC))}
    snaps = {s["alert_id"]: s for s in research_export(conn)}
    n = 0
    for p in preds:
        s = snaps.get(p.get("alert_id"))
        if s is None or p.get("p_hold") is None or p.get("snapshot_sha") != s["snapshot_sha"]:
            continue
        rows = [(RESEARCH_AI, {k: p.get(k) for k in ("model", "p_raw", "p_hold", "call", "definition", "scored_at", "label")})]
        if s.get("numeric"):
            rows.append((NUMERIC, {"probability": s["numeric"]["probability"], "version": s["numeric"].get("version"),
                                   "base_rate": s["numeric"].get("base_rate"), "definition": "first_target_before_stop"}))
        for kind, pred in rows:
            if (s["alert_id"], kind) in held:
                continue
            _write(conn, s["alert_id"], s["session"], s["idea_id"], SCORE, LIVE, s["fired_at"], now,
                   {"kind": kind, "snapshot_sha": s["snapshot_sha"], "opportunity_id": s["opportunity_id"], "prediction": pred})
            held.add((s["alert_id"], kind))
            n += 1
    return n


# ── T-3656 card 1: the Round 3 explainer's words on the numeric verdict (Ideas AI note; AI, EXPERIMENTAL) ──

def idea_snapshot(conn: sqlite3.Connection, idea_id: str) -> dict | None:
    """{alert_id, facts, score} of the idea's newest LIVE alert snapshot; None when it has none."""
    if not has_table(conn):
        return None
    row = conn.execute("SELECT alert_id FROM alert_fact_log WHERE idea_id=? AND phase='FACTS' AND source='LIVE' ORDER BY id"
                       " DESC LIMIT 1", (str(idea_id),)).fetchone()
    if row is None:
        return None
    rows = rows_of(conn, [row[0]])[row[0]]
    facts = next(r for r in rows if r["phase"] == FACTS)["body"].get("facts") or {}
    return {"alert_id": row[0], "facts": facts, "score": latest_score(rows)}


def explainer_shown(cfg: dict, owner: bool) -> bool:
    """The owner-only flag: shown to the owner while ``explainer`` is owner (default), to all when all, never when off."""
    who = cfg.get("explainer", "owner") if cfg.get("enabled") else "off"
    return who == "all" or (who == "owner" and owner)


def fetch_explanation(facts: dict, score: dict | None) -> dict | None:
    """ai's code-template card for one snapshot (T-3790: written by code, no language model); None when ai is not set
    up, down, slow or not 200 (the note then says explanation unavailable and the verdict stays the numeric one)."""
    try:
        body = asyncio.run(asyncio.wait_for(_ai_post("/v1/second_opinion/explain", {"facts": facts, "score": score},
                                                     EXPLAIN_TIMEOUT_S), EXPLAIN_TIMEOUT_S + 0.5))
    except Exception as exc:  # noqa: BLE001 - information only: the note says explanation unavailable
        log.warning("second_opinion_explain_failed error=%s", type(exc).__name__)
        return None
    return body if isinstance(body, dict) and "status" in body else None


def numeric_verdict(score: dict | None) -> dict | None:
    """The verdict the note shows: from the numeric score alone (WORKS at a chance of at least one half, else FAILS), the
    same rule as ai alert_explainer.verdict_of. Never read from an AI answer. Review C F-6 (17 Nov 2026): None while the
    model has no measured skill (``beats_base`` False: the badge says measuring), so no WORKS / FAILS word is shown."""
    if not score or score.get("probability") is None or not measured(score):
        return None
    p = float(score["probability"])
    return {"read": "WORKS" if p >= 0.5 else "FAILS", "probability": round(p, 4), "base_rate": score.get("base_rate"),
            "version": score.get("version"), "label": "numbers (second-opinion model)"}


def explainer_block(snapshot: dict | None, card: dict | None) -> dict:
    """The note's explainer block: ``verdict`` from the numeric score only (any ``verdict`` in the AI card is dropped),
    the AI card's words, model, prompt version, time, latency and validation status, or explanation unavailable."""
    verdict = numeric_verdict((snapshot or {}).get("score"))
    keep = ("status", "why", "unknown", "model", "prompt_version", "at", "latency_ms", "words", "experimental")
    ai = {k: card.get(k) for k in keep} if isinstance(card, dict) else {"status": "unavailable"}
    v = (card or {}).get("validation") if isinstance(card, dict) else None
    ai["validation"] = ("passed" if v and v.get("passed") else "failed" if v else "not checked")
    if ai.get("status") != "ok":
        ai.update(why=None, unknown=None,
                  words=str(ai.get("words") or "explanation unavailable") if str(ai.get("words") or "").startswith(
                      "explanation unavailable") else "explanation unavailable")
    score = (snapshot or {}).get("score") or {}
    if verdict is None and score.get("probability") is not None:   # review C F-6: a score without measured skill
        base = score.get("base_rate")
        ai.update(status="unavailable", why=None, unknown=None,
                  words=f"Not measured yet: {score.get('n') or 0} past alerts"
                  + (f", base rate {float(base) * 100:.0f} %" if base is not None else ""))
    elif verdict is None and ai.get("status") == "ok":
        ai.update(status="unavailable", why=None, unknown=None, words="explanation unavailable: no numeric verdict")
    return {"kind": "explainer", "label": "AI", "verdict": verdict, "ai": ai, "alert_id": (snapshot or {}).get("alert_id")}


# ── the backfill: alerts already held, facts stored before each alert's time (a read-only copy of the store) ──

def backfill_alerts(conn: sqlite3.Connection) -> list[dict]:
    """The held LIVE idea alerts with a closed outcome: {key, idea_id, session, at, symbol, is_index, side, direction,
    family, outcome}. T = the idea alert's first firing (alerts.first_fired_at), else the engine's entry detection."""
    from shared.contracts.kite_names import index_root
    fired = {r[0]: r[1] for r in conn.execute(
        "SELECT idea_id, MIN(first_fired_at) FROM alerts WHERE idea_id IS NOT NULL AND kind IN ('NEW_IDEA','IDEA',"
        "'READY_TO_TAKE') AND (test IS NULL OR test=0) GROUP BY idea_id")}
    kinds = {r[0]: (str(r[1] or "").upper(), str(r[2] or "").upper()) for r in conn.execute(
        "SELECT idea_id, kind, side FROM ideas")}
    out = []
    for idea_id, session, family, symbol, tsym, detected, first, exit_type, r_r, exit_at, closed in conn.execute(
            "SELECT idea_id, session, family, symbol, tradingsymbol, entry_detected_at, first_outcome, exit_type, realised_r,"
            " exit_at, closed FROM idea_outcomes WHERE mode='LIVE' ORDER BY session, entry_detected_at"):
        if not closed or not first:
            continue
        at = fired.get(idea_id) or detected
        if not at:
            continue
        side = str(tsym or "")[-2:].upper()
        side = side if side in ("CE", "PE") else UNKNOWN
        kind, action = kinds.get(idea_id, ("", ""))
        # the direction as the live path stores it (desk_action._direction_of): a bought CE / an equity BUY is +1
        direction = ({"CE": 1, "PE": -1}.get(side, UNKNOWN) if kind == "OPTION" and action == "BUY"
                     else {"BUY": 1, "SELL": -1}.get(action, UNKNOWN) if kind == "EQUITY" else UNKNOWN)
        out.append({"key": f"backfill:{idea_id}", "idea_id": idea_id, "session": session, "at": _ist_iso(at),
                    "symbol": str(symbol or "").upper(), "is_index": index_root(symbol) is not None, "side": side,
                    "direction": direction, "family": family or UNKNOWN,
                    "outcome": {"label": int(first in T1_OUTCOMES), "first_outcome": first, "exit_type": exit_type,
                                "realised_r": r_r, "closed_at": exit_at, "calc_version": OUTCOME_CALC_VERSION,
                                "definitions": outcome_definitions(first, r_r)}})
    return out


def _ist_iso(value: str) -> str:
    from ideas.clock import IST
    at = datetime.fromisoformat(str(value))
    return (at if at.tzinfo else at.replace(tzinfo=IST)).astimezone(IST).isoformat()


def similar_before(seed: dict, session: str) -> dict | None:
    """The similar-alert table as it stood before ``session``: the seed's cells of earlier sessions only."""
    from ideas.alerts import alert_confidence as ac
    cells = {k: {s: v for s, v in days.items() if s < session} for k, days in (seed.get("cells") or {}).items()}
    cells = {k: v for k, v in cells.items() if v}
    return ac.build(cells, session, bool(seed.get("modelled")), float(seed.get("widen") or 1.0)) if cells else None


def known(block: dict | None, at: datetime) -> dict | None:
    """Workstream A7 (17 Nov 2026): a backfilled fact block dated after its alert (an owner's backfill read a later
    chain or news row) is not a feature: UNKNOWN with the reason, never the later value."""
    from shared.contracts.known_before import leaks
    if not isinstance(block, dict):
        return block
    late = leaks(block, at, skip=CONTRACT_TERMS)
    return unknown(f"dated after the alert ({late[0]})"[:200], **({"symbol": block["symbol"]} if block.get("symbol") else {})) \
        if late else block


def backfill_join(alerts: list[dict], chain_rows: list[dict], news_rows: list[dict], seed: dict) -> list[dict]:
    """Examples {key, idea_id, session, at, facts, label, outcome} from the three owners' backfill outputs."""
    chains_by = {r["key"]: r for r in chain_rows}
    news_by = {r["key"]: r.get("news") for r in news_rows}
    tables: dict[str, dict | None] = {}
    out = []
    for a in alerts:
        c = chains_by.get(a["key"]) or {}
        if a["session"] not in tables:
            tables[a["session"]] = similar_before(seed, a["session"])
        base = {k: a[k] for k in ("symbol", "side", "direction", "family", "is_index")}
        at = datetime.fromisoformat(_ist_iso(a["at"]))   # aware, for the look-ahead check
        facts = assemble(base, a["at"], a["session"],
                         known(c.get("market_chain"), at) or _unknown_chain("no chain facts", MARKET_SYMBOL),
                         known(c.get("own_chain"), at) or _unknown_chain("no chain facts", a["symbol"]),
                         known(news_by.get(a["key"]), at) or unknown("news not read"),
                         similar_fact(tables[a["session"]], a["family"], a["is_index"], a["side"]))
        out.append({"key": a["key"], "idea_id": a["idea_id"], "session": a["session"], "at": a["at"], "facts": facts,
                    "label": a["outcome"]["label"], "outcome": a["outcome"]})
    return out


def import_backfill(conn: sqlite3.Connection, examples: list[dict], now: datetime) -> int:
    """Append each example's FACTS and OUTCOME rows (source BACKFILL) once; a key already held is skipped."""
    held = {r[0] for r in conn.execute("SELECT DISTINCT alert_id FROM alert_fact_log WHERE source='BACKFILL'")}
    n = 0
    for e in examples:
        if e["key"] in held:
            continue
        _write(conn, e["key"], e["session"], e["idea_id"], FACTS, BACKFILL, e["at"], now, {"facts": e["facts"], "score": None})
        _write(conn, e["key"], e["session"], e["idea_id"], OUTCOME, BACKFILL, e["at"], now, {"outcome": e["outcome"]})
        n += 1
    return n


def _jsonl(path: str) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def _write_jsonl(path: str, rows: list[dict]) -> None:
    Path(path).write_text("".join(json.dumps(r, sort_keys=True, default=str) + "\n" for r in rows), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="T-3651 second-opinion fact log backfill")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("alerts", help="the held alerts with outcomes, from a COPY of the ideas store (read-only)")
    a.add_argument("--db", required=True)
    a.add_argument("--out", required=True)
    j = sub.add_parser("join", help="facts + labels from the alerts, chain (market_data.chain_facts) and news (ai) files")
    j.add_argument("--alerts", required=True)
    j.add_argument("--chain", required=True)
    j.add_argument("--news", required=True)
    j.add_argument("--out", required=True)
    i = sub.add_parser("import", help="append the joined examples to the fact log (source BACKFILL), once")
    i.add_argument("--rows", required=True)
    i.add_argument("--db", default=None)
    e = sub.add_parser("research-export", help="T-3656: the live snapshots for the after-close research scorer (a COPY)")
    e.add_argument("--db", required=True)
    e.add_argument("--out", required=True)
    r = sub.add_parser("research-import", help="T-3656: append the research and numeric predictions (SCORE rows), once")
    r.add_argument("--preds", required=True)
    r.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    if args.cmd == "research-export":
        from shared.observability.sqlite_pool import pooled_connection
        with pooled_connection(args.db) as conn:   # a COPY of the store (never the live file): read only here
            rows = research_export(conn)
        _write_jsonl(args.out, rows)
        print(f"snapshots: {len(rows)}", flush=True)
        return 0
    if args.cmd == "alerts":
        from shared.observability.sqlite_pool import pooled_connection
        with pooled_connection(args.db) as conn:   # a COPY of the store (never the live file): read only here
            rows = backfill_alerts(conn)
        _write_jsonl(args.out, rows)
        print(f"alerts with an outcome: {len(rows)}", flush=True)
        return 0
    if args.cmd == "join":
        from ideas.alerts import alert_confidence as ac
        seed = json.loads(ac.SEED.read_text(encoding="utf-8")) if ac.SEED.exists() else {}
        rows = backfill_join(_jsonl(args.alerts), _jsonl(args.chain), _jsonl(args.news), seed)
        _write_jsonl(args.out, rows)
        print(f"examples: {len(rows)}", flush=True)
        return 0
    from ideas import clock
    from ideas.config import trading_db_path
    from ideas.ideas.store import IdeaStore
    db = Path(args.db) if args.db else trading_db_path()
    if not db.is_file():
        print(f"CONFIG: database not found: {db}", file=sys.stderr)
        return 2
    store = IdeaStore(db, "LIVE")
    with store.connect() as conn:
        if args.cmd == "research-import":
            n = research_import(conn, _jsonl(args.preds), clock.now())
            print(f"prediction rows imported: {n}", flush=True)
            return 0
        n = import_backfill(conn, _jsonl(args.rows), clock.now())
    print(f"backfill rows imported: {n}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
