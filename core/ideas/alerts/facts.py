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

from shared.contracts.event_kinds import STOP_HIT_KINDS, target_number
from ideas.alerts.model import IST, Fact, alert_id, parse_time
from shared.contracts.numeric import to_float

DESK_CHECK = "DESK_CHECK"
DERIVED_KINDS = ("QUOTE_STALE", "STOP_APPROACHING", "TARGET_APPROACHING")
SIGNAL_INVALIDATED = "SIGNAL_INVALIDATED"
INVALIDATION_REASON = "UNDERLYING_INVALIDATION"
NOT_ALERT_STATUSES = ("HELD_BACKTEST", "INFO_ONLY")
# Owner decision 6 Nov 2026 (T-3092, reversing T-2953; docs/DECISIONS.md): every new idea notifies. A new entry row raises
# its alert whatever its card's status at intake: approvable, information only or held. Verification is stated on the
# alert, never a reason for silence. A later status (LAPSED, REJECTED, APPROVED: a backfill) is history, no new alert.
NEW_ENTRY_STATUSES = ("PENDING_APPROVAL", "ALERT_ONLY", *NOT_ALERT_STATUSES)
# T-2049 (live 26 Oct: 45 ideas EXPIRED, no 'Entry not triggered' in alert history): every follow-up of a held idea is
# stored HELD_BACKTEST (by the holding modes D-013 deleted), and a held row was never an alert, so the end of a card the
# Desk showed never reached history. The expiry note of a held idea is an INFO alert (no sound, no banner); the row
# keeps HELD_BACKTEST and every other held row (its entry, target, stop) stays out of the alerts, as before.
HELD_END_NOTES = ("IDEA_EXPIRED",)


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


def _new_idea_detail(item: dict, contract: dict, severity: str, when: datetime | None, acfg: dict) -> dict:
    """T-3092: what a new idea's alert states and stamps when it fires: its contract's name, its verification status, its
    tier and rank (idea_rank.fired_stamp: measured by later sessions)."""
    from ideas.ideas.desk_action import intake_verification
    from ideas.ideas.idea_rank import fired_detail
    from ideas.alerts.signal_groups import setup_of
    setup = setup_of(item.get("payload"))
    return {"label": contract.get("display_name") or contract.get("label"), "verification": intake_verification(item),
            "fired": fired_detail(item, when, severity, acfg["idea_flow"]), **({"setup": setup} if setup else {})}


