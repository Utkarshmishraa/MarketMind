"""T-229 /monitor read model: the held positions read (split out of monitor.py, 17 Nov 2026, one role per module).

Reads the Tracker's positions and their quotes and turns each into a held row: its contract, the idea it came from and
that idea's stop, the chase limits, the quote state and the entry condition; links, lapses and overdue plans come from
monitor.py. Decision support only: nothing here places, modifies or cancels an order, approves anything or calls Kite.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from ideas import pnl_contract, stage_timing
from ideas.ideas import early_exit
from ideas.ideas import trade_evidence_log
from ideas.ideas.trade_attribution import evidence_state, execution_comparison, link_association
from ideas.contract_validity import UNVERIFIED, contract_check
from shared.session import IST
from ideas.ideas import monitor

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def _position_contract(position: dict, rows, today: date) -> dict | None:
    kind = position.get("kind")
    if kind == "OPTION":
        return contract_check({"tradingsymbol": position.get("tradingsymbol"),
                               "instrument_token": position.get("instrument_token"),
                               "expiry": position.get("expiry")}, rows, today)
    if kind == "FUTURE":
        check = contract_check({"tradingsymbol": position.get("tradingsymbol"), "expiry": position.get("expiry"),
                                "instrument_token": position.get("instrument_token")}, None, today)
        if check and check["state"] == UNVERIFIED:
            check["reason"] = "futures are not in the cached instrument list; contract not verified"
        return check
    return None


def _position_quote_contract(position: dict, catalogue_rows) -> dict:
    """Return the held option's quote identity, resolving a missing Tracker token from the cached catalogue.

    Old/manual Tracker rows can retain the tradingsymbol and expiry without its instrument token. The chain may also
    omit a far strike or same-day contract, so the quote reader needs the exact catalogue token to use the engine's
    subscribed tick feed for that contract.
    """
    symbol = str(position.get("tradingsymbol") or "").upper()
    match = next((row for row in catalogue_rows or []
                  if isinstance(row, dict)
                  and str(row.get("tradingsymbol") or row.get("symbol") or "").upper() == symbol), None)
    if not match:
        return {}
    return {
        "instrument_token": position.get("instrument_token") or match.get("instrument_token"),
        "lot_size": position.get("lot_size") or match.get("lot_size"),
        "strike": position.get("strike") if position.get("strike") is not None else match.get("strike"),
        "option_type": position.get("option_type") or match.get("instrument_type") or match.get("option_type"),
    }


def inherited_idea_stop(position: dict, link: dict | None, links: list[dict], ideas: dict) -> dict | None:
    """T-501 (T-389): an UNLINKED open fill on the contract of an idea the user approved, with no stop of its own,
    shows that idea's stop labelled "idea stop (not yours)". Information only: it is not the trade's stop, it is never
    used for R, risk or alerts, and a fill with its own stop (or a link) shows nothing here. None otherwise."""
    if link is not None or position.get("status") != "OPEN":
        return None
    if (position.get("risk_now") or {}).get("stop") is not None or (position.get("levels") or {}).get("stop") is not None:
        return None
    symbol = position.get("tradingsymbol")
    approved = sorted((ln for ln in links if ln.get("state") in ("WAITING_ENTRY", "ENTERED")
                       and ln.get("tradingsymbol") == symbol and ln.get("position_id") != position.get("id")),
                      key=lambda ln: ln.get("approved_at") or "", reverse=True)
    for ln in approved:
        idea = ideas.get(ln["idea_id"]) or {}
        stop = idea.get("stop")
        if isinstance(stop, (int, float)) and not isinstance(stop, bool) and stop > 0:
            return {"stop": stop, "idea_id": ln["idea_id"], "label": "idea stop (not yours)",
                    "basis": "the stop of the idea you approved on this contract; this fill is not linked to it, so "
                             "it is shown for reference only and never used for risk, R or alerts"}
    return None


def _chase_limits() -> dict:
    """T-1337: the gate's own chase / reward:risk thresholds (plain_facts.limits); unreadable = none (tone info)."""
    try:
        from ideas.ideas import plain_facts
        return plain_facts.limits()
    except Exception:  # noqa: BLE001 - a label's tone only; the fact itself still shows
        _log.warning("chase_limits_unreadable", exc_info=True)
        return {}


