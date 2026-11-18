"""T-229 /monitor read model: building one answer (split out of monitor.py, 17 Nov 2026, one role per module).

``build_monitor`` runs the steps: prepare (config, clock, lapse sweep), the held positions read (monitor_positions),
the option legs' exit values and quality, the cards (monitor_cards), the display quotes, the shown-card record and the
monitoring causes report. Decision support only: nothing here places, modifies or cancels an order, approves anything
or calls Kite.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Awaitable, Callable

from ideas import stage_timing
from ideas.inbox import HELD_BACKTEST
from ideas import clock as clk
from ideas.ideas import monitor, monitor_cards, monitor_positions
from ideas.ideas import monitor_settings

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def _option_leg(row: dict) -> bool:
    symbol = str(row.get("tradingsymbol") or "").upper()
    return not row.get("closing") and (symbol.endswith("CE") or symbol.endswith("PE"))


_QUALITY: dict = {"at": 0.0, "limits": None}


def option_quality() -> dict:
    """T-1335: risk.yaml option_quality (the gate's own spread / volume / OI limits), re-read at most every 30 s. The
    open legs' exit facts were judged with no limits ({}), so every leg read NO_QUOTE ("limit missing"); cards and
    positions now follow ONE rule. Unreadable: {} (the quote then says the limit is missing: fail closed, never OK)."""
    if _QUALITY["limits"] is not None and clk.monotonic() - _QUALITY["at"] < monitor_settings.QUALITY_TTL_SECONDS:
        return _QUALITY["limits"]
    try:
        from shared.contracts import risk_rules
        limits = (risk_rules.load_config()[0] or {}).get("option_quality") or {}
    except Exception:  # noqa: BLE001 - judged as "limit missing" (NO_QUOTE), never as OK
        _log.warning("option_quality_unreadable", exc_info=True)
        limits = {}
    _QUALITY.update(at=clk.monotonic(), limits=limits if isinstance(limits, dict) else {})
    return _QUALITY["limits"]


def _leg_side(given, tradingsymbol) -> str | None:
    """CE / PE of an option leg: the given side, else its tradingsymbol's suffix (_option_leg's own rule). T-3111: a row
    read while the instrument list is not loaded (just after a restart) has no option_type."""
    side = str(given or "").upper()
    symbol = str(tradingsymbol or "").upper()
    return side if side in ("CE", "PE") else symbol[-2:] if symbol[-2:] in ("CE", "PE") else None


def _with_side(quote: dict, tradingsymbol) -> dict:
    """T-3111 (6 Nov 10:35:13: all 6 open legs "contract not found in the live option chain" for one pass after the ideas
    restart): chain_from_contract_quote files the leg under the quote's option_type. A quote without one made a chain the
    contract could not be found in, whatever the book said; the side comes from the tradingsymbol then."""
    side = _leg_side(quote.get("option_type"), tradingsymbol)
    return quote if side == quote.get("option_type") else {**quote, "option_type": side}


def _watch_subject(subject: str, answer, built: dict, now: datetime, **meta) -> dict:
    """T-1335: one liquidity-watch input (alerts.facts.liquidity_watch): the judged quote and whether its read is fresh."""
    from ideas.ideas import liquidity
    fresh, why, age = liquidity.read_state(answer, now)
    return {"subject": subject, "quote": built, "fresh": fresh, "why": why, "age_s": age, **meta}


async def _exit_values(state: dict, quotes, now: datetime, watch: bool = False) -> None:
    """T-976: ``exit_value`` (liquidity.exit_value) on every open option row, plus that quote's exit facts. ONE batched
    read (the option gate's own path: engine WebSocket first, then one Insight request, shared TTL cache) for the open
    legs AND the pending cards' contracts, so the annotation that follows finds the cards in the cache and this read
    still sends one request. Never raises: a failed read gives every row its labelled LTP fallback with the reason.

    T-1267: the GET passes the no-wait read (liquidity.read_without_waiting): a quote served from the cache says so in
    ``exit_value.quote_read`` (WEBSOCKET | CACHE | STALE_CACHE, cache age) and an expired one is ``stale``; its age
    from the exchange timestamp (``age_s``) and the LTP fallback past the limit are unchanged (never shown as live).

    T-1335 (owner 22 Oct 13:45: "kept under check and watch for liquidity"): the legs are judged with risk.yaml
    option_quality (was {}), and ``state["liquidity_watch"]`` lists every open option leg and pending option card judged
    from the SAME answers (no other quote request), for the worker pass's liquidity alerts. ``watch`` (the worker pass)
    also reads the cards when no leg is open: the annotation that follows then finds them in the cache."""
    from ideas.ideas import liquidity
    from ideas.ideas import quote_rules
    rows = [r for r in state.get("active") or [] if _option_leg(r)]
    cards = [(item, (item.get("payload") or {}).get("contract")) for item in state.get("pending") or []]
    cards = [(item, c) for item, c in cards if isinstance(c, dict) and c.get("tradingsymbol")
             and (item.get("payload") or {}).get("idea_id")]
    state["liquidity_watch"] = []
    if not rows and not (watch and cards):
        return
    contracts = [{"tradingsymbol": str(r["tradingsymbol"]).upper(), "instrument_token": r.get("instrument_token"),
                  "lot_size": r.get("lot_size"), "strike": r.get("strike"),
                  "option_type": _leg_side(r.get("option_type"), r["tradingsymbol"])} for r in rows]
    contracts += [c for _, c in cards]
    try:
        answers = await quotes(contracts)
        failed = None
    except Exception as exc:  # noqa: BLE001 - every row then says why (labelled LTP fallback)
        answers, failed = {}, f"option quote read failed ({type(exc).__name__})"
    limits = option_quality()
    from ideas.alerts import config as alert_config, facts as alert_facts
    hard_factor = float((alert_config.load().get("liquidity") or {}).get("hard_spread_factor") or 1.0)
    missing = failed or "no live quote came back for this contract in this read"
    for row in rows:
        answer = (answers or {}).get(str(row["tradingsymbol"]).upper())
        if answer is None:
            answer = (None, missing)
        row["exit_value"] = liquidity.exit_value(row, answer, now)
        quote = answer[0] if isinstance(answer, tuple) and isinstance(answer[0], dict) else None
        read = quote.get("cache_read") if quote else None
        if isinstance(read, dict) and isinstance(row["exit_value"], dict):
            row["exit_value"]["quote_read"] = read
            row["exit_value"]["stale"] = read.get("read") == "STALE_CACHE"
        built = liquidity.build_quote(liquidity.chain_from_contract_quote(_with_side(quote, row["tradingsymbol"]),
                                                                          row.get("underlying") or "")
                                      if quote else None,
                                      {"tradingsymbol": row["tradingsymbol"], "lot_size": row.get("lot_size")},
                                      limits, now)
        if quote is None:
            built["reasons"] = [answer[1] if isinstance(answer, tuple) and answer[1] else "no live quote"]
            built["facts"] = quote_rules.quote_facts(built)
        row["exit_liquidity"] = {"facts": built["facts"], "as_of": built.get("as_of"), "source": built.get("source"),
                                 "verdict": built.get("verdict")}
        row["exit_read"] = alert_facts.exit_read(built if quote else None, hard_factor)   # T-3201: a field of the position's state line
        key = str(row.get("position_id") or row.get("key") or "")
        if key:
            state["liquidity_watch"].append(_watch_subject(
                f"pos:{key}", answer, built, now, position_id=key, tradingsymbol=row.get("tradingsymbol"),
                symbol=row.get("underlying"), title=row.get("name"), category="PERSONAL_TRADE"))
    for item, contract in cards:
        answer = (answers or {}).get(str(contract["tradingsymbol"]).upper()) or (None, missing)
        quote = answer[0] if isinstance(answer, tuple) and isinstance(answer[0], dict) else None
        pay = item.get("payload") or {}
        built = liquidity.build_quote(liquidity.chain_from_contract_quote(quote, pay.get("symbol") or "")
                                      if quote else None, contract, limits, now)
        state["liquidity_watch"].append(_watch_subject(
            f"idea:{pay['idea_id']}", answer, built, now, idea_id=pay["idea_id"],
            tradingsymbol=contract.get("tradingsymbol"), symbol=pay.get("symbol") or item.get("symbol"),
            title=item.get("title"), category=item.get("category")))


def record_shown_cards(store, state: dict, cfg: dict, now: datetime) -> int:
    """T-1345: the alert journal (idea_alert_snapshots, ideas/journal.record_first_shown) for every entry card of the
    queue: the first worker pass that sees a pending entry card (within early_exit.yaml worker_interval_seconds of core
    putting it up; the Desk shows the same queue) records when, the idea's price and the live quote this pass judged
    for the card's contract (the liquidity watch's build_quote with risk.yaml option_quality, the option gate's own
    rule). First write wins, so each alert is written once. Root cause: T-494 added the writer, documented as "called
    once per annotated pending entry card", but no production code ever called it, and T-442 (17 Oct) later made every
    GET read-only, so the inbox read it was meant for cannot write. Recording only: nothing reads it to decide. Returns
    rows written; never raises into the pass."""
    from ideas.ideas import journal
    quotes = {s["idea_id"]: s["quote"] for s in state.get("liquidity_watch") or []
              if str(s.get("subject") or "").startswith("idea:") and s.get("idea_id")}
    notices = monitor_cards._notice_events()
    written = 0
    for item in state.get("pending") or []:
        idea_id = (item.get("payload") or {}).get("idea_id")
        if not idea_id or monitor.queue_kind(item, cfg) != "entry" or monitor_cards._event_type(item) in notices:
            continue
        try:
            written += bool(journal.record_first_shown(store, {**item, "liquidity": quotes.get(idea_id)}, now))
        except Exception:  # noqa: BLE001 - recording only; retried on the next pass (first write wins)
            _log.warning("alert_snapshot_failed event_id=%s", item.get("event_id"), exc_info=True)
    return written


def _report_liquidity(store, subjects: list[dict] | None, now: datetime) -> None:
    """T-1335: the liquidity watch reported to the one alert service (worker pass only, never a GET)."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            alert_service.report_liquidity_in(conn, subjects or [], now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - retried on the next pass
        _log.warning("liquidity_watch_report_failed", exc_info=True)