def from_inbox(item: dict, acfg: dict | None, at: datetime | None = None) -> Fact | None:
    """The fact behind an inbox row; None when the row is not an alert (an index plan or watchlist note, a held or
    info-only item, a retired type). ``acfg`` = ideas.alert_budget.load_config() (None when invalid: every
    alert is then critical, so nothing is suppressed or expires early)."""
    from ideas import alert_budget
    payload = item.get("payload") or {}
    status, category = item.get("status"), item.get("category")
    kind = str(payload.get("event_type") or payload.get("decision") or "").upper()
    detail = payload.get("detail") if isinstance(payload.get("detail"), dict) else {}
    invalidated = kind == "IDEA_CANCELLED" and detail.get("reason") == INVALIDATION_REASON
    if invalidated:   # T-1187 (spec 7.6 "signal invalidation"): the setup broke before its entry traded
        kind = SIGNAL_INVALIDATED
    held_end = status == "HELD_BACKTEST" and kind in HELD_END_NOTES
    entry = acfg is not None and kind in acfg["entry_events"] and category not in ("TRADE", "PERSONAL_TRADE")
    if (status in NOT_ALERT_STATUSES and not held_end and not entry) or category in ("INDEX_PLAN", "WATCHLIST") \
            or kind == "WATCHLIST" or not kind:
        return None
    if acfg is not None and kind in acfg["retired_events"]:
        return None
    from ideas.ideas import paper_only
    if paper_only.applies(item):   # owner 26 Oct 2026: option ideas are paper only (tracked, never alerted)
        return None
    if entry and status not in NEW_ENTRY_STATUSES:
        return None
    view = {"category": category, "event_type": kind, "position_id": payload.get("position_id"),
            "idea_id": payload.get("idea_id"), "status": status}
    # T-3092: a new idea and its entry being reached are ACTION tier (alert_budget.tier_of): sound and
    # banner, stating their verification status (detail.verification) in plain words.
    severity = ("info" if held_end else "critical" if acfg is None else alert_budget.tier_of(view, acfg))
    when = parse_time(item.get("event_at")) or parse_time(item.get("received_at")) or at
    as_of, source = data_time(item, payload)
    return Fact(kind=kind, subject=subject_of(payload, kind, item["event_id"]), severity=severity,
                producer=f"{item.get('source') or 'UNKNOWN'}:{category}", producer_ref=item["event_id"], at=when,
                data_as_of=as_of, data_source=source, entry=entry, symbol=item.get("symbol"), title=item.get("title"),
                category=category, position_id=payload.get("position_id"), idea_id=payload.get("idea_id"),
                tradingsymbol=payload.get("tradingsymbol") or _contract(payload).get("tradingsymbol"),
                test=bool(item.get("test")),
                detail={"reason": INVALIDATION_REASON, "invalidation": detail.get("invalidation"),
                        "underlying": detail.get("underlying")} if invalidated
                # T-1115: a trailed stop hit on a personal trade names the trail (initial stop, stop hit, each move)
                else {"trail": detail["trail"]} if kind == "TRAILING_STOP_HIT" and isinstance(detail.get("trail"), dict)
                else _new_idea_detail(item, _contract(payload), severity, when, acfg) if entry
                else {})


def row_stop(row: dict) -> float | None:
    """T-2050: the stop a Desk check measures is the stop IN FORCE the Tracker sends (level_sources.in_force, T-2003: your
    plan > your GTT > core rule with its trail), the one every view shows; never a tighter core trail (26 Oct NIFTY 22600 CE:
    trail 150.60 vs your GTT 120). A row without an in-force answer keeps its own stop (alerts-fx.js rowStop, same rule)."""
    force = (row.get("level_sources") or {}).get("in_force") if isinstance(row.get("level_sources"), dict) else None
    if isinstance(force, dict):
        return to_float(force.get("stop"))
    return to_float(row.get("current_stop") if row.get("current_stop") is not None else row.get("stop"))


def _is_long(row: dict) -> bool:
    side = str(row.get("side") or "").upper()
    if side in ("BUY", "SELL"):
        return side == "BUY"
    stop, avg = row_stop(row), to_float(row.get("avg_price"))
    return stop < avg if stop is not None and avg is not None else True


def levels_reached(row: dict) -> tuple[bool, int]:
    """T-1248 (RECURRING, live 22-23 Oct): (stop already hit, targets already hit) for one Desk row, from the position's
    own Tracker events (``alerts``: STOP_HIT / TARGET_<n>_HIT, each emitted at most once per leg and level). The Tracker
    stops checking targets once the stop is hit (trades/personal_trades._check); the Desk check follows it."""
    stop_hit, targets_hit = False, 0
    for event in row.get("alerts") or []:
        kind = str((event or {}).get("type") or "").upper() if isinstance(event, dict) else ""
        if kind in STOP_HIT_KINDS:
            stop_hit = True
        elif (number := target_number(kind)) is not None:
            targets_hit = max(targets_hit, number)
    return stop_hit, targets_hit


