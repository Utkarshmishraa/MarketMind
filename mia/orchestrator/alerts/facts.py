"""T-911: producer facts.

* ``from_inbox(item)``: the fact behind an inbox row. Every producer's alert (idea engine, Tracker personal events,
  Tracker setups, early exit, decision outbox) reaches the Orchestrator as an inbox row; the inbox hands the row to the
  service, which alone decides whether an alert exists. The row is the producer's evidence (``producer_ref``).
* ``derived(active, now, cfg)``: the Desk's own checks (QUOTE_STALE, STOP_APPROACHING, TARGET_APPROACHING), evaluated on
  the server from the monitor's active rows (the same rules alerts-fx.js used in the browser), so they get an id, a
  server acknowledgement on every device, and history.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from orchestrator.alerts.model import IST, Fact, alert_id, parse_time

DESK_CHECK = "DESK_CHECK"
DERIVED_KINDS = ("QUOTE_STALE", "STOP_APPROACHING", "TARGET_APPROACHING")
SIGNAL_INVALIDATED = "SIGNAL_INVALIDATED"
INVALIDATION_REASON = "UNDERLYING_INVALIDATION"
NOT_ALERT_STATUSES = ("HELD_BACKTEST", "INFO_ONLY")


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _contract(payload: dict) -> dict:
    """The payload's contract when it is a dict (a malformed one is ignored: T-362 rows carry a string)."""
    value = payload.get("contract")
    return value if isinstance(value, dict) else {}


def subject_of(payload: dict, kind: str, event_id: str) -> str:
    """What the alert is about: a position, an idea, a tracked trade, the account, a contract; else the row itself."""
    if kind == "WATCH_LOST":
        return "account:personal"
    for key, prefix in (("position_id", "pos"), ("idea_id", "idea"), ("trade_id", "trade"), ("forecast_id", "forecast")):
        if payload.get(key):
            return f"{prefix}:{payload[key]}"
    symbol = payload.get("tradingsymbol") or _contract(payload).get("tradingsymbol")
    return f"sym:{symbol}" if symbol else f"ref:{event_id}"


def data_time(item: dict, payload: dict) -> tuple[datetime | None, str | None]:
    """The time of the data behind the fact, and what it is. Unknown stays None (shown as "data time unknown")."""
    quote = payload.get("quote") if isinstance(payload.get("quote"), dict) else {}
    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
    for value, source in ((payload.get("quote_at"), payload.get("quote_basis") or "quote"),
                          (payload.get("quote_observed_at"), "quote"), (payload.get("observed_at"), "quote"),
                          (quote.get("observed_at") or quote.get("as_of"), "quote"),
                          (detail.get("quote_as_of"), "quote"), (detail.get("bar_time"), "bar")):
        at = parse_time(value)
        if at is not None:
            return at, str(source)
    if item.get("source") in ("IDEAS", "REPLAY"):   # an idea event's time IS its closed bar's time
        at = parse_time(item.get("event_at"))
        if at is not None:
            return at, "bar"
    return None, None


def from_inbox(item: dict, acfg: dict | None, at: datetime | None = None) -> Fact | None:
    """The fact behind an inbox row; None when the row is not an alert (an index plan or watchlist note, a held or
    info-only item, a retired type). ``acfg`` = orchestrator.alert_budget.load_config() (None when invalid: every
    alert is then critical, so nothing is suppressed or expires early)."""
    from orchestrator import alert_budget
    payload = item.get("payload") or {}
    status, category = item.get("status"), item.get("category")
    kind = str(payload.get("event_type") or payload.get("decision") or "").upper()
    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
    invalidated = kind == "IDEA_CANCELLED" and detail.get("reason") == INVALIDATION_REASON
    if invalidated:   # T-1187 (spec 7.6 "signal invalidation"): the setup broke before its entry traded
        kind = SIGNAL_INVALIDATED
    if status in NOT_ALERT_STATUSES or category in ("INDEX_PLAN", "WATCHLIST") or kind == "WATCHLIST" or not kind:
        return None
    if acfg is not None and kind in acfg["retired_events"]:
        return None
    entry = acfg is not None and kind in acfg["entry_events"] and category not in ("TRADE", "PERSONAL_TRADE")
    if entry and status != "PENDING_APPROVAL":
        return None
    view = {"category": category, "event_type": kind, "position_id": payload.get("position_id"),
            "idea_id": payload.get("idea_id"), "status": status}
    severity = "critical" if acfg is None else "action" if entry else alert_budget.tier_of(view, acfg)
    when = parse_time(item.get("event_at")) or parse_time(item.get("received_at")) or at
    as_of, source = data_time(item, payload)
    # T-1247: an option entry whose live quote was judged THIN when it was saved (ideas/store._entry_quotes; the same
    # liquidity.watch_only rule the card read applies) is born watch-only: the service never fires it.
    thin = entry and _thin(payload.get("entry_liquidity"))
    return Fact(kind=kind, subject=subject_of(payload, kind, item["event_id"]), severity=severity,
                producer=f"{item.get('source') or 'UNKNOWN'}:{category}", producer_ref=item["event_id"], at=when,
                data_as_of=as_of, data_source=source, entry=entry, symbol=item.get("symbol"), title=item.get("title"),
                category=category, position_id=payload.get("position_id"), idea_id=payload.get("idea_id"),
                tradingsymbol=payload.get("tradingsymbol") or _contract(payload).get("tradingsymbol"),
                test=bool(item.get("test")), watch_only=bool(thin),
                detail={"watch_only": thin} if thin else (
                    {"reason": INVALIDATION_REASON, "invalidation": detail.get("invalidation"),
                     "underlying": detail.get("underlying")} if invalidated else {}))


