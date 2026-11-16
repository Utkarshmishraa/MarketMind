"""Stage 3: the one write of a Strategy idea, through the ONE alert service (alerts.service.report_in): no second
alert system, no inbox row, no idea row.

One alert per underlying, template and IST session (subject ``strategy:<underlying>:<template>``, idempotent producer
ref): once posted it is history and is never retracted or rewritten by a later close (T-3549 no-retract); a later close
of the same session reads ``posted`` and skips the setup before any Kite calculation. Severity INFO: no sound, never
Ready; takeable only when its family is certified on its paper record AND the owner approved it (propose.attach, owner
16 Nov 2026). ``open_legs``: the legs of earlier Strategy ideas not yet expired, taped at every close so the paper record
(ideas/paper_multileg.py) can follow them to their exit. Decision support only: never an order.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from ideas.alerts import service
from ideas.alerts.model import Fact, alert_id
from shared.contracts.alert_types import STRATEGY_IDEA, STRATEGY_PRODUCER
from shared.session import IST

CATEGORY = "STRATEGY_IDEA"
SEVERITY = "info"


def subject(underlying: str, template: str) -> str:
    return f"strategy:{underlying}:{template}"


def posted(conn: sqlite3.Connection, underlying: str, template: str, now: datetime) -> bool:
    """True when this session already holds the underlying's Strategy idea of this template (any state)."""
    if not service.has_tables(conn):
        return False
    session = now.astimezone(IST).date().isoformat()
    return service.get(conn, alert_id(STRATEGY_IDEA, subject(underlying, template), session)) is not None


def open_legs(conn: sqlite3.Connection, now: datetime, days: int = 45) -> list[dict]:
    """The legs ({tradingsymbol, exchange, underlying, expiry}) of the Strategy ideas posted in the last ``days`` calendar
    days whose expiry is today or later, de-duplicated. Read only."""
    if not service.has_tables(conn):
        return []
    import json
    from datetime import timedelta
    today = now.astimezone(IST).date()
    seen, out = set(), []
    for (raw,) in conn.execute("SELECT detail_json FROM alerts WHERE kind=? AND session>=?",
                               (STRATEGY_IDEA, (today - timedelta(days=days)).isoformat())):
        try:
            idea = (json.loads(raw or "{}") or {}).get("idea") or {}
        except ValueError:
            continue
        if str(idea.get("expiry") or "") < today.isoformat():
            continue
        for leg in idea.get("legs") or []:
            name = str(leg.get("tradingsymbol") or "").upper()
            if name and name not in seen:
                seen.add(name)
                out.append({"tradingsymbol": name, "exchange": leg.get("exchange"),
                            "underlying": idea.get("underlying"), "expiry": idea.get("expiry")})
    return out


def fact_of(idea: dict, card: dict, now: datetime) -> Fact:
    """The producer fact of one attached Strategy idea (propose.attach) and its card (card.card)."""
    at = datetime.fromisoformat(idea["priced_at"]) if idea.get("priced_at") else None
    subj = subject(idea["underlying"], idea["template"])
    return Fact(kind=STRATEGY_IDEA, subject=subj, severity=SEVERITY, producer=STRATEGY_PRODUCER,
                producer_ref=f"{subj}:{now.astimezone(IST).date().isoformat()}", at=now, data_as_of=at,
                data_source="Kite option quotes (bid / ask)", symbol=idea["underlying"], category=CATEGORY,
                title=f"{card['label']} · {str(card.get('status') or 'not certified').lower()}",
                detail={"card": card, "idea": idea, "takeable": idea.get("takeable") is True})


def report(conn: sqlite3.Connection, idea: dict, card: dict, now: datetime, bus=None) -> dict:
    """Write one Strategy idea inside the caller's transaction; returns the alert service's answer."""
    return service.report_in(conn, fact_of(idea, card, now), now, bus)
