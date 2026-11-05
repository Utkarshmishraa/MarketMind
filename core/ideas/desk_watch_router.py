"""GET /api/ideas/desk/watch (user 9 Oct 2026): the stable NIFTY bias, the staged rule's contract with the Market
Insight cross-check and the truth checks, and why there is no index idea today. READ-ONLY; logic in
ideas/desk_watch.py. T-1348 (owner 22 Oct ~15:00): the morning watchlist and "Options to watch" blocks are gone
(their contracts are the Desk's Ideas cards); the Desk's NIFTY bias chip is this route's one reader.

Reads only what the Orchestrator already has: the recorded NIFTY contexts (T-2144: nifty_contexts), the idea store, the Kite
instrument list in memory (WatchMarket.snapshot, no Kite call), Insight on loopback (:8004, Kite-derived), the signal
engine's indicators on loopback and the existing 1R budget. It never approves, orders, alerts or changes anything.
T-2686: ``scanner`` = the ideas service's scanner shortlist (IdeasService.scanner_view), the Desk's scanner line.
"""
from __future__ import annotations

import asyncio
import logging
import time as _time
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Response
from shared.observability.step_timing import SERVER_TIMING, StepTimer

import shared.session

from ideas import desk_watch as dw

log = logging.getLogger(__name__)
HISTORY_TAIL = 12          # newest recorded contexts merged on each read once the day is loaded
BUDGET_TTL_S = 60.0


