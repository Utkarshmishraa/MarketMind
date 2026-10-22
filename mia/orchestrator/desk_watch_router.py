"""GET /api/orchestrator/desk/watch (user 9 Oct 2026): the stable NIFTY bias, the staged rule's contract with the Market
Insight cross-check and the truth checks, and the morning watchlist. READ-ONLY; logic in orchestrator/desk_watch.py.

Reads only what the Orchestrator already has: stored decisions (the NIFTY context per cycle), the idea store, the Kite
instrument list in memory (WatchMarket.snapshot, no Kite call), Insight on loopback (:8004, Kite-derived), the signal
engine's indicators on loopback and the existing 1R budget. It never approves, orders, alerts or changes anything.
"""
from __future__ import annotations

import asyncio
import logging
import time as _time
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter

import market_schedule

from orchestrator import desk_watch as dw

log = logging.getLogger(__name__)
HISTORY_TAIL = 12          # newest decisions merged on each read once the day is loaded
BUDGET_TTL_S = 60.0


class _History:
    """Today's NIFTY context readings (one per 5-minute bucket). The first read of a day loads the day once; later
    reads merge only the newest few decisions (cheap)."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.contexts: dict[str, dict] = {}

    def update(self, repo, today: date) -> list[dict]:
        if self.day != today:
            self.day, self.contexts = today, {}
            loader = getattr(repo, "decisions_for_date", None)
            rows = loader(today.isoformat()) if callable(loader) else []
            self._merge(rows)
        tail = getattr(repo, "decision_history", None)
        if callable(tail):
            self._merge(tail(HISTORY_TAIL, 0))
        else:
            latest = repo.latest_decision() if hasattr(repo, "latest_decision") else None
            self._merge([latest] if latest else [])
        return list(self.contexts.values())

    def _merge(self, rows) -> None:
        for d in rows or []:
            ctx = (d or {}).get("nifty_context") if isinstance(d, dict) else None
            if isinstance(ctx, dict) and ctx.get("as_of"):
                self.contexts[str(ctx["as_of"])] = ctx


def _contracts_from(rows: list[dict] | None):
    from orchestrator.ideas.options import Contract
    out = defaultdict(list)
    for r in rows or []:
        if r.get("exchange") != "NFO":
            continue
        try:
            out[r["underlying"]].append(Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                                 date.fromisoformat(str(r["expiry"])[:10]), r["strike"],
                                                 r["option_type"], r["lot_size"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def build_router(repo, idea_store, settings, ideas_service=None, market_context_service=None) -> APIRouter:
    api = APIRouter()
    history = _History()
    budget_cache: dict[str, Any] = {"at": 0.0, "value": (None, "1R not loaded")}
    if market_context_service is None:
        from orchestrator.market_context import shared   # T-966: the one process-wide cache (plan, card, watch)
        market_context_service = shared()

    async def one_r() -> tuple[float | None, str | None]:
        if _time.monotonic() - budget_cache["at"] < BUDGET_TTL_S:
            return budget_cache["value"]
        try:
            from orchestrator import risk_budget_router as rbr
            _, budget = await rbr.current_budget()
            value = budget.get("one_r")
            reason = None if value else ((budget.get("unavailable") or {}).get("one_r") or "1R unavailable")
            budget_cache["value"] = (value, reason)
        except Exception as exc:  # noqa: BLE001 - display only
            budget_cache["value"] = (None, f"1R unavailable ({type(exc).__name__})")
        budget_cache["at"] = _time.monotonic()
        return budget_cache["value"]

    async def quote(contract: dict, symbol: str = "NIFTY") -> dict:
        # T-790: the chain alone left every stock-option card at 'Insight chain not reachable' (Insight builds index
        # chains only). option_quote uses the chain when it has the contract, else the batched single-contract quote
        # that the caller prefetched; option_quote never raises.
        from orchestrator.ideas import liquidity
        return await liquidity.option_quote(symbol, contract, {})

    @api.get("/api/orchestrator/desk/watch")
    async def desk_watch() -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        today = now.astimezone(dw.IST).date()
        cfg = await asyncio.to_thread(dw.load_config)
        fresh_s = float(getattr(settings, "freshness_seconds", 60))
        out: dict[str, Any] = {"as_of": now.isoformat(), "information_only": True, "entry_alerts": False,
                               "note": "Read-only desk context: nothing here approves, orders or raises an alert."}
        # 1. bias
        try:
            contexts = await asyncio.to_thread(history.update, repo, today)
        except Exception as exc:  # noqa: BLE001
            log.warning("desk_watch_history_failed error=%s", type(exc).__name__)
            contexts = []
        bar = cfg.get("bar_minutes", 5) if cfg.get("valid") else 5
        readings = dw.bucket_readings(contexts, bar, today)
        bias = dw.bias_block(readings, cfg, now, fresh_s)
        out["bias"] = bias
        params = staged = {}
        quote_stale = 120.0
        try:
            from orchestrator.ideas.params import load_params
            params = await asyncio.to_thread(load_params)
            staged = params.get("staged") or {}
            quote_stale = float(((params.get("monitoring") or {}).get("quote_stale_seconds")) or 120)
        except Exception as exc:  # noqa: BLE001
            log.warning("desk_watch_params_failed error=%s", type(exc).__name__)
        # Insight (Kite-derived) NIFTY context, also the live spot when fresh
        try:
            insight = await market_context_service.get("NIFTY")
        except Exception:  # noqa: BLE001
            insight = {"available": False, "reason": "INSIGHT_UNREACHABLE"}
        last = readings[-1] if readings else None
        spot_val, spot_age, spot_src = None, None, None
        if isinstance(insight, dict) and insight.get("available") and insight.get("live") and not insight.get("stale") \
                and dw._real(insight.get("spot")):
            spot_val, spot_age, spot_src = float(insight["spot"]), insight.get("age_seconds"), "Insight (Kite-derived)"
        elif last is not None and last.close is not None:
            spot_val, spot_age = last.close, (now - last.as_of).total_seconds()
            spot_src = "NIFTY context (last closed 5-minute bar)"
        # 2. the rule's contract (only for a shown side)
        out["rule_contract"] = {"available": False, "label": dw.RULE_LABEL,
                                "reason": "no contract while the bias is 'no clear side'"}
        side = bias.get("side") if bias.get("state") == "OK" else None
        if side in (dw.CALLS, dw.PUTS):
            out["rule_contract"] = await _rule_contract(side, bias, readings, cfg, staged, today, now, spot_val,
                                                        spot_age, spot_src, fresh_s, quote_stale, insight)
        elif bias.get("state") != "OK":
            out["rule_contract"]["reason"] = f"no contract: the bias is {bias.get('state', 'UNAVAILABLE').lower()}"
        # 3. morning watchlist
        out["watchlist"] = await _watchlist(cfg, staged, now, today, quote_stale, spot_val, spot_age, spot_src)
        # 4. T-540: why there is no index idea today (the staged rule's own levels; read-only)
        out["index_why_none"] = await _index_why_none(staged, now, today)
        # 5. T-1220: options to watch (waiting / triggered today / ended), from the idea store only
        out["tracking"] = await _tracking(now, today)
        return out

    async def _tracking(now, today) -> dict:
        if idea_store is None:
            return {"title": "Options to watch", "rows": [], "available": False, "reason": "idea store not attached"}
        try:
            ideas = await asyncio.to_thread(idea_store.ideas, None, 200, today.isoformat(), False, 0, "full")
        except Exception as exc:  # noqa: BLE001 - unknown: say so, never an empty "nothing tracked"
            log.warning("desk_watch_tracking_failed error=%s", type(exc).__name__)
            return {"title": "Options to watch", "rows": [], "available": False, "reason": "today's ideas could not be read"}
        return {**dw.tracking_list(ideas, now, today), "available": True}

    async def _index_why_none(staged, now, today) -> dict:
        try:
            ideas = await asyncio.to_thread(idea_store.ideas, None, 1000, today.isoformat(), False, 0, "none")                 if idea_store is not None else []
        except Exception as exc:  # noqa: BLE001 - unknown ideas: say nothing rather than a wrong "no idea" line
            log.warning("desk_watch_index_ideas_failed error=%s", type(exc).__name__)
            return {"state": dw.UNAVAILABLE, "text": None, "reason": "today's ideas could not be read"}
        from orchestrator.ideas.index_targets import index_targets
        gap = str((staged or {}).get("gap_level") or "prev_day")
        results = []
        for target in index_targets(staged)[0]:   # T-591: every staged index target (NIFTY 50, BANKNIFTY)
            names = {target.root, "NIFTY 50"} if target.root == "NIFTY" else {target.root}
            n = sum(1 for i in ideas if str(i.get("symbol") or "").upper() in names and i.get("status") != "WITHDRAWN")
            prev, bars = None, []
            if ideas_service is not None:
                start = market_schedule.fetch_start(today)      # T-492: session open from the schedule
                try:   # the daily-bar read behind _prev_context is SQLite: off the event loop (T-530)
                    prev = await asyncio.to_thread(ideas_service._prev_context, target.symbol, today)
                    bars = ideas_service.cache.bars(target.token, "1m", start)
                except Exception as exc:  # noqa: BLE001
                    log.warning("desk_watch_index_levels_failed symbol=%s error=%s", target.root, type(exc).__name__)
            results.append(dw.index_why_none(prev, bars, now, gap, n, symbol=target.root))
        return dw.combine_index_why_none(results)

    async def _rule_contract(side, bias, readings, cfg, staged, today, now, spot_val, spot_age, spot_src, fresh_s,
                             quote_stale, insight) -> dict:
        from orchestrator.contract_validity import contract_check
        from orchestrator.ideas.simulate import contract_payload
        from orchestrator.ideas.staged import choose_staged_contract, staged_levels
        base = {"available": False, "label": dw.RULE_LABEL, "side": side, "option_type": dw.SIDE_OPTION[side]}
        if not staged:
            return {**base, "reason": "ideas.yaml staged block unreadable"}
        rows, loaded_at = (None, None)
        wm = getattr(ideas_service, "watch_market", None)
        if wm is not None and hasattr(wm, "snapshot"):
            rows, loaded_at = wm.snapshot()
        contracts = _contracts_from(rows).get("NIFTY", [])
        if not contracts:
            return {**base, "reason": "today's Kite instrument list is not loaded in the Orchestrator: no contract "
                                      "is named (not verified)"}
        prev = None
        try:
            prev = ideas_service._prev_context("NIFTY 50", today) if ideas_service is not None else None
        except Exception:  # noqa: BLE001
            prev = None
        atr = getattr(prev, "atr", None)
        opt = dw.SIDE_OPTION[side]
        since = datetime.fromisoformat(bias["since"]) if bias.get("since") else None
        pick = lambda close: choose_staged_contract(contracts, close, opt, today, atr or 0.0, staged, True)  # noqa: E731
        chosen = dw.contract_with_hysteresis(readings, since, pick, cfg["contract_confirm_bars"])
        if chosen is None:
            return {**base, "reason": f"the staged chooser named no {opt} contract (no 100-point strike / expiry with "
                                      f">= {staged.get('index_min_sessions_to_expiry')} trading sessions)"}
        payload = contract_payload(chosen)
        kind = dw.expiry_kind(chosen.expiry, (c.expiry for c in contracts))
        listed = contract_check(payload, rows, today)
        q = await quote(payload)
        truth = dw.truth_checks(contract=payload, listed=listed, today=today,
                                min_days=int(staged["index_min_sessions_to_expiry"]), quote=q,  # T-597 (sessions <= days)
                                quote_stale_seconds=quote_stale, spot_age_seconds=spot_age,
                                spot_limit_seconds=fresh_s, now=now)
        out = {**base, "available": True, "contract": payload, "expiry_kind": kind,
               "text": f"Rule's contract: {chosen.label} ({kind})", "lot_size": chosen.lot_size,
               "instrument_list_loaded_at": loaded_at, "truth": truth,
               "premium": {"ltp": q.get("ltp"), "bid": q.get("bid"), "ask": q.get("ask"), "as_of": q.get("as_of"),
                           "age_seconds": truth.get("quote_age_seconds"), "source": q.get("source"),
                           "verified": truth["verified"]},
               "spot": {"value": spot_val, "age_seconds": spot_age, "source": spot_src},
               "rule": f"staged.strike_rule {staged.get('strike_rule')} (index: nearest 100-strike on the in-the-money "
                       f"side), index_min_sessions_to_expiry {staged.get('index_min_sessions_to_expiry')} trading sessions"}
        stop = None
        if truth["verified"] and atr:
            try:
                levels = staged_levels(float(q["ltp"]), float(spot_val), chosen, now, float(atr), staged)
                stop = levels[0] if levels else None
            except Exception:  # noqa: BLE001
                stop = None
        r_val, r_reason = (await one_r()) if truth["verified"] else (None, None)
        out["risk"] = dw.risk_block(truth["verified"], q.get("ltp") if truth["verified"] else None, stop,
                                    chosen.lot_size, r_val, r_reason)
        if not truth["verified"]:
            out["not_verified"] = f"not verified: {truth['reason']}"
        try:
            from orchestrator.market_context import load_config as mc_cfg
            near = (mc_cfg().get("walls") or {}).get("near_wall_pct")
        except Exception:  # noqa: BLE001
            near = None
        out["insight"] = dw.insight_checks(side, insight if isinstance(insight, dict) else None, chosen.strike, near)
        return out

    async def _watchlist(cfg, staged, now, today, quote_stale, spot_val, spot_age, spot_src) -> dict:
        base = {"title": "Morning watchlist", "rows": [], "window": None}
        if not cfg.get("valid") or not staged:
            return {**base, "available": False, "reason": cfg.get("reason") or "ideas.yaml staged block unreadable"}
        ist = now.astimezone(dw.IST)
        show_from = dw._at(today, cfg["show_from"])
        until = dw._at(today, staged["idea_expiry"])
        base["window"] = {"show_from": cfg["show_from"], "until": staged["idea_expiry"], "earliest": staged["earliest"],
                          "latest_watch": staged["latest_watch"], "idea_expiry": staged["idea_expiry"],
                          "source": "config/ideas.yaml staged (earliest, latest_watch, idea_expiry)"}
        if not (show_from <= ist < until):
            return {**base, "available": True, "shown": False, "reason": f"shown {cfg['show_from']}–{staged['idea_expiry']} IST"}
        if ist < dw._at(today, staged["earliest"]):
            base["title"] = "Morning watchlist"
        else:
            base["title"] = "Watchlist"
        ideas: list[dict] = []
        plan = None
        if idea_store is not None:
            try:
                ideas = await asyncio.to_thread(idea_store.ideas, None, 200, today.isoformat(), False, 0, "full")
            except Exception as exc:  # noqa: BLE001
                log.warning("desk_watch_ideas_failed error=%s", type(exc).__name__)
            try:
                item = await asyncio.to_thread(idea_store.inbox.get, f"INDEX_PLAN:NIFTY:{today}")
                plan = (item or {}).get("payload") if isinstance(item, dict) else None
            except Exception:  # noqa: BLE001
                plan = None
        live = [i for i in ideas if i.get("family") in dw.STAGED_FAMILIES and i.get("status") in dw.WATCH_STATUSES]
        prices: dict[str, dict] = {}
        from orchestrator.ideas import liquidity
        await liquidity.prefetch_contract_quotes(   # T-790: ONE batched Insight request for every card's contract
            [i.get("contract") for i in live[: cfg["max_rows"]] if isinstance(i.get("contract"), dict)])   # T-808: WS first
        for idea in live[: cfg["max_rows"]]:
            c = idea.get("contract") or {}
            # T-525 (user 9 Oct 11:20: "pricing of contracts are coming wrong"): every card with a contract gets the
            # contract's own premium quote AND the underlying price, so the card never shows the underlying number as if
            # it were the contract's price.
            if c.get("tradingsymbol") and f"opt:{c['tradingsymbol']}" not in prices:
                q = await quote(c, str(idea.get("symbol") or "NIFTY").upper())
                at = dw._parse(q.get("as_of"))
                prices[f"opt:{c['tradingsymbol']}"] = (
                    {"value": q.get("ltp"), "as_of": q.get("as_of"), "age_seconds": (now - at).total_seconds() if at else None,
                     "source": q.get("source")} if dw._real(q.get("ltp")) else
                    {"value": None, "reason": "; ".join(q.get("reasons") or ["no live quote"])})
            if idea.get("symbol"):
                sym = str(idea["symbol"]).upper()
                key = f"und:{idea['symbol']}"
                if key in prices:
                    continue
                if sym == "NIFTY" and spot_val is not None:
                    prices[key] = {"value": spot_val, "age_seconds": spot_age, "source": spot_src}
                    continue
                from orchestrator.ideas import card_risk
                ind = await card_risk.indicators(sym)
                at = dw._parse((ind or {}).get("as_of"))
                prices[key] = ({"value": ind["ltp"], "as_of": ind.get("as_of"),
                                "age_seconds": (now - at).total_seconds() if at else None, "source": "signal engine"}
                               if ind and dw._real(ind.get("ltp")) else
                               {"value": None, "reason": "no live price from the signal engine"})
        nifty = {"value": spot_val, "age_seconds": spot_age, "source": spot_src} if spot_val is not None else \
            {"value": None, "reason": "NIFTY spot unavailable"}
        rows = dw.watch_rows(live, prices, now, staged, cfg["max_rows"], quote_stale, plan=plan, nifty_spot=nifty)
        empty = None if rows else (f"No staged watchlist rows yet today. The staged engine posts WATCHLIST from "
                                   f"{staged['earliest']} after a {staged.get('watch_hold_minutes')}-minute hold beyond "
                                   f"the previous-day level; the NIFTY index plan posts at 09:30.")
        return {**base, "available": True, "shown": True, "rows": rows, "empty": empty, "quote_stale_seconds": quote_stale}

    return api