def _thin(quote) -> dict | None:
    from orchestrator.ideas import liquidity
    return liquidity.watch_only(quote) if isinstance(quote, dict) else None


def _is_long(row: dict) -> bool:
    side = str(row.get("side") or "").upper()
    if side in ("BUY", "SELL"):
        return side == "BUY"
    stop, avg = _num(row.get("current_stop") if row.get("current_stop") is not None else row.get("stop")), _num(row.get("avg_price"))
    return stop < avg if stop is not None and avg is not None else True


def derived(active: list[dict] | None, now: datetime, cfg: dict, open_ids=frozenset()) -> list[Fact]:
    """The Desk checks that hold now, one fact per (kind, position). Same rules as alerts-fx.js classify (derived part):
    a stale quote is never used for approach logic; STOP_APPROACHING when the share of the entry-to-stop distance left
    is <= stop_fraction; TARGET_APPROACHING for the next target likewise (target_fraction).
    T-1248 hysteresis: ``open_ids`` = the alert ids of the Desk checks open now. An open approaching check keeps
    holding until the share left is above its fraction + ``clear_margin`` (alerts.yaml approach_hysteresis), and an
    open stop check also holds at or through the stop (STOP_HIT, its own producer, supersedes it), so a price sitting
    on the line raises it once instead of firing and clearing on every poll."""
    ap, out = cfg["approach"], []
    margin = float(ap.get("clear_margin") or 0.0)
    session = now.astimezone(IST).date().isoformat()

    def held(kind: str, key: str) -> bool:
        return alert_id(kind, f"pos:{key}", session) in open_ids
    for r in active or []:
        if r.get("closing"):
            continue
        key = str(r.get("position_id") or r.get("key") or "")
        if not key:
            continue
        base = dict(subject=f"pos:{key}", producer=DESK_CHECK, at=now, position_id=key, category="PERSONAL_TRADE",
                    symbol=r.get("underlying"), tradingsymbol=r.get("tradingsymbol"), title=r.get("name"))
        age = _num(r.get("quote_age_seconds"))
        as_of = now - timedelta(seconds=age) if age is not None else None
        if r.get("quote_stale"):
            out.append(Fact(kind="QUOTE_STALE", severity="action", producer_ref="", data_as_of=as_of,
                            data_source="quote", detail={"quote_age_seconds": age}, **base))
            continue
        ltp, avg = _num(r.get("ltp")), _num(r.get("avg_price"))
        if ltp is None or avg is None:
            continue
        sgn = 1 if _is_long(r) else -1
        stop = _num(r.get("current_stop") if r.get("current_stop") is not None else r.get("stop"))
        if stop is not None:
            left, denom = sgn * (ltp - stop), max(abs(avg - stop), ltp * ap["min_denominator_pct"])
            hold = held("STOP_APPROACHING", key)
            line = ap["stop_fraction"] + (margin if hold else 0.0)
            if (left > 0 or hold) and denom > 0 and left / denom <= line:
                out.append(Fact(kind="STOP_APPROACHING", severity="action", producer_ref="", data_as_of=as_of,
                                data_source="quote", detail={"stop": stop, "ltp": ltp}, **base))
        targets = sorted((t for t in (_num(x) for x in (r.get("targets") or [])) if t is not None), key=lambda t: sgn * t)
        nxt = next(((i, t) for i, t in enumerate(targets) if sgn * (t - ltp) > 0), None)
        if nxt is not None:
            idx, target = nxt
            gap, denom = sgn * (target - ltp), max(abs(target - avg), ltp * ap["min_denominator_pct"])
            line = ap["target_fraction"] + (margin if held("TARGET_APPROACHING", key) else 0.0)
            if denom > 0 and gap / denom <= line:
                out.append(Fact(kind="TARGET_APPROACHING", severity="info", producer_ref="", data_as_of=as_of,
                                data_source="quote", detail={"level": idx + 1, "target": target, "ltp": ltp}, **base))
    return out