def _matched_idea(hint: dict | None, ideas: dict) -> dict | None:
    """The newest idea of today on this position's exact contract (the not-linked hint), else None."""
    found = [ideas[i] for i in (hint or {}).get("idea_ids") or [] if i in ideas and ideas[i].get("entry")]
    return max(found, key=lambda i: str(i.get("entry_at") or "")) if found else None


def position_chase(position: dict, idea: dict | None, lim: dict) -> dict | None:
    """T-1337: your own trade against the core idea it is linked or matched to: how far your average fill is past core's
    entry (rupees per lot, share of the way to T1, reward:risk from your fill with core's stop). Only on the idea's own
    contract and side; a label, never a gate (ideas/chase.py)."""
    if not idea or position.get("status") != "OPEN":
        return None
    contract = idea.get("contract") or {}
    if contract.get("tradingsymbol") and contract["tradingsymbol"] != position.get("tradingsymbol"):
        return None
    if str(idea.get("side") or "BUY").upper() != str(position.get("side") or "").upper():
        return None
    from ideas.ideas.chase import chase_fact
    lot = (position.get("lot_size") or contract.get("lot_size")) if position.get("kind") == "OPTION" else 1
    fact = chase_fact(entry=idea.get("entry"), stop=idea.get("stop"), targets=idea.get("targets") or [],
                      price=position.get("avg_price"), lot=lot, side=position.get("side") or "BUY",
                      basis="your average fill", chase_limit_pct=lim.get("chase_pct"), min_rr=lim.get("min_rr"))
    return {**fact, "idea_id": idea.get("idea_id")} if fact else None


def _idea_summary(idea: dict | None) -> dict | None:
    if not idea:
        return None
    contract = idea.get("contract") or {}
    return {"idea_id": idea["idea_id"], "symbol": idea.get("symbol"), "family": idea.get("family"),
            "status": idea.get("status"), "horizon": idea.get("horizon"), "entry": idea.get("entry"), "stop": idea.get("stop"),
            "targets": idea.get("targets") or [], "reasons": idea.get("reasons") or [],
            "underlying_invalidation": idea.get("underlying_invalidation"),
            "name": contract.get("display_name") or contract.get("label") or idea.get("symbol"),
            "tradingsymbol": contract.get("tradingsymbol"), "instrument_token": contract.get("instrument_token"),
            "contract": contract or None}


def _entry_condition(idea: dict | None) -> str | None:
    if not idea:
        return None
    first = next((e for e in idea.get("events") or [] if e.get("type") == "IDEA"), None)
    contract = idea.get("contract") or {}
    name = contract.get("display_name") or contract.get("label") or idea.get("symbol")
    if idea.get("entry"):
        return f"BUY {name} above {idea['entry']:.2f}" if first else f"BUY {name} at {idea['entry']:.2f}"
    return None


def _sort_key(position: dict) -> tuple:
    """T-254 (R-081, FT-19): latest entry on top; carried positions (no entry time of their own) below, by first-seen,
    newest first. The key is an immutable timestamp, never P&L, verdict or the last alert."""
    carried = position.get("opened_at_basis") == "CARRIED_FROM_EARLIER_SESSION" or not position.get("opened_at")
    entered = monitor._entry_time(position)
    return (1 if carried else 0, -(entered.timestamp() if entered else 0.0), str(position.get("id")))


def _market_open(now: datetime, kind: str | None) -> bool | None:
    """Whether the continuous session of this instrument's segment is open now (shared.session); None when unknown."""
    try:
        import shared.session
        sched = shared.session.load()
        state = sched.status(now.astimezone(IST).date()).state
        if state in ("HOLIDAY", "WEEKEND"):
            return False
        if state != "OPEN":   # UNVERIFIED day: unknown, never read as closed
            return None
        return sched.in_continuous(now, "FO" if kind == "OPTION" else "CM_CAS")
    except Exception:  # noqa: BLE001 - unknown stays unknown (stale logic unchanged)
        return None


def _seconds_since_open(now: datetime, kind: str | None) -> float | None:
    """Seconds since this instrument segment's first continuous window of today opened (shared.session); None when
    unknown or before it."""
    try:
        import shared.session
        local = now.astimezone(IST)
        windows = shared.session.load().continuous_windows(local.date(), "FO" if kind == "OPTION" else "CM_CAS")
        if not windows:
            return None
        since = (local - datetime.combine(local.date(), windows[0][0], IST)).total_seconds()
        return since if since >= 0 else None
    except Exception:  # noqa: BLE001 - unknown stays unknown (stale logic unchanged)
        return None