class _History:
    """Today's NIFTY context readings (T-2144: the recorded contexts, storage nifty_contexts). The first read of a day
    loads the day once; later reads merge only the newest few (cheap)."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.contexts: dict[str, dict] = {}

    def update(self, repo, today: date) -> list[dict]:
        if self.day != today:
            self.day, self.contexts = today, {}
            self._merge(repo.nifty_contexts_for_date(today.isoformat()))
        self._merge(repo.recent_nifty_contexts(HISTORY_TAIL))
        return list(self.contexts.values())

    def _merge(self, rows) -> None:
        for ctx in rows or []:
            if isinstance(ctx, dict) and ctx.get("as_of"):
                self.contexts[str(ctx["as_of"])] = ctx


_NIFTY_CONTRACTS: tuple | None = None   # (rows list, its length, the NIFTY contracts built from it)


def _nifty_contracts(rows: list[dict] | None) -> list:
    """T-1974 (live 29 Oct in session: watch p95 2.4-2.9 s while its own steps answer in 13-23 ms alone): every watch read
    with a side shown built a Contract for every NFO row of the day's catalogue (~85,000 rows, ~0.1 s on this PC, more on
    the 2-CPU container) on the event loop, to keep the ~400 NIFTY ones, so every read in flight waited behind it. The
    catalogue list is replaced (a new list) when it reloads, so the contracts are built once per list, as
    contract_validity._listed keeps its index: the same contracts, in the same order, from the same rows."""
    global _NIFTY_CONTRACTS
    if rows is None:
        return []
    cached = _NIFTY_CONTRACTS
    if cached is not None and cached[0] is rows and cached[1] == len(rows):
        return cached[2]
    contracts = _contracts_from(rows).get("NIFTY", [])
    _NIFTY_CONTRACTS = (rows, len(rows), contracts)
    return contracts


def _contracts_from(rows: list[dict] | None):
    from ideas.ideas.options import Contract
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
        from ideas.market_context import shared_context   # T-966: the one process-wide cache (plan, card, watch)
        market_context_service = shared_context()

    async def one_r() -> tuple[float | None, str | None]:
        if _time.monotonic() - budget_cache["at"] < BUDGET_TTL_S:
            return budget_cache["value"]
        try:
            from ideas import risk_budget_router as rbr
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
        from ideas.ideas import liquidity
        return await liquidity.option_quote(symbol, contract, {})

    @api.get("/api/ideas/desk/watch")
    async def desk_watch(response: Response) -> dict[str, Any]:
        # owner 5 Nov (slow list: Watch 3.5 s, p50 187 ms): each step goes out as Server-Timing and into the request's
        # http_request event (steps_ms), so a slow read names the step that waited (T-1928)
        steps = StepTimer()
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
        steps.lap("bias")
        params = staged = {}
        from ideas.ideas.params import load_params, quote_stale_seconds
        try:
            params = await asyncio.to_thread(load_params)
            staged = params.get("staged") or {}
        except Exception as exc:  # noqa: BLE001
            log.warning("desk_watch_params_failed error=%s", type(exc).__name__)
        try:   # T-2520: the one reader; no limit = the quote check fails with the reason (never a 120 s default)
            quote_stale = (quote_stale_seconds(params), None)
        except ValueError as exc:
            log.warning("desk_watch_quote_stale_unread reason=%s", exc)
            quote_stale = (None, str(exc))
        # Insight (Kite-derived) NIFTY context, also the live spot when fresh
        try:
            insight = await market_context_service.get("NIFTY")
        except Exception:  # noqa: BLE001
            insight = {"available": False, "reason": "INSIGHT_UNREACHABLE"}
        steps.lap("insight")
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
        steps.lap("contract")
        # 3. T-540: why there is no index idea today (the staged rule's own levels; read-only; shown in the bias details)
        out["index_why_none"] = await _index_why_none(staged, now, today)
        steps.lap("why_none")
        # 4. T-2686: the scanner shortlist (stage 1 of the ideas funnel): the Desk's 'Scanner: N stocks picked' line;
        # the ideas service's last fast pass, labelled closed outside the session (in memory, no I/O)
        out["scanner"] = ideas_service.scanner_view(now) if ideas_service is not None else None
        steps.lap("scanner")
        response.headers[SERVER_TIMING] = steps.header()
        return out

    async def _index_why_none(staged, now, today) -> dict:
        from ideas.ideas.index_targets import index_targets
        targets = index_targets(staged)[0]
        names_of = {t.root: ({t.root, "NIFTY 50"} if t.root == "NIFTY" else {t.root}) for t in targets}
        try:   # T-2930: counted on the indexed columns (each read decoded up to 1000 of today's ideas to count these)
            counts = await asyncio.to_thread(lambda: {root: idea_store.count_ideas(today.isoformat(), names, ("WITHDRAWN",))
                                                      for root, names in names_of.items()}) \
                if idea_store is not None else {}
        except Exception as exc:  # noqa: BLE001 - unknown ideas: say nothing rather than a wrong "no idea" line
            log.warning("desk_watch_index_ideas_failed error=%s", type(exc).__name__)
            return {"state": dw.UNAVAILABLE, "text": None, "reason": "today's ideas could not be read"}
        gap = str((staged or {}).get("gap_level") or "prev_day")
        results = []
        for target in targets:   # T-591: every staged index target (NIFTY 50, BANKNIFTY)
            n = counts.get(target.root, 0)
            prev, bars = None, []
            if ideas_service is not None:
                start = shared.session.fetch_start(today)      # T-492: session open from the schedule
                try:   # the daily-bar read behind _prev_context is SQLite: off the event loop (T-530)
                    prev = await asyncio.to_thread(ideas_service._prev_context, target.symbol, today)
                    bars = ideas_service.cache.bars(target.token, "1m", start)
                except Exception as exc:  # noqa: BLE001
                    log.warning("desk_watch_index_levels_failed symbol=%s error=%s", target.root, type(exc).__name__)
            results.append(dw.index_why_none(prev, bars, now, gap, n, symbol=target.root))
        return dw.combine_index_why_none(results)

    async def _rule_contract(side, bias, readings, cfg, staged, today, now, spot_val, spot_age, spot_src, fresh_s,
                             quote_stale, insight) -> dict:
        from ideas.contract_validity import contract_check
        from ideas.ideas.simulate import contract_payload
        from ideas.ideas.staged import choose_staged_contract, staged_levels
        base = {"available": False, "label": dw.RULE_LABEL, "side": side, "option_type": dw.SIDE_OPTION[side]}
        if not staged:
            return {**base, "reason": "ideas.yaml staged block unreadable"}
        rows, loaded_at = (None, None)
        wm = getattr(ideas_service, "watch_market", None)
        if wm is not None and hasattr(wm, "snapshot"):
            rows, loaded_at = wm.snapshot()
        contracts = _nifty_contracts(rows)
        if not contracts:
            return {**base, "reason": "today's Kite instrument list is not loaded in the ideas service: no contract "
                                      "is named (not verified)"}
        prev = None
        try:
            # T-1974: the stored daily-bar read behind it is SQLite: off the event loop (it ran on it here; T-530)
            prev = await asyncio.to_thread(ideas_service._prev_context, "NIFTY 50", today) \
                if ideas_service is not None else None
        except Exception:  # noqa: BLE001
            prev = None
        atr = getattr(prev, "atr", None)
        opt = dw.SIDE_OPTION[side]
        since = datetime.fromisoformat(bias["since"]) if bias.get("since") else None
        pick = lambda close: choose_staged_contract(contracts, close, opt, today, atr or 0.0, staged, True)  # noqa: E731
        # T-2930: the chooser runs once per good reading since the side was set (up to ~75 a day, each walking the
        # ~400 NIFTY contracts and their sessions to expiry): pure CPU, in a worker thread, not on the event loop
        chosen = await asyncio.to_thread(dw.contract_with_hysteresis, readings, since, pick,
                                         cfg["contract_confirm_bars"])
        if chosen is None:
            return {**base, "reason": f"the staged chooser named no {opt} contract (no 100-point strike / expiry with "
                                      f">= {staged.get('index_min_sessions_to_expiry')} trading sessions)"}
        payload = contract_payload(chosen)
        kind = dw.expiry_kind(chosen.expiry, (c.expiry for c in contracts))
        listed = contract_check(payload, rows, today)
        from ideas.ideas import liquidity
        with liquidity.build_read():   # T-1974: a GET never waits for a chain it holds (liquidity.fetch_chain)
            q = await quote(payload)
        truth = dw.truth_checks(contract=payload, listed=listed, today=today,
                                min_days=int(staged["index_min_sessions_to_expiry"]), quote=q,  # T-597 (sessions <= days)
                                quote_stale_seconds=quote_stale[0], quote_stale_error=quote_stale[1],
                                spot_age_seconds=spot_age, spot_limit_seconds=fresh_s, now=now)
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
            from ideas.market_context import load_config as mc_cfg
            near = (mc_cfg().get("walls") or {}).get("near_wall_pct")
        except Exception:  # noqa: BLE001
            near = None
        out["insight"] = dw.insight_checks(side, insight if isinstance(insight, dict) else None, chosen.strike, near)
        return out

    return api