async def build_monitor(store,tracker_url: str | None, catalogue: tuple, annotate: Callable[[list], Awaitable[None]],
                        segment: str | None = None, now: datetime | None = None,
                        persist_early_exit: bool = False, bookkeeping: bool | None = None,
                        quotes: Callable[[list], Awaitable[dict]] | None = None) -> dict:
    """GET /api/ideas/monitor body (§3).
    ``quotes`` (T-976): liquidity.prefetch_contract_quotes. With it every open option position carries ``exit_value``
    (the exit at the fresh best bid, LTP only as a labelled fallback); without it (tests) the rows are unchanged. T-1267:
    the browser GET passes the no-wait form (cache / WebSocket only, one background refresh); the worker pass passes the
    waiting form, so it refreshes the cache the GET reads. Timed as build.exit_values.
    ``persist_early_exit`` is True only for the server-side early-exit worker (early_exit.run_once, every
    worker_interval_seconds): that pass alone writes, running the lapse sweep, link lapses, auto-link and link closing
    first and filing early-exit warnings. T-442: the browser GET (False) never writes anything; it shows due lapses of
    queue items and waiting links as the sweep would store them (project_lapses / project_link_lapses) and leaves
    auto-link and link closing to that worker pass. ``bookkeeping`` (default: ``persist_early_exit``) runs those
    bookkeeping writes without filing early-exit warnings (tests of the link mechanics).

    T-262: every synchronous part (config read, SQLite reads and writes, early-exit evaluation, the version hash) runs
    in a worker thread, in the same order as before; only the Tracker read and ``annotate`` (both async) run on the
    event loop. The loop is never held for the whole read, so /health and other requests answer while it runs.

    T-1501 / T-1148: a GET build (no writes) annotates inside liquidity.build_read, so its card quote read takes the
    engine stream and the cache and starts at most one background REST batch; it never waits for Insight (23 Oct:
    522 of 755 slow builds spent the full 0.8 s cap there). The worker pass still makes the waiting read."""
    rows, loaded_at = catalogue if catalogue else (None, None)
    writes = persist_early_exit if bookkeeping is None else bookkeeping
    # T-262: the Tracker read (0.2-0.4 s live) runs while the lapse sweep runs in its thread; the sweep never uses the
    # positions, so the order of the bookkeeping is unchanged. The timeout comes from the same config, read first.
    # T-866: each step is timed (stage_timing; a no-op unless the caller started a build's stage dict)
    cfg = await asyncio.to_thread(stage_timing.timed, "build.config", monitor.load_monitoring)

    positions_read: dict | None = None

    async def tracker():
        nonlocal positions_read
        t = stage_timing.clock()
        try:
            if writes:   # the worker pass: links, alerts and the monitoring alert always wait for a fresh read
                return await monitor.tracker_positions(tracker_url, cfg["tracker_timeout_seconds"])
            # T-2263: a GET build joins an identical Tracker read in flight; T-4077: and never waits for a slow one
            with monitor.shared_tracker_read():
                body, reason, positions_read = await monitor.tracker_positions_no_wait(
                    tracker_url, cfg["tracker_timeout_seconds"])
                return body, reason
        finally:
            stage_timing.lap("build.tracker", t)
    (cfg, now), (body, tracker_reason) = await asyncio.gather(
        asyncio.to_thread(stage_timing.timed, "build.prepare", _monitor_prepare, store, now, rows, cfg,
                          writes), tracker())
    state = await asyncio.to_thread(stage_timing.timed, "build.read", monitor_positions._monitor_read, store, cfg, now, rows, body,
                                    persist_early_exit, writes)
    if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1187: the worker pass only, never a GET
        await asyncio.to_thread(report_monitoring, store, state, tracker_reason, now)
    if quotes is not None:
        t = stage_timing.clock()
        try:
            await _exit_values(state, quotes, now, watch=writes)
        finally:
            stage_timing.lap("build.exit_values", t)   # T-1267: the stage the 21 Oct log could not name
        if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1335: the worker pass only, never a GET
            await asyncio.to_thread(stage_timing.timed, "build.liquidity_watch", _report_liquidity, store,
                                    state.get("liquidity_watch"), now)
    if writes and getattr(store, "mode", "LIVE") == "LIVE":   # T-1345: the worker pass only, never a GET (T-442)
        await asyncio.to_thread(stage_timing.timed, "build.alert_snapshots", record_shown_cards, store, state, cfg, now)
    state["writes"] = writes   # T-2111: only the worker pass reports a TAKE transition to the alert service
    if writes:
        await annotate(state["pending"])
        state["held_quotes"] = await held_display_quotes(store, cfg, now)
    else:   # T-1501 / T-1148: a Desk build's card quotes come from the stream and the cache, never a REST wait
        from ideas.ideas import liquidity
        with liquidity.build_read():
            await annotate(state["pending"])
            state["held_quotes"] = await held_display_quotes(store, cfg, now)
    if positions_read is not None:   # T-4077: the positions shown are the last good read, labelled with its time
        state["active_read"] = positions_read
    return await asyncio.to_thread(stage_timing.timed, "build.finish", monitor_cards._monitor_finish, store, cfg, now, rows, loaded_at,
                                   segment, tracker_reason, state)