AWAITING_OPEN = "AWAITING_OPEN"


def _quote_state(position: dict, age, cfg: dict, now: datetime, cache: dict) -> dict:
    """``quote_stale`` + ``quote_state`` (FRESH | STALE | MARKET_CLOSED | AWAITING_OPEN) for one monitor row.
    T-3458 (live 13 Nov 09:15:12: six QUOTE_STALE alerts, 543 s old, 12 s after the open): a quote taken before today's
    continuous open (the 09:06 sync read: the previous session's price) was judged against the age limit as if the
    market had been open for 9 minutes. While the session has been open for less than the limit, a quote older than
    the open is AWAITING_OPEN: still never trusted (quote_stale stays True, no approach logic on it), but no stale
    alarm; once the session has been open longer than the limit without a newer quote it is STALE as before."""
    # code review 23 Oct #1: the Tracker's own price block says stale (a stored tick the stream no longer vouches for)
    old = age is None or age > cfg["quote_stale_seconds"] or (position.get("price") or {}).get("stale") is True
    tracker = str(((position.get("quote") or {}).get("state")) or "").upper()
    if tracker == "MARKET_CLOSED":
        closed = True
    else:
        kind = position.get("kind")
        if kind not in cache:
            cache[kind] = _market_open(now, kind)
        closed = cache[kind] is False
    if old and closed:
        return {"quote_stale": False, "quote_state": "MARKET_CLOSED"}
    if old and age is not None:
        key = ("since_open", position.get("kind"))
        if key not in cache:
            cache[key] = _seconds_since_open(now, position.get("kind"))
        since = cache[key]
        if since is not None and since <= cfg["quote_stale_seconds"] and age > since:
            return {"quote_stale": True, "quote_state": AWAITING_OPEN}
    return {"quote_stale": old, "quote_state": "STALE" if old else "FRESH"}


