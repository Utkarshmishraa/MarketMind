"""Owner decision 7 Nov 2026 ("have some mechanism in place to control the flow but dont block them all"; quant review finding 6): one alert
per stock and side for the owner's named setups. A flood is several rows saying the same thing about one stock: signals of several rows on the
same stock and side within alerts.yaml signal_groups.window_seconds are one alert that lists the setups. A further row joining updates that
alert in place, with no new sound. Loudness goes by what is new, never by how many rows agree.

Nothing is blocked. Every signal keeps its own idea (its own family, so its own forward record), its own Desk card, its own alert row and its
own record here; a joined alert row is folded under the first one on screen (alerts-fx.js applyFlow), and nothing here reads or changes a rank,
a level or a verification. A bad signal_groups block costs the grouping only: every signal is then its own alert, as before.

Stored in each alert's detail, so a restart or a later tab agrees: {id, lead, side, opened_at, setups} on the first signal, {id, lead False, into,
side, setup} on a joining one. Time is the signal's candle close (Fact.at), so one candle's rows arrive together whatever the pass took.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import replace
from typing import Iterable, Iterator

from ideas.alerts.model import OPEN_STATES, Fact, parse_time

KEY = "signal_group"
JOINED = "JOINED"
SIDES = ("CE", "PE")
MY_STRATEGY_KEY = "my_strategy"   # ideas.ideas.my_strategies.DETAIL_KEY (that module loads config and the session owner; this one stays light)


def setup_of(payload: dict | None) -> dict | None:
    """{family, name, weight} of an inbox row's named setup; None for any other idea. T-3233: the weight leads with the row's grade
    word ("Small edge · ..."), so the group's line says it beside each setup."""
    detail = payload.get("detail") if isinstance(payload, dict) and isinstance(payload.get("detail"), dict) else {}
    mine = detail.get(MY_STRATEGY_KEY)
    if not isinstance(mine, dict) or not mine.get("family"):
        return None
    weight = " · ".join(str(w) for w in (mine.get("grade_word"), mine.get("weight")) if w)
    return {"family": mine["family"], "name": mine.get("name") or mine["family"], "weight": weight}


def _side(fact: Fact) -> str | None:
    suffix = str(fact.tradingsymbol or "").upper()[-2:]
    return suffix if suffix in SIDES else None


def _detail(detail_json: str | None) -> dict:
    try:
        value = json.loads(detail_json or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _group_rows(conn: sqlite3.Connection, session: str, symbol: str | None) -> Iterator[tuple[str, str, dict]]:
    """(alert id, state, detail) of the session's entry alerts on this symbol that belong to a group."""
    rows = conn.execute("SELECT alert_id, state, detail_json FROM alerts WHERE session=? AND symbol=? AND entry=1 AND detail_json LIKE ?",
                        (session, symbol, f'%"{KEY}"%')).fetchall()
    for alert_id, state, detail_json in rows:
        detail = _detail(detail_json)
        if isinstance(detail.get(KEY), dict):
            yield alert_id, state, detail


def stamp_in(conn: sqlite3.Connection, fact: Fact, cfg: dict | None) -> tuple[Fact, tuple[str, dict, str] | None]:
    """(``fact`` with its group stamped, the update the service makes to the group's first alert or None: (its id, its new detail, the new
    setup's name)). Any other fact, or no valid block, comes back unchanged. A report of an alert already held keeps the group it has (idempotent)."""
    setup = (fact.detail or {}).get("setup")
    side = _side(fact)
    if cfg is None or not fact.entry or not isinstance(setup, dict) or side is None or fact.test:
        return fact, None
    known = conn.execute("SELECT detail_json FROM alerts WHERE alert_id=?", (fact.alert_id,)).fetchone()
    if known is not None:
        stored = _detail(known[0]).get(KEY)
        return (replace(fact, detail={**fact.detail, KEY: stored}) if stored else fact), None
    window = float(cfg["window_seconds"])
    for alert_id, _state, detail in _group_rows(conn, fact.session, fact.symbol):
        group = detail[KEY]
        opened = parse_time(group.get("opened_at"))
        if group.get("lead") and group.get("side") == side and opened is not None and abs((fact.at - opened).total_seconds()) <= window:
            joined = replace(fact, detail={**fact.detail, KEY: {"id": group["id"], "lead": False, "into": alert_id, "side": side, "setup": setup}})
            if any(item.get("family") == setup["family"] for item in group.get("setups") or []):
                return joined, None
            grown = {**group, "setups": [*(group.get("setups") or []), setup]}
            return joined, (alert_id, {**detail, KEY: grown}, str(setup["name"]))
    opened_at = fact.at.isoformat()
    gid = hashlib.sha256(f"{fact.symbol}|{side}|{opened_at}".encode("utf-8")).hexdigest()[:16]
    return replace(fact, detail={**fact.detail, KEY: {"id": gid, "lead": True, "side": side, "opened_at": opened_at, "setups": [setup]}}), None


def members_of(conn: sqlite3.Connection, alert_ids: Iterable[str]) -> list[str]:
    """The other open alerts of the groups these alerts belong to (clearing the one alert clears what is folded under it)."""
    wanted = list(alert_ids)
    if not wanted:
        return []
    marks = ",".join("?" * len(wanted))
    rows = conn.execute(f"SELECT alert_id, session, symbol, detail_json FROM alerts WHERE alert_id IN ({marks}) AND entry=1 AND detail_json LIKE ?",
                        (*wanted, f'%"{KEY}"%')).fetchall()
    out: list[str] = []
    for alert_id, session, symbol, detail_json in rows:
        group = _detail(detail_json).get(KEY)
        if not isinstance(group, dict):
            continue
        for other, state, detail in _group_rows(conn, session, symbol):
            if other != alert_id and other not in wanted and other not in out and state in OPEN_STATES and detail[KEY].get("id") == group.get("id"):
                out.append(other)
    return out


def stamp_feed(alerts: list[dict]) -> None:
    """Every feed row of a group says how it shows: {id, joined} and, on the one row that speaks for the group (its first signal, or the
    earliest still open), {head, setups}. A joined row never rings. Pure, on the rows the monitor just read."""
    groups: dict[str, list[dict]] = {}
    for alert in alerts:
        stored = (alert.get("alert_detail") or {}).get(KEY)
        if isinstance(stored, dict) and stored.get("id"):
            groups.setdefault(str(stored["id"]), []).append(alert)
    for gid, rows in groups.items():
        lead = next((r for r in rows if r["alert_detail"][KEY].get("lead")), None)
        head = lead if lead is not None else min(rows, key=lambda r: (str(r.get("event_at") or ""), str(r.get("alert_key") or "")))
        if lead is not None:
            setups = list(lead["alert_detail"][KEY].get("setups") or [])
        else:
            setups = [r["alert_detail"][KEY]["setup"] for r in rows if isinstance(r["alert_detail"][KEY].get("setup"), dict)]
        for row in rows:
            row[KEY] = {"id": gid, "joined": not row["alert_detail"][KEY].get("lead"),
                        **({"head": True, "setups": [{"name": s.get("name"), "weight": s.get("weight") or ""} for s in setups]} if row is head else {})}
