"""T-2509 F4 / F5 (design docs/designs/T-2507-one-job-per-page.md 8.1 "Readiness" and "Data freshness covers prices and
capture in one header chip"): the header's two server-built facts, served on ``GET /api/operations/board`` as
``header.readiness`` and ``header.data``. ONE computation (here, on the server): the header chip and System > Health
read these, never a second copy in the browser.

``readiness(items)`` -> {state READY|FIX, count, worst {id, words, fix_href}, items[]}. Items (the Health ids, the same
order as the Health screen's Trading readiness and Automation areas): Kite with its expiry, the F&O ban list, the
session calendar verified, today's data (prices and capture), services and jobs. Each item is
{id, title, level act|watch|info, words, fix_href}; ``act`` items are "to fix" (state FIX), ``watch`` items do not stop
READY. Nothing here approves, sizes, sends or orders anything.

``data_freshness(...)`` -> {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN, capture_reason, as_of,
market_open}: the prices age is the collector's last tick age (data collection view ``ticks.last_tick_age_s``), judged
against the one quote stale limit (ideas.yaml monitoring.quote_stale_seconds) only while the market trades; capture
from the collector / market-data cards, the rest cycle's state and today's data-collection verdicts. Time only through
shared.session (the one session owner) and the board's own status context; off-market the last good values are served
as they are, labelled by ``market_open``.

Pure: every input is passed in (the board gathers them).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

READY, FIX = "READY", "FIX"
ACT, WATCH, INFO = "act", "watch", "info"
OK, GAP, RESTING, DOWN = "OK", "GAP", "RESTING", "DOWN"
# where each item's fix lives (the System tabs one level down, as System > Health links them)
FIX_HREF = {"kite": "/system?view=kite", "ban": "/system?view=services", "cal": "/system?view=services",
            "data": "/system?view=services", "services": "/system?view=services", "jobs": "/system?view=services"}
TITLES = {"kite": "Kite login", "ban": "F&O ban list", "cal": "Session calendar", "data": "Today's data",
          "services": "Services", "jobs": "Nightly jobs"}
LIVE_DATASETS = ("ticks", "bars_1m")


def _item(item_id: str, level: str, words: str) -> dict[str, Any]:
    return {"id": item_id, "title": TITLES[item_id], "level": level, "words": words, "fix_href": FIX_HREF[item_id]}


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


# ── items ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def kite_item(kite: dict | None, now: datetime) -> dict[str, Any]:
    """The Kite login with its expiry (the next 06:00 IST, shared.contracts.kite_session)."""
    from shared.contracts.kite_session import token_valid_until
    state = (kite or {}).get("state")
    if state == "connected":
        until = token_valid_until(now)
        return {**_item("kite", INFO, f"Kite OK until {until:%H:%M}"), "valid_until": until.isoformat()}
    if state == "expired":
        return _item("kite", ACT, "Kite login needed: the token has expired")
    if state == "unconfigured":
        return _item("kite", ACT, "Kite not set up on this machine")
    if state == "unverified":
        return _item("kite", WATCH, "Kite login not checked yet today")
    return _item("kite", WATCH, f"Kite state not known ({(kite or {}).get('reason') or 'no answer'})")


def ban_item(ban: dict | None, error: str | None = None) -> dict[str, Any]:
    """Today's F&O ban list (ban_list.ban_state: PASS / N/A fine, WARN previous day's list, FAIL none)."""
    check = (ban or {}).get("check")
    if check == "PASS":
        names = ((ban or {}).get("list") or {}).get("count")
        return _item("ban", INFO, "Ban list loaded" + (f" ({names} names)" if isinstance(names, int) else ""))
    if check == "N/A":
        return _item("ban", INFO, "Ban list not needed today")
    if check == "WARN":
        return _item("ban", WATCH, (ban or {}).get("reason") or "Using the previous trading day's ban list")
    if check == "FAIL":
        return _item("ban", ACT, "Ban list missing: stock-option ideas are held")
    return _item("ban", WATCH, f"Ban list not read ({error or 'no answer'})")


def calendar_item(day_state: str | None, coverage: dict | None) -> dict[str, Any]:
    """The session calendar for today (shared.session day_state; coverage = Schedule.coverage, T-766)."""
    if day_state in (None, "UNKNOWN", "SPECIAL_PENDING", "UNVERIFIED"):
        return _item("cal", ACT, "Session calendar not verified for today: no new alerts")
    cov = coverage or {}
    if cov.get("state") == "BLOCK":
        return _item("cal", ACT, cov.get("detail") or "Holiday calendar not verified")
    if cov.get("state") == "WARN":
        return _item("cal", WATCH, cov.get("detail") or "Holiday calendar ends soon")
    words = {"OPEN": "Calendar verified: a trading day", "WEEKEND": "Calendar verified: weekend",
             "HOLIDAY": "Calendar verified: exchange holiday"}.get(day_state, "Calendar verified")
    return _item("cal", INFO, words)


def data_item(source: dict | None, data: dict) -> dict[str, Any]:
    """Today's data: the decisions service's own data age (system status ``data``) and the capture state."""
    capture, market_open = data.get("capture"), bool(data.get("market_open"))
    if capture == DOWN:
        return _item("data", ACT if market_open else WATCH, f"Capture down: {data.get('capture_reason')}")
    status = (source or {}).get("status")
    if status == "WARN":
        return _item("data", WATCH, (source or {}).get("reason") or "Market data older than its limit")
    if capture == GAP:
        return _item("data", WATCH, f"Capture gap: {data.get('capture_reason')}")
    if status in (None, "UNAVAILABLE"):
        return _item("data", WATCH, (source or {}).get("reason") or "Market data age not known")
    if capture == RESTING:
        return _item("data", INFO, "Capture resting until the morning start")
    return _item("data", INFO, "Data fresh" if market_open else "Market closed: the last session's data")


def services_item(cards: list[dict]) -> dict[str, Any]:
    """The service cards (the AI card and a collector that rests on purpose are not 'down')."""
    judged = [c for c in cards if c.get("id") not in ("ai", "jobs") and not c.get("resting")]
    down = [c.get("label") or c.get("id") for c in judged if c.get("health") == "FAULT"]
    warn = [c.get("label") or c.get("id") for c in judged if c.get("health") == "WARN"]
    if down:
        return _item("services", ACT, "Down: " + ", ".join(down))
    if warn:
        return _item("services", WATCH, "Needs a look: " + ", ".join(warn))
    return _item("services", INFO, "All services answering")


def jobs_item(cards: list[dict]) -> dict[str, Any]:
    card = next((c for c in cards if c.get("id") == "jobs"), None) or {}
    if card.get("health") == "WARN":
        return _item("jobs", WATCH, card.get("message") or "A nightly job failed")
    if card.get("health") in (None, "UNAVAILABLE"):
        return _item("jobs", WATCH, card.get("message") or "Nightly job state not known")
    return _item("jobs", INFO, "Nightly jobs fine")


def readiness(items: list[dict]) -> dict[str, Any]:
    """The one verdict: READY unless an item needs fixing; ``worst`` = the first act item, else the first watch item."""
    fix = [i for i in items if i["level"] == ACT]
    watch = [i for i in items if i["level"] == WATCH]
    worst = (fix or watch or [None])[0]
    return {"state": FIX if fix else READY, "count": len(fix), "watch_count": len(watch),
            "worst": {k: worst[k] for k in ("id", "words", "fix_href")} if worst else None, "items": items}


# ── header.data ───────────────────────────────────────────────────────────────────────────────────────────────────────
def data_freshness(*, cards: list[dict], rest: dict | None, collection: dict | None, collection_error: str | None,
                   market_open: bool, budget_seconds: float | None, now: datetime) -> dict[str, Any]:
    """{prices_age_seconds, budget_seconds, capture, capture_reason, as_of, market_open} (see the module text)."""
    by_id = {c.get("id"): c for c in cards}
    view = collection or {}
    ticks = view.get("ticks") or {}
    age = _num(ticks.get("last_tick_age_s"))
    out = {"prices_age_seconds": round(age, 1) if age is not None else None, "budget_seconds": budget_seconds,
           "capture": OK, "capture_reason": None, "as_of": view.get("computed_at") or now.isoformat(),
           "market_open": market_open}
    collector, market = by_id.get("collector") or {}, by_id.get("market-data") or {}
    if collector.get("resting") or (rest or {}).get("collector"):
        out.update(capture=RESTING, capture_reason="the collector rests after the day's work; the morning start "
                                                   "starts it again")
        return out
    down = [c.get("label") or c.get("id") for c in (collector, market) if c and c.get("health") in ("FAULT",
                                                                                                    "UNAVAILABLE")]
    if down:
        out.update(capture=DOWN, capture_reason="not answering: " + ", ".join(down))
        return out
    reasons = []
    if market_open and age is not None and budget_seconds and age > budget_seconds:
        reasons.append(f"newest tick {age:.0f} s old (limit {budget_seconds:.0f} s)")
    if market_open and ticks.get("state") == "unavailable":
        reasons.append(ticks.get("text") or "tick counts not reported")
    for row in view.get("datasets") or []:
        if row.get("id") in LIVE_DATASETS and (row.get("gaps") or row.get("tone") == "act"):
            reasons.append(f"{row.get('label')}: {row.get('text') or row.get('word')}")
    if collection is None:
        reasons.append(f"data collection not read ({collection_error or 'no answer'})")
    if reasons:
        out.update(capture=GAP, capture_reason="; ".join(reasons))
    return out


def build(*, status: dict, cards: list[dict], rest: dict | None, collection: dict | None,
          collection_error: str | None, ban: dict | None, ban_error: str | None, schedule: Any, now: datetime,
          budget_seconds: float | None) -> dict[str, Any]:
    """{"readiness": ..., "data": ...} for the board header (the board passes what it already read)."""
    import shared.session
    sources = status.get("sources") or {}
    market_open = bool(status.get("market_open"))
    data = data_freshness(cards=cards, rest=rest, collection=collection, collection_error=collection_error,
                          market_open=market_open, budget_seconds=budget_seconds, now=now)
    today: date = now.astimezone(shared.session.IST).date()
    try:
        day_state, coverage = schedule.day_state(today), schedule.coverage(today)
    except Exception:  # noqa: BLE001 - an unreadable schedule is an unverified day (fails closed)
        day_state, coverage = None, None
    items = [kite_item(sources.get("kite"), now), ban_item(ban, ban_error), calendar_item(day_state, coverage),
             data_item(sources.get("data"), data), services_item(cards), jobs_item(cards)]
    return {"readiness": readiness(items), "data": data}