def _monitor_prepare(store, now: datetime | None, rows, cfg: dict | None = None,
                     writes: bool = False) -> tuple[dict, datetime]:
    """Config, clock, then (the worker pass only, T-442) the lapse sweep and link lapses."""
    cfg = cfg or monitor.load_monitoring()
    now = now or monitor.clock()
    if writes:
        stage_timing.timed("build.prepare.sweep", monitor.sweep, store, now, rows, cfg)
        stage_timing.timed("build.prepare.lapse_waiting", monitor.lapse_waiting, store, now, cfg, rows)
        stage_timing.timed("build.prepare.alert_expiry", _expire_alerts, store, now)   # T-911
        if getattr(store, "mode", "LIVE") == "LIVE":   # T-2126: the watchdog's service incidents -> critical alerts
            from ideas.alerts import ops_facts
            stage_timing.timed("build.prepare.service_alerts", ops_facts.report_from_watchdog, store, now)
    return cfg, now


def _expire_alerts(store, now: datetime) -> int:
    """T-911: open alerts past their TTL become history (the one alert service; worker pass only, never a GET)."""
    from ideas.alerts import service as alert_service
    try:
        with store.connect() as conn:
            return alert_service.expire_due(conn, now)
    except Exception:  # noqa: BLE001 - expiry is bookkeeping: the read side already treats a due alert as expired
        _log.warning("alert_expiry_failed", exc_info=True)
        return 0


