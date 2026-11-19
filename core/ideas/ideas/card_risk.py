"""T-400 risk facts for a pending entry card: stop against volatility (T-400.6), option time facts (T-400.7) and
correlated / opposite positions (T-400.8). Information only (D-006): nothing here gates, approves or sizes an order.

Inputs, all read-only: the signal engine's `/indicators/{symbol}` over loopback (underlying LTP and ATR(14) per
intraday timeframe), the Orchestrator's own stored Kite daily bars (daily ATR and closes for the correlation) and the
user's open legs from the Trade Tracker. Every unknown is UNAVAILABLE with a reason; nothing is invented.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import time
from datetime import date, datetime
from typing import Any

from ideas import exposure
from shared.contracts import option_facts
from shared.contracts.correlation import aligned_closes
from shared.contracts import stop_check
from ideas.ideas import event_check

log = logging.getLogger(__name__)

# T-1964 / T-1893 (live 28 Oct in session: inbox 3.4 s, Desk monitor 1.8 s; review B: annotate.row.card_facts 0.64 s
# mean, max 11.9 s): every list read (each /monitor build, each /inbox read) fetched each underlying's signal-engine
# indicators over loopback and re-read its stored daily bars, and the read waited for both. They are now kept per
# underlying across list reads (technical windows, no trading value; the facts are information only, D-006):
# * indicators: fresh for INDICATORS_FRESH_SECONDS (the card-facts window); after it a list read is answered with the
#   last value (its own time goes out as stop_check.spot_as_of) while ONE background read refreshes it; only a value
#   older than INDICATORS_STALE_SECONDS (or none) is waited for; a failed read (None) is never kept;
# * the stored daily bars (daily ATR, closes) and the India VIX bars: per IST day, re-read after DAILY_REUSE_SECONDS
#   (they change with the evening refetch, not in session).
# The detail / approval read (use_cache False: ``shared["reuse"]`` not set) always reads fresh.
INDICATORS_FRESH_SECONDS = 15.0
INDICATORS_STALE_SECONDS = 120.0
DAILY_REUSE_SECONDS = 300.0
_REUSE_MAX = 1024
monotonic = time.monotonic      # tests replace it (a fixed clock)
_REUSED: dict[tuple, tuple[float, asyncio.Future]] = {}


def _keep(key: tuple, at: float, task: asyncio.Future) -> None:
    _REUSED[key] = (at, task)
    if len(_REUSED) > _REUSE_MAX:
        for old in sorted(_REUSED, key=lambda k: _REUSED[k][0])[:_REUSE_MAX // 2]:
            _REUSED.pop(old, None)


def _settled(task: asyncio.Future) -> bool:
    return task.done() and not task.cancelled() and task.exception() is None and task.result() is not None


async def _reused(shared: dict, key: tuple, fresh_s: float, stale_s: float, factory):
    """``factory()``'s value for ``key``, kept across list reads (see above). Concurrent readers share one read."""
    if not shared.get("reuse"):
        return await factory()
    loop = asyncio.get_running_loop()
    now = monotonic()
    hit = _REUSED.get(key)
    if hit is not None and hit[1].get_loop() is loop:
        at, task = hit
        if not task.done():
            return await asyncio.shield(task)
        if _settled(task) and now - at < stale_s:
            if now - at >= fresh_s and key not in _REFRESHING:   # served now, refreshed in the background
                refresh = _REFRESHING[key] = asyncio.ensure_future(factory())

                def landed(t: asyncio.Future, key=key, started=now, old=task) -> None:
                    _REFRESHING.pop(key, None)
                    if t.cancelled() or t.exception() is not None:
                        return
                    if t.result() is not None and (_REUSED.get(key) or (None, None))[1] is old:
                        _keep(key, started, t)
                refresh.add_done_callback(landed)
            return task.result()
    task = asyncio.ensure_future(factory())
    _keep(key, now, task)
    try:
        return await asyncio.shield(task)
    finally:
        if task.done() and not _settled(task) and (_REUSED.get(key) or (None, None))[1] is task:
            _REUSED.pop(key, None)   # unknown is an answer for this read only, never kept


_REFRESHING: dict[tuple, asyncio.Future] = {}   # key -> its one background refresh in flight
from shared.contracts.kite_names import index_daily_key   # T-905: IdeaStore daily-bar key of an index (one home)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) == float("inf"):
        return None
    return float(value)


