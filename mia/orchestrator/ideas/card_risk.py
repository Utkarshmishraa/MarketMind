"""T-400 risk facts for a pending entry card: stop against volatility (T-400.6), option time facts (T-400.7) and
correlated / opposite positions (T-400.8). Information only (D-006): nothing here gates, approves or sizes an order.

Inputs, all read-only: the signal engine's `/indicators/{symbol}` over loopback (underlying LTP and ATR(14) per
intraday timeframe), the Orchestrator's own stored Kite daily bars (daily ATR and closes for the correlation) and the
user's open legs from the Trade Tracker. Every unknown is UNAVAILABLE with a reason; nothing is invented.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import date, datetime
from typing import Any

from orchestrator import exposure, option_guide, stop_check
from orchestrator.ideas import event_check

log = logging.getLogger(__name__)
from market_contracts.kite_names import index_daily_key   # T-905: IdeaStore daily-bar key of an index (one home)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) == float("inf"):
        return None
    return float(value)


async def indicators(symbol: str | None, timeout: float = 3.0) -> dict | None:
    """{ltp, as_of, atr: {tf: atr14}} from the signal engine (loopback only); None when unreachable."""
    if not symbol:
        return None
    base = (os.environ.get("SIGNAL_ENGINE_URL") or "http://127.0.0.1:8005").rstrip("/")
    from orchestrator.loopback_url import is_internal_service_url
    if not is_internal_service_url(base):      # exact loopback or approved Compose service origin
        return None
    from orchestrator.loopback_url import service_client, within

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
        from orchestrator.ideas.equity import daily_contexts
        key = index_daily_key(underlying) or underlying.upper()
        bars = service.store.daily_bars(key)
        ctxs = daily_contexts(underlying, bars) if bars else []
    except Exception as exc:  # noqa: BLE001
        log.warning("card_risk_daily_bars_failed error=%s", type(exc).__name__)
        return None, []
    atr = _num(ctxs[-1].atr) if ctxs else None
    return atr, [(b.session, b.close) for b in bars]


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


def aligned_closes(series: dict[str, list[tuple[date, float]]]) -> dict[str, list[float]]:
    """Closes of each underlying on the sessions they all share (oldest first)."""
    if not series:
        return {}
    common = set.intersection(*(set(d for d, _ in s) for s in series.values())) if series else set()
    return {k: [c for d, c in sorted(s) if d in common] for k, s in series.items()}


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
        ind = await _once(shared, ("indicators", underlying), lambda: indicators(underlying))
        # T-564: the stored daily-bar read (SQLite) runs in a worker thread, never on the event loop
        atr_daily, closes = await _once(shared, ("daily", underlying),
                                        lambda: asyncio.to_thread(daily_series, service, underlying))
        tf = stop_check.setup_timeframe({**idea, **{k: v for k, v in subject.items() if k == "setup_timeframe"}}, cfg)
        invalidation = _num(idea.get("underlying_invalidation"))
        if invalidation is not None:
            spot = (ind or {}).get("ltp")
            out["stop_check"] = stop_check.check(
                path="UNDERLYING", distance=abs(spot - invalidation) if spot is not None else None,
                atr_setup=((ind or {}).get("atr") or {}).get(tf) if tf else None, timeframe=tf, atr_daily=atr_daily,
                intraday=True, underlying=underlying, now=now, cfg=cfg)
            out["stop_check"]["distance_basis"] = "current underlying LTP (signal engine) to the card's invalidation"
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
            out["time_facts"] = option_guide.time_facts(
                expiry=expiry, now=now, cfg=og_cfg, product=None, strike=_num(contract.get("strike")),
                side=str(contract.get("option_type") or "").upper() or None, spot=(ind or {}).get("ltp"),
                iv_pct=_num(contract.get("iv_pct")), premium=_num(subject.get("entry")),
                lot=_num(contract.get("lot_size")), one_r=budget.get("one_r"), schedule=shared.get("schedule"))
            out["time_facts"]["product_note"] = "product not known before the trade: the MIS square-off applies to MIS only"
        sessions = int(((cfg.get("exposure") or {}).get("correlation_sessions")) or 0)
        series = {}
        if underlying and closes:
            series[underlying] = closes
        for p in positions or []:
            u = str(p.get("underlying") or "").upper()
            if u and u not in series:
                _, s = await _once(shared, ("daily", u), lambda u=u: asyncio.to_thread(daily_series, service, u))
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
                                            open_risk_by_name=risk_by_name)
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
        from orchestrator.ideas import vix_context as vc
        store = getattr(service, "store", None)
        bars = await _once(shared, ("vix",), lambda: asyncio.to_thread(store.daily_bars, vc.DAILY_KEY)) \
            if store is not None else []
        out["vix"] = vc.vix_context(bars, now)
    except Exception as exc:  # noqa: BLE001 - display facts must never break the inbox
        log.warning("card_vix_failed error=%s", type(exc).__name__)
        out["vix"] = {"state": "UNAVAILABLE", "reason": f"India VIX not read ({type(exc).__name__})", "label": "context only"}
    return out
