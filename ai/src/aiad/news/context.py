"""T-3611 step 5: the news context of one alert, as the news store knew it at one moment (known before T).

core's alert lifecycle asks for it when an alert is sent (at = the alert's sent time) and later, for material news
after it (GET /v1/news/context). The answer never decides anything: it is a labelled warning beside the alert, never a
gate, a score or an invalidation (core/ideas/alerts/news_context.py words and stores it).

Labels (codes; core puts them in plain words):
  SUPPORTING_CATALYST / CONFLICTING_CATALYST  an event linked to the alert's instrument whose effect on it is known
      (the company's own event with a stated UP / DOWN lean in its articles) against the alert's side. A driver event
      (crude oil, the policy rate) reaches the instrument with its relation's sign for a RISE in the driver, but the
      labels do not yet say which way the driver moved, so it is RELATED_NEWS, never a catalyst on a guess. A
      contradicted event is never a catalyst.
  UNVERIFIED_BREAKING_NEWS  a linked event first seen within BREAKING_HOURS before T, reported but not official
      (no official filing confirms it). It stands beside a catalyst label: a catalyst from a media report says so.
  RELATED_NEWS        linked news whose effect on the instrument is not known.
  NO_RELEVANT_NEWS    the store was fresh (status OK) and nothing was linked to the instrument.
  NEWS_STALE          the store's last good run before T was older than its freshness limit (what it holds is shown,
      but "nothing linked" is never said).
  NEWS_UNAVAILABLE    no news run had succeeded by T: nothing is known, which is not "no news".
HIGH_EVENT_RISK (a scheduled release or company event before the option's expiry / within the hold) is core's own
event window (ideas/ideas/event_check.py) and is added there, not here.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from aiad.news import history

SCHEMA = "aiad.news.context.v1"
LOOKBACK_HOURS = 24
BREAKING_HOURS = 2
MAX_EVENTS = 12
MAX_EVIDENCE = 3
SIDES = ("BULLISH", "BEARISH")
LABELS = ("CONFLICTING_CATALYST", "SUPPORTING_CATALYST", "UNVERIFIED_BREAKING_NEWS", "RELATED_NEWS", "NEWS_STALE",
          "NO_RELEVANT_NEWS", "NEWS_UNAVAILABLE")
# core's underlying names of the indices -> the index keys of the exposure relations (aiad.news.exposure)
INDEX_KEYS = {"NIFTY": "INDEX:NIFTY 50", "NIFTY 50": "INDEX:NIFTY 50", "BANKNIFTY": "INDEX:NIFTY BANK",
              "NIFTY BANK": "INDEX:NIFTY BANK", "FINNIFTY": "INDEX:NIFTY FIN SERVICE",
              "NIFTY FIN SERVICE": "INDEX:NIFTY FIN SERVICE", "MIDCPNIFTY": "INDEX:NIFTY MID SELECT",
              "NIFTY MID SELECT": "INDEX:NIFTY MID SELECT", "SENSEX": "INDEX:SENSEX"}
_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}


def entity_key(symbol: str) -> str:
    sym = str(symbol or "").strip().upper()
    return INDEX_KEYS.get(sym, f"SYM:{sym}")


def _when(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _effect(link: dict, biases: set[str]) -> tuple[str, str]:
    """(UP / DOWN / UNKNOWN, why) of an event on the instrument."""
    if link["hop"] == 0 and link["path"] == "DIRECT":
        lean = biases & {"UP", "DOWN"}
        if len(lean) == 1:
            return next(iter(lean)), "the company's own news, its articles lean " + next(iter(lean)).lower()
        return "UNKNOWN", ("its articles lean both ways" if lean else "its articles state no lean")
    return "UNKNOWN", (f"reaches it {link['path'].lower()} through {link['via']} (sign {link['sign']} for a rise); "
                       "which way the driver moved is not labelled")


def build(known: dict, symbol: str, side: str | None, at: datetime, *, breaking_hours: int = BREAKING_HOURS) -> dict:
    """Pure: the context of one instrument from a known_before answer."""
    key, side = entity_key(symbol), (str(side or "").upper() or None)
    side = side if side in SIDES else None
    status = known.get("status") or "UNAVAILABLE"
    events: dict[str, dict] = {}
    for item in known.get("items") or []:
        exposure = item.get("exposure") or {}
        link = next((x for x in exposure.get("links") or [] if x.get("entity") == key), None)
        event = item.get("event") or {}
        if link is None or not event.get("event_id"):
            continue
        labels = (item.get("classification") or {}).get("labels") or {}
        row = events.setdefault(event["event_id"], {
            "event_id": event["event_id"], "event_type": event.get("event_type"), "status": event.get("status"),
            "confidence": event.get("confidence"), "path": link["path"], "hop": link["hop"], "sign": link["sign"],
            "via": link["via"], "relation_calibration": link.get("calibration"), "_biases": set(), "_sev": set(),
            "_cred": set(), "first_seen_at": item.get("first_seen_at"), "evidence": []})
        row["_biases"].add(labels.get("directional_bias") or "UNKNOWN")
        row["_sev"].add(labels.get("severity") or "UNKNOWN")
        row["_cred"].add("OFFICIAL" if item.get("official") else labels.get("credibility") or "REPORTED")
        row["first_seen_at"] = min(filter(None, (row["first_seen_at"], item.get("first_seen_at"))), default=None)
        if len(row["evidence"]) < MAX_EVIDENCE:
            row["evidence"].append({k: item.get(k) for k in ("title", "url", "source_id", "official", "first_seen_at",
                                                              "published_at", "article_id")})
    out = []
    for row in events.values():
        effect, why = _effect(row, row.pop("_biases"))
        sev, cred = row.pop("_sev"), row.pop("_cred")
        row["severity"] = max((s for s in sev if s in _RANK), key=_RANK.get, default="UNKNOWN")
        row["credibility"] = ("OFFICIAL" if "OFFICIAL" in cred else "REPORTED" if "REPORTED" in cred else "UNVERIFIED")
        seen = _when(row["first_seen_at"])
        row["unverified_breaking"] = (row["credibility"] != "OFFICIAL" and row["status"] == "DEVELOPING"
                                      and seen is not None and at - seen <= timedelta(hours=breaking_hours))
        if row["status"] == "CONTRADICTED":
            effect, why = "UNKNOWN", "contradicted by an official denial"
        row["effect"], row["effect_why"] = effect, why
        if effect == "UNKNOWN" or side is None:
            row["relation"] = "RELATED"
        else:
            row["relation"] = "SUPPORTING" if (effect == "UP") == (side == "BULLISH") else "CONFLICTING"
        row["material"] = row["relation"] != "RELATED" or row["unverified_breaking"] or row["severity"] == "HIGH"
        out.append(row)
    out.sort(key=lambda r: (r["relation"] == "RELATED", -_RANK.get(r["severity"], 0), str(r["first_seen_at"] or "")))
    out = out[:MAX_EVENTS]
    found = []
    if status == "UNAVAILABLE":
        found = ["NEWS_UNAVAILABLE"]
    else:
        relations = {r["relation"] for r in out}
        found += ["CONFLICTING_CATALYST"] if "CONFLICTING" in relations else []
        found += ["SUPPORTING_CATALYST"] if "SUPPORTING" in relations else []
        found += ["UNVERIFIED_BREAKING_NEWS"] if any(r["unverified_breaking"] for r in out) else []
        found += ["RELATED_NEWS"] if out and not found else []
        found += ["NEWS_STALE"] if status == "STALE" else []
        found += ["NO_RELEVANT_NEWS"] if status == "OK" and not out else []
    return {"schema_version": SCHEMA, "at": at.isoformat(), "symbol": str(symbol or "").upper(), "entity": key,
            "side": side, "store_status": status, "store_reason": known.get("reason"),
            "last_ok_run_at": known.get("last_ok_run_at"), "label": found[0], "labels": found, "events": out,
            "classifier_note": "rule-based labels and modelled relations, UNCALIBRATED; information only"}


def drishti_known(conn: sqlite3.Connection, at: datetime, symbol: str) -> dict | None:
    """T-4119: the Drishti sentiment read of a company and its stored company facts as they were known at ``at`` (stories
    first seen and facts stored by then; aiad.news.drishti_reads), with the measured value of the labels. None for an index
    (its members are asked for by the mood, not here) or when nothing can be read: a missing read never changes a label."""
    from aiad.news import drishti_reads

    sym = str(symbol or "").strip().upper()
    if not sym or entity_key(sym).startswith("INDEX:"):
        return None
    when = at if at.tzinfo else at.replace(tzinfo=UTC)
    try:
        body = drishti_reads.reads(conn, when, [sym], days=3, loaded_by=when, refresh=False)
    except Exception:  # noqa: BLE001 - information only: the alert context goes on without it
        return None
    return {"read": body["names"].get(sym), "facts": body.get("facts", {}).get(sym), "record": body["record"],
            "label": body["label"]}


def read(conn: sqlite3.Connection, at: datetime, symbol: str, side: str | None, *,
         lookback_hours: int = LOOKBACK_HOURS) -> dict:
    body = build(history.known_before(conn, at, lookback_hours=lookback_hours), symbol, side, at)
    body["drishti"] = drishti_known(conn, at, symbol)
    return body