def derived(active: list[dict] | None, now: datetime, cfg: dict, open_ids=frozenset(), told: dict | None = None) -> list[Fact]:
    """The Desk checks that hold now, one fact per (kind, position). Same rules as alerts-fx.js classify (derived part):
    a stale quote is never used for approach logic; STOP_APPROACHING when the share of the entry-to-stop distance left
    is <= stop_fraction; TARGET_APPROACHING for the next target likewise (target_fraction).
    T-1248 hysteresis: ``open_ids`` = the alert ids of the Desk checks open now. An open approaching check keeps
    holding until the share left is above its fraction + ``clear_margin`` (alerts.yaml approach_hysteresis), and an
    open stop check also holds at or through the stop (STOP_HIT, its own producer, supersedes it), so a price sitting
    on the line raises it once instead of firing and clearing on every poll.
    T-1248 root cause (RECURRING, 22-23 Oct alert_events + quote tape): the check judged the raw level list, so after
    the position's own STOP_HIT / TARGET_<n>_HIT a price coming back near that level raised a NEW "approaching" alert
    for a level already reached, and the next tick through it cleared it (3 of the 4 sub-minute flaps). Only levels
    still ahead in the plan are approached: no STOP_APPROACHING / TARGET_APPROACHING after the stop is hit, and the
    next target is the first one not yet hit (``levels_reached``).
    T-3201: ``told`` = {position key: the stop already warned about this session}: the same stop warns once; a stop that moved warns again."""
    ap, out = cfg["approach"], []
    told = told or {}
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
        age = to_float(r.get("quote_age_seconds"))
        as_of = now - timedelta(seconds=age) if age is not None else None
        if r.get("quote_stale"):
            if r.get("quote_state") == "AWAITING_OPEN":   # T-3458: a pre-open price in the open's first minute: no
                continue                                  # stale alarm and no approach logic on it (monitor_positions._quote_state)
            out.append(Fact(kind="QUOTE_STALE", severity="action", producer_ref="", data_as_of=as_of,
                            data_source="quote", detail={"quote_age_seconds": age}, **base))
            continue
        ltp, avg = to_float(r.get("ltp")), to_float(r.get("avg_price"))
        if ltp is None or avg is None:
            continue
        stop_hit, targets_hit = levels_reached(r)
        if stop_hit:   # the plan ended at the stop: STOP_HIT (critical, its own producer) is the alert
            continue
        sgn = 1 if _is_long(r) else -1
        # T-3356: a hedged pair's protection leg (the Tracker's mark) is not warned near its own premium stop
        protection = isinstance(r.get("hedge"), dict) and r["hedge"].get("role") == "PROTECTION"
        stop = None if protection else row_stop(r)
        if stop is not None:
            left, denom = sgn * (ltp - stop), max(abs(avg - stop), ltp * ap["min_denominator_pct"])
            hold = held("STOP_APPROACHING", key)
            line = ap["stop_fraction"] + (margin if hold else 0.0)
            if (left > 0 or hold) and denom > 0 and left / denom <= line and (hold or told.get(key) != stop):
                out.append(Fact(kind="STOP_APPROACHING", severity="action", producer_ref="", data_as_of=as_of,
                                data_source="quote", detail={"stop": stop, "ltp": ltp}, **base))
        targets = sorted((t for t in (to_float(x) for x in (r.get("targets") or [])) if t is not None), key=lambda t: sgn * t)
        nxt = next(((i, t) for i, t in enumerate(targets) if i >= targets_hit and sgn * (t - ltp) > 0), None)
        if nxt is not None:
            idx, target = nxt
            gap, denom = sgn * (target - ltp), max(abs(target - avg), ltp * ap["min_denominator_pct"])
            line = ap["target_fraction"] + (margin if held("TARGET_APPROACHING", key) else 0.0)
            if denom > 0 and gap / denom <= line:
                out.append(Fact(kind="TARGET_APPROACHING", severity="info", producer_ref="", data_as_of=as_of,
                                data_source="quote", detail={"level": idx + 1, "target": target, "ltp": ltp}, **base))
    return out