async def indicators(symbol: str | None, timeout: float = 3.0) -> dict | None:
    """{ltp, as_of, atr: {tf: atr14}} from the signal engine (loopback only); None when unreachable."""
    if not symbol:
        return None
    base = (os.environ.get("SIGNAL_ENGINE_URL") or "http://127.0.0.1:8005").rstrip("/")
    from ideas.loopback_url import is_internal_service_url
    if not is_internal_service_url(base):      # exact loopback or approved Compose service origin
        return None
    from ideas import clock as clk
    from shared import collector_state
    if collector_state.resting(clk.now(), reader="ideas.card_risk"):
        return None   # T-3520: the collector rests for the night: unknown, nothing asked
    from ideas.loopback_url import service_client, within

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(timeout) as client:
            return await client.get(f"{base}/indicators/{symbol}")
    try:
        response = await within(call(), timeout)
        body = response.json() if response.status_code == 200 else None
    except Exception:  # noqa: BLE001 - unknown is an answer
        return None
    if not isinstance(body, dict):
        return None
    tfs = body.get("tf") if isinstance(body.get("tf"), dict) else {}
    price = body.get("price") if isinstance(body.get("price"), dict) else {}
    # T-791: during the engine's warm-up the price is the latest live tick; its own time gives the honest age.
    return {"ltp": _num(price.get("ltp")), "as_of": price.get("ltp_at") or body.get("as_of"),
            "atr": {tf: _num((v or {}).get("atr14")) for tf, v in tfs.items() if isinstance(v, dict)}}


def daily_series(service, underlying: str | None) -> tuple[float | None, list[tuple[date, float]]]:
    """(daily ATR of the last completed session, [(session, close)]) from the stored Kite daily bars."""
    if not underlying or service is None or getattr(service, "store", None) is None:
        return None, []
    try:
        from ideas.ideas.equity import daily_contexts
        key = index_daily_key(underlying) or underlying.upper()
        bars = service.store.daily_bars(key)
        ctxs = daily_contexts(underlying, bars) if bars else []
    except Exception as exc:  # noqa: BLE001
        log.warning("card_risk_daily_bars_failed error=%s", type(exc).__name__)
        return None, []
    atr = _num(ctxs[-1].atr) if ctxs else None
    return atr, [(b.session, b.close) for b in bars]


async def _daily(shared: dict, service, underlying: str | None, now: datetime):
    """daily_series of ``underlying`` (worker thread), kept per IST day across list reads (T-1964)."""
    return await _reused(shared, ("daily", underlying, now.date()), DAILY_REUSE_SECONDS, DAILY_REUSE_SECONDS,
                         lambda: asyncio.to_thread(daily_series, service, underlying))


async def _once(shared: dict, key: tuple, factory):
    """T-1297 (live 22 Oct: annotate.row.card_facts summed 13-26 s per Desk refresh with ~50 option cards): what is per
    underlying (signal-engine indicators, stored daily bars) or per build (India VIX bars) is read ONCE per list
    annotation and shared by every card, through ``shared["memo"]`` (one dict per annotate_gate call). Without a memo
    (a caller that passes none) the card reads it itself, as before. Read-only inputs: the facts are unchanged."""
    memo = shared.get("memo")
    if memo is None:
        return await factory()
    task = memo.get(key)
    if task is None:
        task = memo[key] = asyncio.ensure_future(factory())
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never "exception not retrieved"
    return await asyncio.shield(task)


# T-2422 (T-1964 rule 'a failed indicator read is never kept', with the kept inbox list of the 30 Oct read sweep): a
# list build that holds this context's list learns which underlyings' indicator reads failed, so the list answer built
# from them is not kept (the next read asks again). None outside such a build.
FAILED_INPUTS: contextvars.ContextVar[list | None] = contextvars.ContextVar("card_facts_failed_inputs", default=None)