def monitoring_causes(store, state: dict, tracker_reason: str | None) -> list[str]:
    """T-1187: why this pass could not watch approved trades (or, T-3111, could not read its rules). POSITIONS_UNREADABLE: the Tracker read failed while an
    approved idea is waiting or bought; APPROVED_DATA_STALE: every bought approved idea's price is stale (a single stale
    position is QUOTE_STALE, its own Desk check); READY_ALERT_NOT_SENT (review A F-19): a confirmed alert was not sent
    on SEND_FAILED_PASSES worker passes in a row; OPTION_LANE_FAILED (review A F-12): the options alert lane failed on
    LANE_FAILED_CLOSES closes in a row; OPTION_LANE_STALLED: one lane run still going past option_lane.live.STALL_S."""
    causes = []
    # T-3111: rules that could not be read inside the last save (IdeaStore.last_save.rules_unreadable): it saved with those
    # rules off. Named here, so it is an alert until a save reads them again, never only a line nobody reads.
    causes += [f"RULES_UNREADABLE: {name}" for name in (getattr(store, "last_save", None) or {}).get("rules_unreadable") or []]
    if tracker_reason and store.links(states=("WAITING_ENTRY", "ENTERED")):
        causes.append("POSITIONS_UNREADABLE")
    approved = [r for r in state.get("active") or [] if r.get("link") and not r.get("closing")]
    if approved and all(r.get("quote_stale") for r in approved):
        causes.append("APPROVED_DATA_STALE")
    if int(getattr(store, "ready_send_failures", 0) or 0) >= monitor_settings.SEND_FAILED_PASSES:   # review A F-19
        causes.append(monitor_settings.READY_SEND_CAUSE)
    if int(getattr(store, "option_lane_failed_closes", 0) or 0) >= monitor_settings.LANE_FAILED_CLOSES:   # review A F-12
        causes.append(monitor_settings.LANE_FAILED_CAUSE)
    if getattr(store, "option_lane_stalled", False) is True:   # review A F-12
        causes.append(monitor_settings.LANE_STALLED_CAUSE)
    return causes