# ── T-1335: the liquidity watch (owner 22 Oct 2026 13:45: "it should be kept under check and watch for liquidity") ───
# Inputs come from the monitor worker pass (monitor_build._exit_values: every open option leg judged with risk.yaml
# option_quality from the ONE batched quote read). T-3201 (2-6 Nov: 61 of the owner's alerts, nearly all a spread of 2-3 % on a
# 2 % limit, or the read itself failing): the leg's exit read is a field of its state line (``exit_read``), and
# LIQUIDITY_WORSENED (action) sounds only when the leg crosses into hard to exit: no bid, or a spread past
# alerts.yaml liquidity_hysteresis.hard_spread_factor x the limit (UNCALIBRATED, ADVISORY); it stays open until a FRESH read is
# back under that line by clear_margin, then clears in silence. A read that is not fresh (stale copy, too old, pending, backoff) or that could not
# judge the contract (T-3111: NO_QUOTE: 6 Nov 10:35:13 all 6 open legs read "contract not found", cleared 66 s later) says
# nothing about the book: it HOLDS an open alert with the reason and age and never opens one.
# T-3111: only an open leg is watched. An idea card's liquidity is judged on the card (desk_action.liquidity_check): the
# old idea branch took the card's title ("NEW IDEA · ULTRACEMCO", "APPROACHING · HAVELLS NOV 1080 CE") at action tier for
# a contract nobody held. A title comes from the alert's kind, never from an inbox row.
LIQUIDITY_WATCH = "LIQUIDITY_WATCH"
LIQUIDITY_WORSENED = "LIQUIDITY_WORSENED"
LIQUIDITY_KINDS = (LIQUIDITY_WORSENED,)
HARD_TO_EXIT_WORDS = "Hard to exit"
NO_BID_REASON = "no two-sided bid/ask"   # liquidity._judge's words for a contract that was found and has no real book


def _quote_facts(q: dict) -> dict:
    return {k: q.get(k) for k in ("verdict", "bid", "ask", "spread_pct", "volume_lots", "oi_lots", "as_of", "source",
                                  "minutes_since_last_trade")} | {"limits": q.get("limits"), "reasons": q.get("reasons")}


def hard_to_exit(q: dict, factor: float) -> bool:
    """A judged quote (liquidity.build_quote) with no bid to sell into, or a spread past ``factor`` x the limit. Volume or open interest under its limit with a tight spread is thin, not hard to leave."""
    spread, limit = to_float(q.get("spread_pct")), to_float((q.get("limits") or {}).get("max_spread_pct"))
    return not (to_float(q.get("bid")) or 0) > 0 or (spread is not None and limit is not None and spread > limit * factor)


def exit_read(q: dict | None, factor: float) -> str:
    """The word on the position's state line, from one judged quote: never a guess when the read says nothing."""
    q = q if isinstance(q, dict) else {}
    if not q or read_failed(q):
        return "exit read not known"
    return "hard to exit" if hard_to_exit(q, factor) else "thin" if q.get("verdict") == "THIN" else "easy to exit"


def read_failed(q: dict) -> bool:
    """T-3111: NO_QUOTE because OUR read could not judge the contract (not found, no lot size, a limit missing), not
    because the contract has no book. The one NO_QUOTE that is a real fact about the market is "no two-sided bid/ask"."""
    return q.get("verdict") == "NO_QUOTE" and not any(str(r).startswith(NO_BID_REASON) for r in q.get("reasons") or [])


def liquidity_clear(q: dict, margin: float, factor: float) -> bool:
    """Back under the hard-to-exit line by ``margin`` (a share of it), with a bid: a spread sitting on the line stays one alert."""
    spread, limit = to_float(q.get("spread_pct")), to_float((q.get("limits") or {}).get("max_spread_pct"))
    return (to_float(q.get("bid")) or 0) > 0 and spread is not None and limit is not None and spread <= limit * factor * (1 - margin)


def _reason_kinds(q: dict) -> frozenset[str]:
    """The limits a judged quote is past ('Bid-ask spread', 'Open interest', ...), without their figures."""
    return frozenset(str(r).split(":")[0].strip() for r in q.get("reasons") or [] if str(r).strip())