async def card_facts(service, *, subject: dict, idea: dict | None, budget: dict, cfg: dict, og_cfg: dict | None,
                     day: dict | None, positions: list[dict] | None, positions_reason: str | None,
                     sizing: dict | None, now: datetime, shared: dict | None = None) -> dict:
    """{stop_check, time_facts, exposure, event_check} for one pending entry card. Never raises.
    T-927: ``shared`` ({"schedule", "events"}, read once per list annotation) replaces each card's own reads of the
    session schedule and the event files; a missing or None entry makes the card read it itself."""
    shared = shared or {}
    contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
    idea = idea or {}
    underlying = str(contract.get("underlying") or contract.get("name") or idea.get("symbol") or "").upper() or None
    out: dict[str, Any] = {}
    try:
        ind = await _once(shared, ("indicators", underlying), lambda: _reused(
            shared, ("indicators", underlying), INDICATORS_FRESH_SECONDS, INDICATORS_STALE_SECONDS,
            lambda: indicators(underlying)))
        if underlying and ind is None and (failed := FAILED_INPUTS.get()) is not None:
            failed.append(underlying)
        # T-564: the stored daily-bar read (SQLite) runs in a worker thread, never on the event loop
        atr_daily, closes = await _once(shared, ("daily", underlying), lambda: _daily(shared, service, underlying, now))
        tf = stop_check.setup_timeframe({**idea, **{k: v for k, v in subject.items() if k == "setup_timeframe"}}, cfg)
        invalidation = _num(idea.get("underlying_invalidation"))
        if invalidation is not None:
            spot = (ind or {}).get("ltp")
            out["stop_check"] = stop_check.check(
                path="UNDERLYING", distance=abs(spot - invalidation) if spot is not None else None,
                atr_setup=((ind or {}).get("atr") or {}).get(tf) if tf else None, timeframe=tf, atr_daily=atr_daily,
                intraday=True, underlying=underlying, now=now, cfg=cfg)
            out["stop_check"]["distance_basis"] = "current underlying LTP (signal engine) to the card's invalidation"
            out["stop_check"]["spot_as_of"] = (ind or {}).get("as_of")   # T-1964: the LTP's own time (a kept value)
        else:
            entry, stop = _num(subject.get("entry")), _num(subject.get("stop"))
            out["stop_check"] = stop_check.check(
                path="PREMIUM", distance=abs(entry - stop) if None not in (entry, stop) else None, atr_setup=None,
                timeframe=tf, cfg=cfg)
            if out["stop_check"]["reason"] and tf:
                out["stop_check"]["reason"] = f"ATR(14) of the contract's premium bars on {tf} is not available here"
        if str(subject.get("kind") or "").upper() == "OPTION" and og_cfg is not None:
            try:
                expiry = date.fromisoformat(str(contract.get("expiry"))[:10]) if contract.get("expiry") else None
            except ValueError:
                expiry = None
            out["time_facts"] = option_facts.time_facts(
                expiry=expiry, now=now, cfg=og_cfg, product=None, strike=_num(contract.get("strike")),
                side=str(contract.get("option_type") or "").upper() or None, spot=(ind or {}).get("ltp"),
                iv_pct=_num(contract.get("iv_pct")), premium=_num(subject.get("entry")),
                lot=_num(contract.get("lot_size")), one_r=budget.get("one_r"), schedule=shared.get("schedule"),
                horizon=option_facts.CARD_PLAN, underlying=underlying,
                tradingsymbol=contract.get("tradingsymbol"))   # T-3597: the index or the stock option expiry instant   # T-2348: the card's plan is flat by the plan exit
            out["time_facts"]["product_note"] = "product not known before the trade: the MIS square-off applies to MIS only"
        sessions = int(((cfg.get("exposure") or {}).get("correlation_sessions")) or 0)
        series = {}
        if underlying and closes:
            series[underlying] = closes
        for p in positions or []:
            u = str(p.get("underlying") or "").upper()
            if u and u not in series:
                _, s = await _once(shared, ("daily", u), lambda u=u: _daily(shared, service, u, now))
                if s:
                    series[u] = s
        risk_by_name = {leg.get("name"): -leg["pnl_at_stop"] if _num(leg.get("pnl_at_stop")) is not None and
                        leg["pnl_at_stop"] < 0 else (0.0 if _num(leg.get("pnl_at_stop")) is not None else None)
                        for leg in (day or {}).get("legs") or []}
        card = {"underlying": underlying, "kind": subject.get("kind"), "option_type": contract.get("option_type"),
                "side": subject.get("side") or "BUY"}
        out["exposure"] = exposure.evaluate(card, positions, positions_reason, closes=aligned_closes(series),
                                            sessions=sessions, one_r=budget.get("one_r"),
                                            card_loss_per_lot=(sizing or {}).get("planned_risk_per_lot"),
                                            open_risk_by_name=risk_by_name,
                                            same_bet_min_rho=_num((cfg.get("exposure") or {}).get("same_bet_min_rho")))
    except Exception as exc:  # noqa: BLE001 - display facts must never break the inbox
        log.warning("card_risk_facts_failed error=%s", type(exc).__name__)
        out.setdefault("stop_check", {"label": "UNAVAILABLE", "reason": f"not computed ({type(exc).__name__})"})
    # T-495: results / RBI / Budget in the card's window (annotation only, R-100). Its own reader, so a failure above
    # never hides it; an unreadable or stale source says "event data unavailable: <reason>", never "no event".
    try:
        expiry = date.fromisoformat(str(contract.get("expiry"))[:10]) if contract.get("expiry") else None
    except ValueError:
        expiry = None
    out["event_check"] = await asyncio.to_thread(
        event_check.for_card, underlying=underlying, kind=subject.get("kind"), expiry=expiry,
        horizon=idea.get("horizon"), now=now, shared=shared.get("events"))
    # T-495: India VIX level / 1-year percentile / 1-day change (context only, never a gate); own reader as above
    try:
        from ideas.ideas import vix_context as vc
        store = getattr(service, "store", None)
        bars = await _once(shared, ("vix",), lambda: _reused(
            shared, ("vix", now.date()), DAILY_REUSE_SECONDS, DAILY_REUSE_SECONDS,
            lambda: asyncio.to_thread(store.daily_bars, vc.DAILY_KEY))) \
            if store is not None else []
        out["vix"] = vc.vix_context(bars, now)
    except Exception as exc:  # noqa: BLE001 - display facts must never break the inbox
        log.warning("card_vix_failed error=%s", type(exc).__name__)
        out["vix"] = {"state": "UNAVAILABLE", "reason": f"India VIX not read ({type(exc).__name__})", "label": "context only"}
    return out