def _report_desk_checks(store, active: list[dict] | None, now: datetime) -> None:
    """T-911: the Desk's stale-price / approaching checks are reported to the one alert service on the worker pass (the
    GET path only previews them, T-442). Never raises into the monitor build."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            alert_service.report_derived_in(conn, active, now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - a failed report is retried on the next pass; the GET preview still shows it
        _log.warning("desk_check_report_failed", exc_info=True)


def _monitor_read(store, cfg: dict, now: datetime, rows, body: dict | None, persist_early_exit: bool,
                  writes: bool | None = None) -> dict:
    """Auto-link, link closing and the active / closed / waiting rows, then the pending queue rows to annotate."""
    writes = persist_early_exit if writes is None else writes
    today = now.astimezone(IST).date()
    positions = list(body["items"]) if body else []
    by_id = {p["id"]: p for p in positions if p.get("id")}
    ambiguous: dict[str, list[str]] = {}
    alerted: dict[str, dict] = {}
    if body is not None and writes:   # T-442: link writes belong to the worker pass, never to a GET
        ambiguous, alerted = monitor.link_positions(store, positions, now, cfg)
        monitor.close_links(store, by_id, now, cfg)
        monitor.report_overdue(store, by_id, now)
    elif body is not None and cfg["auto_link"]:   # a GET only shows what the worker pass will do
        alerted = monitor.alert_matches(store, positions, now, cfg)

    t = stage_timing.clock()   # T-1316: sub-stage timers (build.read.*) name where the read time goes
    links = store.links()
    lapsed_links = set() if writes else monitor.project_link_lapses(store, links, now, cfg, rows)
    stage_timing.lap("build.read.links", t)
    t = stage_timing.clock()
    entered = {link["position_id"]: link for link in links if link["state"] == "ENTERED" and link.get("position_id")}
    waiting_links = [link for link in links if link["state"] == "WAITING_ENTRY"]
    # T-262: compact events (every event and its type kept; only message texts and heavy detail keys left out). This
    # read uses the idea's own fields, its contract and its event types only, so the body is unchanged.
    today_ideas = store.ideas(limit=5000, session=today.isoformat(), events="compact")
    ideas = {i["idea_id"]: i for i in today_ideas}
    ideas.update(store.ideas_by_id({link["idea_id"] for link in links if link["idea_id"] not in ideas}))
    approved_ideas = {link["idea_id"] for link in links if link["state"] in ("WAITING_ENTRY", "ENTERED")}
    stage_timing.lap("build.read.ideas", t)
    t = stage_timing.clock()

    active = None
    closed_today = None
    if body is not None:
        sync_at = monitor._parse((body.get("sync") or {}).get("last_sync_at"))
        age = round((now - sync_at).total_seconds(), 1) if sync_at else None
        open_by_kind: dict = {}
        linger = timedelta(seconds=cfg["closed_linger_seconds"])
        chase_lim = _chase_limits()
        active = []
        for position in sorted(positions, key=_sort_key):
            closing = False
            if position.get("status") != "OPEN":
                closed_at = monitor._parse(position.get("closed_at"))
                if not (linger and closed_at and now - closed_at <= linger):
                    continue
                closing = True
            link = entered.get(position["id"])
            idea = ideas.get(link["idea_id"]) if link else None
            hint = None
            if link is None:
                matches = sorted(i["idea_id"] for i in today_ideas
                                 if (i.get("contract") or {}).get("tradingsymbol") == position.get("tradingsymbol")
                                 and i["idea_id"] not in approved_ideas)
                if matches:
                    # 9 Oct (demo review): an idea the user approved whose link lapsed / was skipped is never called
                    # "not approved"; the note says what happened to the approval instead.
                    ended = [link for link in links if link["idea_id"] in matches
                             and link["state"] in ("LAPSED", "SKIPPED", "CLOSED")]
                    note = "matches an idea (not approved)"
                    if ended:
                        last = max(ended, key=lambda link: link.get("updated_at") or "")
                        what = ("you skipped it" if last["state"] == "SKIPPED" else
                                "its earlier trade is closed" if last["state"] == "CLOSED" else
                                f"link {last.get('state_reason') or 'lapsed'} before this buy")
                        note = f"matches an idea you approved ({what}); not linked"
                    hint = {"idea_ids": matches, "note": note}
                found = alerted.get(position["id"])
                if found is not None:   # T-1338: why an alerted idea's exact contract did (not yet) link
                    hint = {"idea_ids": found.get("idea_ids") or [found["idea_id"]],
                            "note": found["reason"] if found["state"] == "UNLINKED" else
                            "matches the idea alerted on this exact contract: it links automatically on the next "
                            "monitor pass (not approved)"}
            quote_contract = _position_quote_contract(position, rows) if position.get("kind") == "OPTION" else {}
            contract = _position_contract({**position, **quote_contract}, rows, today)
            levels = position.get("levels") or {}
            events = position.get("events") or []
            active.append({
                "key": position["id"], "position_id": position["id"],
                # T-3313: the Kite account the Tracker named (only when more than one is registered)
                **({"account": position["account"]} if isinstance(position.get("account"), dict) else {}),
                "source": "MIA_IDEA" if link else "PERSONAL",
                "source_label": ("Idea · adopted after entry" if link and any(
                    event.get("to") == "ENTERED" and "adopted after entry" in str(event.get("note") or "").lower()
                    for event in link.get("history") or []) else
                    "Idea · linked automatically (alerted, not approved)" if link["link_basis"] == "AUTO_ALERT" else
                    f"Idea · linked {'auto' if link['link_basis'] == 'AUTO_SYMBOL' else 'manual'}")
                if link else "Personal" if hint else monitor.OWN_TRADE_LABEL,
                # T-1035 slice 1: a position with no idea link has no plan behind it (adding one is the follow-up)
                "plan_state": "IDEA_PLAN" if link else "NO_PLAN", "plan_words": None if link else monitor.NO_PLAN_WORDS,
                "name": position.get("display_name") or position.get("tradingsymbol"),
                "tradingsymbol": position.get("tradingsymbol"), "exchange": position.get("exchange"),
                "instrument_token": quote_contract.get("instrument_token") or position.get("instrument_token"),
                "strike": quote_contract.get("strike"), "option_type": quote_contract.get("option_type"),
                "kind": position.get("kind"), "side": position.get("side"), "underlying": position.get("underlying"),
                "quantity": position.get("quantity"), "lots": position.get("lots"),
                "lot_size": quote_contract.get("lot_size") or position.get("lot_size"),
                "avg_price": position.get("avg_price"), "ltp": position.get("ltp"), "quote_age_seconds": age,
                # T-1327: the Tracker's one price block for this leg (source, its own time, age, label): the same
                # price and age the 1 s price feed (/personal/prices) serves; quote_age_seconds stays the sync's age
                "price": position.get("price"),
                # 8 Oct 2026: outside the session an old quote is the last price at the close, not STALE (the Tracker's
                # quote.state for personal legs when it says so; else the session schedule). Unknown session = as before.
                **_quote_state(position, age, cfg, now, open_by_kind),
                "pnl": position.get("pnl"), "pnl_pct": position.get("pnl_pct"),
                # T-253: fills-basis figures passed through from the Tracker (never recomputed here)
                "realised": position.get("realised"), "unrealised": position.get("unrealised"),
                "leg_pnl": position.get("leg_pnl"), "pnl_basis": position.get("pnl_basis"),
                "avg_basis": position.get("avg_basis"), "leg_no": position.get("leg_no"),
                "anchor_entry": position.get("anchor_entry"), "sizing": position.get("sizing"),
                # 8 Oct 2026: passed through (additive) so the desk can say NRML / carried overnight
                "product": position.get("product"), "time_facts": position.get("time_facts"),
                # T-2100: the contract expiry (the carried-plan facts and the early-exit time stop rule read it)
                "expiry": position.get("expiry"),
                "display_name": position.get("display_name"),
                "broker_gtt": position.get("broker_gtt"),
                "risk_now": position.get("risk_now"), "product_reconciliation": position.get("product_reconciliation"),
                # T-1311: SL is core's own stop (rule / adopted plan, trailed) on every view and every stop check; the
                # risk stop (the farther of core / your own / your GTT stop, for the money at risk) is its own field and
                # your GTT levels are in level_sources.yours. Before, current_stop WAS the risk stop, so a GTT stop could
                # show as SL and drive STOP_APPROACHING.
                "stop": levels.get("stop"), "current_stop": levels.get("current_stop"),
                "current_stop_source": "MIA_RULE" if levels.get("current_stop") is not None else None,
                "risk_stop": (position.get("risk_now") or {}).get("stop"),
                "risk_stop_source": (position.get("risk_now") or {}).get("stop_source"),
                "level_sources": position.get("level_sources"),
                "trailing_stop": levels.get("trailing_stop"), "targets": levels.get("targets") or [],
                "levels_status": levels.get("status"), "verdict": position.get("verdict"),
                # T-3356: the Tracker's protective-hedge mark (group, BASE / PROTECTION), passed through
                "hedge": position.get("hedge"),
                # 9 Oct rehearsal: ONE trade R for an open leg, the Tracker's (risk_now.r_multiple_now, from its anchor
                # entry and the stop recorded at entry); the desk never recomputes it from the average and rule stop.
                "r_multiple_now": (position.get("risk_now") or {}).get("r_multiple_now"),
                "r_multiple_basis": (position.get("risk_now") or {}).get("r_multiple_basis"),
                "last_alert": ({"type": events[-1].get("type"), "at": events[-1].get("at")} if events else None),
                "alerts": events,
                "contract_state": contract["state"] if contract else None,
                "contract_reason": contract["reason"] if contract else None,
                "opened_at": position.get("opened_at"), "first_seen": position.get("first_seen"),
                "opened_at_basis": position.get("opened_at_basis"), "status": position.get("status"),
                "closing": closing,
                "link": ({"link_id": link["link_id"], "idea_id": link["idea_id"], "basis": link["link_basis"],
                          "entered_at": link["entered_at"], "attribution": link["attribution"],
                          "adopted_after_entry": any(
                              event.get("to") == "ENTERED" and "adopted after entry" in str(event.get("note") or "").lower()
                              for event in link.get("history") or [])} if link else None),
                "idea": _idea_summary(idea), "execution_comparison": execution_comparison(idea, position),
                # T-1186 (spec 8.4): the deterministic evidence state of this trade against its linked idea
                "evidence": {**evidence_state(position, link_association(link), idea),
                             "record": trade_evidence_log.record_url(position["id"])},   # T-2591: its own record, read-only
                "hint": hint, "link_candidates": ambiguous.get(position["id"], []),
                "idea_stop": inherited_idea_stop(position, link, links, ideas),
                "chase": position_chase(position, idea if link else _matched_idea(hint, ideas), chase_lim)})
        # T-331 (R-096): additive `early_exit: {active, history}` per row; LIVE only, never raises into this read.
        stage_timing.lap("build.read.active", t)
        if getattr(store, "mode", "LIVE") == "LIVE":
            stage_timing.timed("build.read.early_exit", early_exit.annotate_positions, store, active, by_id, now,
                               persist=persist_early_exit)
            if writes:   # T-1471: positions unread (no Tracker body) = None, so no open check is called closed
                _report_desk_checks(store, active if body is not None else None, now)
                if body is not None:   # T-2591: each changed assessment into its own record (worker pass only)
                    trade_evidence_log.record(store, active, now)
        t = stage_timing.clock()
        # T-253 (FT-02): the Tracker's single day summary (fills basis); nothing is recomputed from averages here.
        day = body.get("day") or {}
        # an older Tracker without `day`: the count of closed rows, P&L unknown (never recomputed from averages)
        closed_count = day.get("trades") if "trades" in day else sum(1 for p in positions if p.get("status") == "CLOSED")
        closed_today = {"count": closed_count, "gross_pnl": day.get("realised"),
                        "basis": "gross, FIFO from fills (a trade is a completed leg); costs not included",
                        "day": day or None}
        # T-254: the closed rows themselves (newest close first) for the collapsed "Closed today" list.
        # T-620 (D-04): every P&L figure of a row is the Tracker's per-leg contract, copied through (gross, charges
        # and net since entry and today, each with its basis or reason); `pnl` / `net_pnl` / `charges` are aliases of
        # the contract's since-entry figures, so the desk and Personal trades show the same numbers. Nothing is
        # recomputed here.
        closed_today["items"] = sorted(
            ({"key": p["id"], "name": p.get("display_name") or p.get("tradingsymbol"),
              "tradingsymbol": p.get("tradingsymbol"), "side": p.get("side"), "quantity": p.get("quantity"),
              "lot_size": p.get("lot_size"),
              "avg_price": p.get("avg_price"), "exit_price": p.get("exit_price"), "closed_at": p.get("closed_at"),
              "opened_at": p.get("opened_at"), **pnl_contract.contract_of(p), **pnl_contract.closed_aliases(p),
              # T-1525: the Tracker's closed-trade rule review (KEPT / BROKEN checks), copied through, never rebuilt
              "review": p.get("review"),
              # an older Tracker without the contract: its own realised figure, as before (never recomputed)
              "pnl": pnl_contract.contract_of(p)["gross_since_entry"] if p.get("pnl_contract") else p.get("realised")}
             for p in positions if p.get("status") == "CLOSED"),
            key=lambda c: (c["closed_at"] or "", c["key"]), reverse=True)
        stage_timing.lap("build.read.active", t)
        t = stage_timing.clock()

    open_positions = [p for p in positions if p.get("status") == "OPEN"]
    waiting = []
    for link in waiting_links:
        idea = ideas.get(link["idea_id"])
        contract = contract_check((idea or {}).get("contract"), rows if link["session"] == today.isoformat() else None,
                                  today)
        same = [p["id"] for p in open_positions if p.get("tradingsymbol") == link.get("tradingsymbol")
                and p["id"] not in entered]
        related = [p["id"] for p in open_positions if p.get("underlying") == link.get("underlying")
                   and p["id"] not in same and p["id"] not in entered]
        waiting.append({"key": link["link_id"], "link_id": link["link_id"], "idea_id": link["idea_id"],
                        "inbox_event_id": link["inbox_event_id"], "tradingsymbol": link.get("tradingsymbol"),
                        "underlying": link.get("underlying"), "approved_at": link["approved_at"],
                        "lapse_at": link.get("lapse_at"), "entry_condition": _entry_condition(idea),
                        "idea": _idea_summary(idea),
                        "contract_state": contract["state"] if contract else None,
                        "contract_reason": contract["reason"] if contract else None,
                        "candidates": {"same_contract": same, "same_underlying": related},
                        "ambiguous": len(same) > 1})
    stage_timing.lap("build.read.waiting", t)

    pending = stage_timing.timed("build.read.pending", store.inbox.select, statuses=[monitor.PENDING],
                                 categories=cfg["queue_categories"], limit=100000)
    if not writes:   # T-442: a due lapse leaves the queue at once, as after the sweep; nothing is written
        due = {event_id for event_id, _ in stage_timing.timed("build.read.lapses", monitor.project_lapses, store, pending,
                                                               now, rows, cfg)}
        pending = [i for i in pending if i["event_id"] not in due]
    return {"active": active, "closed_today": closed_today, "waiting": waiting, "pending": pending,
            "lapsed_links": lapsed_links}