def material_step(q: dict, before: dict, step: float) -> bool:
    """T-2002: is this thin read materially worse than ``before`` (the last firing's read, or the quote the idea was
    shown with)? No bid where there was one, a limit past that was not past, or the spread up by ``step`` of it."""
    had_bid, bid = (to_float(before.get("bid")) or 0) > 0, (to_float(q.get("bid")) or 0) > 0
    if had_bid and not bid:
        return True
    if before.get("reasons") is not None and not _reason_kinds(q) <= _reason_kinds(before):
        return True
    spread, was = to_float(q.get("spread_pct")), to_float(before.get("spread_pct"))
    return spread is not None and (was is None or spread >= was * (1 + step))


def liquidity_watch(subjects: list[dict] | None, now: datetime, cfg: dict, open_ids=frozenset(),
                    known=None) -> tuple[list[Fact], list[str]]:
    """(facts that hold now, ids of open WORSENED alerts to clear). ``open_ids``: the open liquidity alerts. A subject
    that is not an open leg (``pos:``) is no alert's business here.
    T-2002 (live 26 Oct: 60 of 92 shown alerts LIQUIDITY_WORSENED, IREDA 10x on a 2.48% spread around the 2% limit):
    ``known`` = {position subject: the read already told to the user}: the last firing of a WORSENED alert that has
    since cleared, or the THIN quote the leg's idea was shown with (its buy raised ENTRY_AGAINST_EVIDENCE, T-2001).
    Such a leg opens WORSENED again only on a material step (material_step, alerts.yaml liquidity_hysteresis.refire_step)."""
    margin = float((cfg.get("liquidity") or {}).get("clear_margin") or 0.0)
    step = float((cfg.get("liquidity") or {}).get("refire_step") or 0.0)
    factor = float((cfg.get("liquidity") or {}).get("hard_spread_factor") or 1.0)
    known = known or {}
    session = now.astimezone(IST).date().isoformat()
    out: list[Fact] = []
    clears: list[str] = []
    for s in subjects or []:
        subject, q = s.get("subject"), s.get("quote") if isinstance(s.get("quote"), dict) else {}
        if not subject or not subject.startswith("pos:"):
            continue
        worsened_id = alert_id(LIQUIDITY_WORSENED, subject, session)
        name = s.get("title") or s.get("tradingsymbol") or s.get("symbol")
        base = dict(subject=subject, producer=LIQUIDITY_WATCH, producer_ref="", at=now, position_id=s.get("position_id"),
                    tradingsymbol=s.get("tradingsymbol"), symbol=s.get("symbol"), category=s.get("category"),
                    data_as_of=parse_time(q.get("as_of")), data_source="quote")

        def fact(kind: str, detail: dict) -> Fact:
            # T-4012 (19 Nov scorecard: 82 firings on 65 positions, 5 % pressed Seen): a wide spread alone is information (no
            # sound); only a leg with NO bid, one that cannot be sold at all now, stays an action
            no_bid = detail.get("read") == "FRESH" and not (to_float(detail.get("bid")) or 0) > 0
            return Fact(kind=kind, severity="action" if no_bid else "info", detail=detail,
                        title=f"{HARD_TO_EXIT_WORDS} · {name}" if name else HARD_TO_EXIT_WORDS, **base)
        if not s.get("fresh") or read_failed(q):
            if worsened_id in open_ids:   # hold, never clear on a read that says nothing about the book
                why = s.get("why") or "; ".join(str(r) for r in q.get("reasons") or []) or "no usable quote"
                out.append(fact(LIQUIDITY_WORSENED, {"read": "UNAVAILABLE", "reason": why, "age_s": s.get("age_s")}))
            continue
        detail = {"read": "FRESH", "age_s": s.get("age_s"), **_quote_facts(q)}
        if worsened_id in open_ids and not liquidity_clear(q, margin, factor):
            out.append(fact(LIQUIDITY_WORSENED, detail))
        elif worsened_id not in open_ids and hard_to_exit(q, factor):
            if subject not in known or material_step(q, known[subject], step):
                out.append(fact(LIQUIDITY_WORSENED, detail))
        elif worsened_id in open_ids:
            clears.append(worsened_id)
    return out, clears