def report_monitoring(store, state: dict | None, tracker_reason: str | None, now: datetime,
                      causes: list[str] | None = None) -> None:
    """T-1187: report this pass's monitoring health (``causes`` given, else read from the pass) to the one alert
    service. Never raises into the monitor build or the worker loop."""
    from ideas.alerts import service as alert_service
    try:
        causes = monitoring_causes(store, state or {}, tracker_reason) if causes is None else causes
        with store.connect() as conn:
            if alert_service.has_tables(conn):
                alert_service.report_monitoring_in(conn, causes, now, getattr(store, "change_bus", None))
    except Exception:  # noqa: BLE001 - retried on the next pass
        _log.warning("monitoring_report_failed", exc_info=True)


async def held_display_quotes(store, cfg: dict, now: datetime) -> dict[str, dict]:
    """T-2112 / T-1314 (redo of T-1972, reverted 29 Oct): {event_id: quote_display} for the held lane's option cards
    (Watch only in Ideas), from the SAME function the watch / notice cards use (liquidity.attach_display_quotes: one
    no-wait read of the stream and the cache, LIVE / STALE / LAST_TRADE with bid, ask and age, UNAVAILABLE with the
    reason; off-market MARKET_CLOSED with the last premium and its time, nothing fetched). Root cause of "no live quote"
    on every held card: the lane was read in _monitor_finish after the cards were quoted, so no held card ever reached a
    quote read. This reads the held rows with held_rows into its OWN copies and returns only the quote blocks;
    _monitor_finish still reads the lane itself and joins them by event id, so the quote step can never add, drop or
    move a lane row (T-1972 changed which rows the lane read and the Desk lanes emptied live). Display only (no gate,
    approval, alert or journal reads quote_display); bounded by HELD_QUOTE_BUDGET_S; never raises. Timed as
    build.held_quotes."""
    from ideas.ideas import liquidity
    t = stage_timing.clock()
    rows: list[dict] = []
    try:
        rows = await asyncio.to_thread(monitor_cards.held_rows, store, cfg, now)
        if not rows:
            return {}
        await asyncio.wait_for(liquidity.attach_display_quotes(rows, {HELD_BACKTEST}, now), monitor_settings.HELD_QUOTE_BUDGET_S)
    except asyncio.TimeoutError:
        why = f"the quote read did not answer within {monitor_settings.HELD_QUOTE_BUDGET_S:g} s on this refresh"
        for item in rows:
            if not isinstance(item.get("quote_display"), dict) and liquidity._display_contract(item, liquidity.market_closed(now)) is not None:
                item["quote_display"] = liquidity.display_quote((None, why), now)
    except Exception:  # noqa: BLE001 - display only: the held cards then show no premium, the lanes are unchanged
        _log.warning("held_display_quotes_failed", exc_info=True)
    finally:
        stage_timing.lap("build.held_quotes", t)
    return {i["event_id"]: i["quote_display"] for i in rows if isinstance(i.get("quote_display"), dict)}
