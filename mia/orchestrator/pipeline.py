from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

import market_rates

from orchestrator.breadth import compute_breadth
from orchestrator import bar_source
from orchestrator.candles import CandleManager, fetch_zerodha_batch_quotes, fetch_zerodha_candles
from orchestrator.config import Settings, current_kite_credentials
from orchestrator.providers import ProviderError
from orchestrator.direction import determine_direction
from orchestrator.forecast import ForecastEngine
from orchestrator.indicators import compute_snapshot
from orchestrator.instruments import get_contract_facts, get_registry
from orchestrator.levels import LevelTracker
from orchestrator.regime import classify_regime
from orchestrator.risk import RiskContext, RiskEngine
from orchestrator.session import MarketSessionEngine
from orchestrator.storage import Repository, utc_iso
from orchestrator.replay import broader_context
from orchestrator import data_integrity, nifty_context

_log = logging.getLogger(__name__)

# D-007 / T-370 (audit L-001, H-008; call-graph proof in docs/designs/T-362.md): the NIFTY pipeline can NEVER produce
# ALERT_CE / ALERT_PE. (1) ForecastEngine.evaluate never sets ENTRY_TRIGGERED (only contracts.py defines it; the unused
# mapper engine._map_decision was deleted in the 22 Oct orphan sweep); (2) this module passes option_stop=None / option_target_1=None, so the RiskEngine
# always blocks OPTION_STOP_UNAVAILABLE / OPTION_TARGET_UNAVAILABLE; (3) nothing produces analysis["trade_setup"].
# The ALERT hand-off chain downstream (engine.py ALERT branch, handoff.tracked_setup, storage tracker_handoffs,
# api.deliver_handoffs, release ALERT gate, evidence_image entry plan) is therefore DISABLED BY CONSTRUCTION. This
# flag names that state; nothing may set it True without implementing and testing an option plan first.
# T-409 / U1 + U5 (user 8 Oct 2026): PERMANENT. This pipeline is the NIFTY market-context card: it publishes context
# (analysis["nifty_context"]) and labels the staged NIFTY ideas; it never has an entry, an ALERT token, a watch/armed
# alarm or a hand-off (engine.create_decision records CONTEXT). New NIFTY entry logic belongs to the ideas engine and
# stays silent (UNPROVEN, shadow) until the U5 promotion rule passes (>= 200 replay trades over >= 60 sessions and
# >= 20 live shadow sessions passing the design's 10 metrics). test_t409_nifty_context.py guards this.
NIFTY_ALERT_PATH_ENABLED = False
# U1: the pipeline never builds an option stop/target plan, by design; RiskEngine's plan codes are not findings here.
NO_PLAN_BY_DESIGN = frozenset({"OPTION_STOP_UNAVAILABLE", "OPTION_TARGET_UNAVAILABLE"})


# T-364 (D-002, audit A-001/C-002/H-005): the pipeline reads the NIFTY 50 INDEX token; an index has no traded volume
# (Kite index candles and ticks carry none), so VWAP and its bands are UNAVAILABLE by definition, also if a data source
# ever reports a volume. Every consumer treats None explicitly: regime price_vs_vwap = UNAVAILABLE (no vote), the
# direction VWAP weight is not scored and not redistributed (DirectionEvidence.unavailable_factors), the forecast
# invalidation reports its fallback basis, and no VWAP level is tracked. A futures-VWAP proxy is NOT implemented (P2).
INDEX_VWAP_STATUS = "UNAVAILABLE: index has no traded volume"


def _without_index_vwap(tech):
    return dataclasses.replace(tech, vwap=None, vwap_upper_1=None, vwap_lower_1=None, vwap_upper_2=None,
                               vwap_lower_2=None)


def _nifty_token() -> int:
    inst = get_registry().get("NIFTY")
    return inst.zerodha_token if inst and inst.zerodha_token else 256265


def higher_timeframe_closed(candle_manager: CandleManager) -> list:
    """The 15m indicator input: every retained closed 15m bar (T-369 / audit C-001 leftover).

    The 15m regime used ``latest_closed("15m", 300)``, which re-seeded its EMA200 on a sliding 300-bar window every bar
    (the defect T-369 fixed for 5m). The whole buffer keeps the seed fixed at the oldest bar, so the EMA is continuous.
    """
    return candle_manager.closed_history("15m")


_STEP = {"5m": timedelta(minutes=5), "15m": timedelta(minutes=15)}


async def refresh_closed(candle_manager: CandleManager, interval: str, history_minutes: int, now: datetime, *,
                         http_client: httpx.AsyncClient | None) -> int:
    """T-1176: bring the retained NIFTY ``interval`` buffer up to ``now`` by asking only for bars after its last closed
    one (the whole ``history_minutes`` window only while the buffer is empty), through the one bar path
    (orchestrator.bar_source: engine 1m bars, else the insight_data history endpoint). No request at all while no new
    bar can have closed. Returns the number of candles merged; raises when the read failed (the caller fails closed).

    The pipeline used to re-download 14 days of 5m and 30 days of 15m candles every cycle and merge them into the
    same buffer; closed bars are final, so asking for the new ones gives the same buffer."""
    step = _STEP[interval]
    closed = candle_manager.buffer(interval).closed(1)
    if closed:
        last = closed[-1]
        if now < last.close_time + step:
            return 0                                  # the next bar cannot have closed yet
        start = last.open_time + step
    else:
        start = now - timedelta(minutes=history_minutes)

    async def history(token: int, interval_: str, start_: datetime, end_: datetime):
        return await fetch_zerodha_candles(client=http_client, instrument_token=token, interval=interval_,
                                           from_dt=start_, to_dt=end_, strict=True)

    candles = await bar_source.read_candles(_nifty_token(), interval, start, now, history=history,
                                            engine=bar_source.default_engine(), client=http_client)
    candle_manager.update(candles, interval)
    return len(candles)


# T-1130 (22 Oct live): the incremental read above asks only for bars after the last closed one, so a bucket the read
# did not return (the signal engine's 1m series had minutes missing that its covers_from did not report) became a
# permanent hole and CANDLE_CONTINUITY failed every NIFTY decision for the rest of the day. A missing closed bucket of
# today's session is refilled from the closed 5-minute history (insight_data, the one Kite history gateway with the
# shared limiter; never the engine), once per gap, with a back-off after a failed refill.
REFILL_SOURCE = "KITE_HISTORY_REFILL"
REFILL_BACKOFF_S = (30.0, 60.0, 120.0, 300.0)   # UNCALIBRATED: retry spacing after failed refills of one gap
_REFILL_STATE: dict[datetime, tuple[int, float]] = {}   # first missing bucket open -> (failures, next try monotonic)


def missing_session_buckets(closed: list, session_open: datetime, session_close: datetime | None, now: datetime,
                            step: timedelta = timedelta(minutes=5)) -> list[datetime]:
    """Opens of today's 5-minute buckets that have closed by ``now`` (and before the session close) but are not in
    ``closed``: the gaps CANDLE_CONTINUITY would fail on."""
    end = min(now, session_close) if session_close else now
    have = {c.open_time for c in closed if c.open_time >= session_open}
    out, bucket = [], session_open
    while bucket + step <= end:
        if bucket not in have:
            out.append(bucket)
        bucket += step
    return out


async def refill_session_gaps(candle_manager: CandleManager, session_open: datetime, session_close: datetime | None,
                              now: datetime, *, http_client: httpx.AsyncClient | None,
                              clock=time.monotonic) -> dict[str, Any]:
    """Refill missing closed 5m buckets of today's session from Kite history; returns
    ``{"missing": [...], "refilled": [...], "failed": reason | None, "retry_in_s": float | None}``."""
    step = _STEP["5m"]
    missing = missing_session_buckets(candle_manager.closed_history("5m"), session_open, session_close, now, step)
    result: dict[str, Any] = {"missing": missing, "refilled": [], "failed": None, "retry_in_s": None}
    for key in [k for k in _REFILL_STATE if k < session_open]:
        _REFILL_STATE.pop(key, None)                     # yesterday's gaps
    if not missing:
        return result
    key = missing[0]
    failures, next_try = _REFILL_STATE.get(key, (0, 0.0))
    if clock() < next_try:
        result["failed"] = f"refill of {key.isoformat()} failed {failures} time(s), back-off"
        result["retry_in_s"] = round(next_try - clock(), 1)
        return result
    async def history(token: int, interval_: str, start_: datetime, end_: datetime):
        return await fetch_zerodha_candles(client=http_client, instrument_token=token, interval=interval_,
                                           from_dt=start_, to_dt=end_, strict=True)

    try:   # the one bar path with the engine left out: the engine's answer is what left the gap
        # 22 Oct live: a single missing bucket asked Kite for from == to and got nothing (0 of 1); the window must cover
        # the whole last bucket, so it ends where that 5-minute bar ends (the forming bar is filtered out below)
        fetched = await bar_source.read_candles(_nifty_token(), "5m", missing[0], missing[-1] + timedelta(minutes=5), history=history,
                                                engine=None, client=http_client)
        wanted = set(missing)
        bars = [dataclasses.replace(c, source=REFILL_SOURCE) for c in fetched
                if c.is_closed and c.open_time in wanted]
        reason = None if len(bars) == len(missing) else (
            f"Kite history returned {len(bars)} of {len(missing)} missing bucket(s)")
    except Exception as exc:   # noqa: BLE001 - any failure leaves the gap and the check fails closed with this reason
        bars, reason = [], f"Kite history refill failed ({type(exc).__name__}: {exc})"
    candle_manager.update(bars, "5m")
    result["refilled"] = [c.open_time for c in bars]
    if reason is None:
        _REFILL_STATE.pop(key, None)
        _log.info("candle_gap_refilled buckets=%d first=%s", len(bars), key.isoformat())
        return result
    failures += 1
    wait = REFILL_BACKOFF_S[min(failures, len(REFILL_BACKOFF_S)) - 1]
    _REFILL_STATE[key] = (failures, clock() + wait)
    result["failed"], result["retry_in_s"] = reason, wait
    _log.warning("candle_gap_refill_failed first=%s reason=%s retry_s=%.0f", key.isoformat(), reason, wait)
    return result


async def run_analysis(
    *,
    http_client: httpx.AsyncClient,
    settings: Settings,
    repo: Repository,
    candle_manager: CandleManager,
    forecast_engine: ForecastEngine,
    risk_engine: RiskEngine,
    level_tracker: LevelTracker,
    provider_agreement: bool,
    provider_manager: Any | None = None,
    source_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch 5m candles and run the full indicator→regime→direction→forecast→risk chain.

    Returns a summary dict consumed by DecisionEngine.create_decision().
    On any failure returns an UNAVAILABLE dict so the caller degrades gracefully.
    """
    try:
        api_key, access_token = current_kite_credentials(settings)
    except (ValueError, OSError):
        return _unavailable("Zerodha saved session unavailable or incomplete")
    if not api_key or not access_token:
        return _unavailable("Zerodha credentials not configured")

    # T-409 / U2: with a source state (engine.provider_source_state), one live source (Kite) is usable; only a real
    # disagreement between two independent sources, or no fresh source, is not. Without one (old callers) the bool
    # provider_agreement keeps its old meaning.
    state = (source_state or {}).get("state") if source_state else None
    sources_usable = provider_agreement if state is None else state in ("AGREE", "SINGLE_SOURCE")

    now = datetime.now(timezone.utc)
    history_minutes = max(settings.candle_history_minutes, 14 * 24 * 60)

    try:
        await refresh_closed(candle_manager, "5m", history_minutes, now, http_client=http_client)
    except Exception as exc:   # fail closed: a failed read never runs the chain on the retained (now stale) bars
        _log.warning("Candle fetch failed: %s", exc)
        return _unavailable("No 5m candles returned from Zerodha")

    if not candle_manager.buffer("5m").count():
        return _unavailable("No 5m candles returned from Zerodha")

    # VWAP uses today's session candles only (09:15 IST onward)
    sess = MarketSessionEngine()
    session_open_utc = sess.session_open_time()
    # T-1130: a missing closed bucket of today's session is refilled from Kite history before anything reads the bars
    refill: dict[str, Any] | None = None
    if sess.is_market_open_today() and now >= session_open_utc:
        try:
            session_close_utc = sess.session_close_time()
        except ValueError:
            session_close_utc = None
        refill = await refill_session_gaps(candle_manager, session_open_utc, session_close_utc, now,
                                           http_client=http_client)

    # Indicators use only confirmed closed candles (no live partial candle)
    closed = candle_manager.closed_history("5m")   # T-369 (C-001): whole retained history, continuous EMA, no re-seed
    if len(closed) < 5:
        return _unavailable("Insufficient closed candles for analysis")

    session_candles = [c for c in closed if c.open_time >= session_open_utc]

    tech = compute_snapshot(closed, "NIFTY", session_candles=session_candles)
    if tech is None:
        return _unavailable("Not enough candle data to compute indicators")
    tech = _without_index_vwap(tech)

    # Update named levels from the current session's candles
    if session_candles:
        level_tracker.set("DAY_OPEN", session_candles[0].open, "Day Open")
        opening_range = [
            c for c in session_candles
            if c.open_time < session_open_utc + timedelta(minutes=15)
        ]
        if opening_range:
            level_tracker.compute_opening_range(opening_range)
    if tech.vwap is not None:
        level_tracker.set("VWAP", tech.vwap, "Session VWAP")

    tech_dict: dict[str, Any] = {
        "instrument": tech.instrument,
        "interval": tech.interval,
        "timestamp": tech.timestamp.isoformat(),
        "close": tech.close,
        "vwap": tech.vwap,
        "vwap_status": INDEX_VWAP_STATUS,
        "vwap_upper_1": tech.vwap_upper_1,
        "vwap_lower_1": tech.vwap_lower_1,
        "vwap_upper_2": tech.vwap_upper_2,
        "vwap_lower_2": tech.vwap_lower_2,
        "ema_20": tech.ema_20,
        "ema_50": tech.ema_50,
        "ema_200": tech.ema_200,
        "atr": tech.atr,
        "atr_pct": tech.atr_pct,
        "supertrend_value": tech.supertrend_value,
        "supertrend_direction": tech.supertrend_direction,
        "supertrend_crossover": tech.supertrend_crossover,
        "rsi": tech.rsi,
        "bollinger_middle": tech.bollinger_middle,
        "bollinger_upper": tech.bollinger_upper,
        "bollinger_lower": tech.bollinger_lower,
        "bollinger_percent_b": tech.bollinger_percent_b,
        "roc_14": tech.roc_14,
        "candle_count": tech.candle_count,
        "sufficient_data": tech.sufficient_data,
    }
    await asyncio.to_thread(repo.save_technical_snapshot, tech_dict)   # T-374 (M-003): off the event loop

    # Fetch NIFTY-50 constituent quotes for real breadth. T-374 (M-005): a failed batch is UNAVAILABLE, never a
    # silent NEUTRAL; every consumer treats it as "no vote" (it is neither BULLISH nor BEARISH nor a confirmation).
    breadth_signal = "UNAVAILABLE"
    breadth_metrics = None
    constituents = get_registry().nifty50_constituents()
    if constituents and api_key and access_token:
        try:
            constituent_quotes = await fetch_zerodha_batch_quotes(
                client=http_client,
                api_base=settings.zerodha_api_base_url,
                api_key=api_key,
                access_token=access_token,
                symbols=constituents,
            )
            if constituent_quotes:
                breadth_metrics = compute_breadth(
                    constituent_quotes,
                    sector_map=get_registry().sector_map() or None,
                )
                breadth_signal = breadth_metrics.breadth_signal
        except Exception as exc:
            _log.warning("Breadth fetch failed: %s", exc)

    regime_ev = classify_regime(
        close=tech.close,
        ema_20=tech.ema_20,
        ema_50=tech.ema_50,
        ema_200=tech.ema_200,
        supertrend_direction=tech.supertrend_direction,
        supertrend_crossover=tech.supertrend_crossover,
        rsi=tech.rsi,
        vwap=tech.vwap,
        atr=tech.atr,
        atr_pct=tech.atr_pct,
        breadth_signal=breadth_signal,
    )

    regime_dict: dict[str, Any] = {
        "instrument": "NIFTY",
        "regime": regime_ev.regime.value,
        "confidence": regime_ev.confidence,
        "trend_score": regime_ev.trend_score,
        "volatility_category": regime_ev.volatility_category,
        "ema_alignment": regime_ev.ema_alignment,
        "supertrend_signal": regime_ev.supertrend_signal,
        "price_vs_vwap": regime_ev.price_vs_vwap,
        "rsi_zone": regime_ev.rsi_zone,
        "breadth_signal": breadth_signal,
        "reasons": list(regime_ev.reasons),
        "conflicts": list(regime_ev.conflicts),
    }
    await asyncio.to_thread(repo.save_regime_snapshot, regime_dict)

    # 15m higher-timeframe regime for confluence
    higher_tf_regime: str | None = None
    try:
        history_minutes_15 = max(settings.candle_history_minutes, 30 * 24 * 60)
        await refresh_closed(candle_manager, "15m", history_minutes_15, now, http_client=http_client)   # raises -> no 15m vote
        if candle_manager.buffer("15m").count():
            closed_15 = higher_timeframe_closed(candle_manager)   # C-001 leftover: continuous EMA200
            if len(closed_15) >= 5:
                tech_15 = compute_snapshot(closed_15, "NIFTY", session_candles=[c for c in closed_15 if c.open_time >= session_open_utc])
                tech_15 = _without_index_vwap(tech_15) if tech_15 is not None else None
                if tech_15 is not None:
                    regime_15 = classify_regime(
                        close=tech_15.close,
                        ema_20=tech_15.ema_20,
                        ema_50=tech_15.ema_50,
                        ema_200=tech_15.ema_200,
                        supertrend_direction=tech_15.supertrend_direction,
                        supertrend_crossover=tech_15.supertrend_crossover,
                        rsi=tech_15.rsi,
                        vwap=tech_15.vwap,
                        atr=tech_15.atr,
                        atr_pct=tech_15.atr_pct,
                        breadth_signal=breadth_signal,
                    )
                    higher_tf_regime = regime_15.regime.value
    except Exception as exc:
        _log.debug("15m regime fetch failed: %s", exc)

    dir_ev = determine_direction(
        regime_evidence=regime_ev,
        close=tech.close,
        vwap=tech.vwap,
        ema_20=tech.ema_20,
        supertrend_direction=tech.supertrend_direction,
        rsi=tech.rsi,
        breadth_signal=breadth_signal,
        provider_agreement=sources_usable,
    )

    # Fetch ATM option OI from Insight (optional — graceful fallback to None)
    option_oi: float | None = None
    option_volume: float | None = None
    option_premium: float | None = None
    option_spread_pct: float | None = None
    option_evidence = {'status': 'UNAVAILABLE', 'reason': 'Insight option evidence not configured'}
    option_expiry = None
    option_blocks: list[str] = []
    option_symbol = "NIFTY"
    oi_payload = None
    # T-409: the chain always comes from the loopback Insight data service (providers.insight_data_base); it no
    # longer depends on, or falls back to, the retired remote reference feed.
    if provider_manager is not None:
        try:
            oi_payload = await provider_manager.fetch_insight_options(symbol=option_symbol)
            # T-949: judge the chain's freshness when it arrived, not at the cycle's start. The chain comes after the
            # candle and breadth fetches (5-20 s into the cycle on 15-16 Oct), and option_metrics allows a stamp at most
            # 5 s ahead of `now`, so a fresh chain was rejected as "stale or invalid" (and a chain up to 60 s + that
            # delay old was accepted). Same wrong anchor as the 15 Oct integrity defect below; the limits are unchanged.
            chain_received_at = datetime.now(timezone.utc)
            option_expiry = _iso_date(oi_payload.get('expiry')) if isinstance(oi_payload, dict) else None
            # R-068 / T-189: strike step, lot and expiry come from today's Kite contract facts (loaded at start-up
            # and refreshed daily by contract_facts_worker). No config or literal fallback: missing, stale or
            # pre-08:35 facts block with CONTRACT_FACTS_<reason>.
            facts, facts_reason = get_contract_facts().fresh(option_symbol, now=now)
            if facts is None:
                option_blocks.append(facts_reason)
                raise ValueError(f'Kite contract facts for {option_symbol} are unavailable: {facts_reason}')
            step = facts.strike_step
            from market_contracts.strikes import atm_strike as one_atm_strike   # T-967: the one ATM rule (midpoint -> higher)
            atm_strike = one_atm_strike(tech.close, step)
            if float(atm_strike).is_integer():
                atm_strike = int(atm_strike)
            from orchestrator.insight_options import option_metrics
            if dir_ev.bias.value not in {'CE_BIAS', 'PE_BIAS'}:
                raise ValueError('No directional option side selected')
            bias_side = 'CE' if dir_ev.bias.value == 'CE_BIAS' else 'PE'
            metrics = option_metrics(oi_payload, atm_strike, bias_side, symbol=option_symbol, now=chain_received_at,
                                     freshness_seconds=settings.freshness_seconds, contract_facts=facts,
                                     atm_window=_payload_atm_window(oi_payload, atm_strike))
            # T-345: Insight reports UNITS (contracts x lot); risk.yaml limits are in LOTS. A missing lot size makes
            # both None, which the risk engine reads as unavailable (fail-safe), as before.
            option_oi, option_volume = units_to_lots(metrics['open_interest'], facts.lot_size), units_to_lots(metrics['volume'], facts.lot_size)
            option_premium, option_spread_pct = metrics['premium'], metrics['bid_ask_spread_pct']
            option_evidence = {'status': 'VALID', **metrics, 'lot_size': facts.lot_size,
                               'open_interest_lots': option_oi, 'volume_lots': option_volume}
        except (ProviderError, ValueError, TypeError, KeyError) as exc:
            option_evidence = {'status': 'UNAVAILABLE', 'reason': str(exc)}
            if option_blocks:
                option_evidence['block'] = option_blocks[0]

    forecast = forecast_engine.evaluate(
        close=tech.close,
        direction_bias=dir_ev.bias.value,
        direction_strength=dir_ev.strength,
        regime=regime_ev.regime.value,
        data_confidence=dir_ev.data_confidence,
        vwap=tech.vwap,
        ema_20=tech.ema_20,
        atr=tech.atr,
        support=level_tracker.nearest_support(tech.close),
        resistance=level_tracker.nearest_resistance(tech.close),
        breadth_signal=breadth_signal,
        provider_agreement=sources_usable,
        source_state=state,
    )
    await asyncio.to_thread(repo.save_forecast, forecast.to_dict())

    if breadth_metrics is not None:
        await asyncio.to_thread(repo.save_breadth_snapshot, {
            "instrument": "NIFTY50_CONSTITUENTS",
            "total": breadth_metrics.total_constituents,
            "advancers": breadth_metrics.advancers,
            "decliners": breadth_metrics.decliners,
            "unchanged": breadth_metrics.unchanged,
            "advance_decline_ratio": breadth_metrics.advance_decline_ratio,
            "pct_above_vwap": breadth_metrics.pct_above_vwap,
            "pct_bullish_trend": breadth_metrics.pct_bullish_trend,
            "breadth_signal": breadth_metrics.breadth_signal,
            "data_coverage": breadth_metrics.data_coverage,
            "top_contributors": breadth_metrics.top_contributors,
        })

    risk_ctx = RiskContext(
        instrument="NIFTY",
        direction=dir_ev.bias.value,
        regime=regime_ev.regime.value,
        regime_confidence=regime_ev.confidence,
        direction_strength=dir_ev.strength,
        data_confidence=dir_ev.data_confidence,
        provider_agreement=sources_usable,
        source_state=state,
        bid_ask_spread_pct=option_spread_pct,
        option_volume=option_volume,
        option_oi=option_oi,
        premium=option_premium,
        entry_trigger_level=forecast.entry_trigger_level,
        current_price=tech.close,
        vwap=tech.vwap,
        atr=tech.atr,
        is_opening_period=sess.is_opening_period(),
        # The contract's real expiry (Kite); without it the expiry-day rules could never apply (T-157).
        is_expiry_day=sess.is_expiry_caution_period(expiry_date=option_expiry),
        minutes_to_close=sess.minutes_to_close(),
        # T-220: reward:risk, one-lot rupee risk and the daily loss remaining are checked against the selected
        # contract's premium (above), its planned option stop / first target and the Kite lot size. This pipeline
        # does not build an option stop/target plan yet and never infers one, so both are None and the index
        # RiskEngine blocks with OPTION_STOP_UNAVAILABLE / OPTION_TARGET_UNAVAILABLE (fail closed).
        # D-007 / T-370 (L-001, H-008): with NIFTY_ALERT_PATH_ENABLED False this path is a market-state card only.
        option_stop=None,
        option_target_1=None,
    )
    # T-362 / D-006: the Tracker day state now feeds only the ADVISORY risk_today meter (no entry is blocked on it).
    risk_engine.sync_daily_state(await _tracker_day_state(settings.trade_tracker_url) if settings.trade_tracker_url else None)
    risk_result = risk_engine.evaluate(risk_ctx)
    context = broader_context(closed, now)
    context["15m"]["regime"] = higher_tf_regime
    context_blocks = list(option_blocks)   # e.g. CONTRACT_FACTS_EARLY: names why option evidence is missing
    if higher_tf_regime is None:
        context_blocks.append("HIGHER_TIMEFRAME_UNAVAILABLE")
    hourly_trend = context["60m"]["trend"]
    if hourly_trend == "INSUFFICIENT":
        context_blocks.append("HOURLY_CONTEXT_UNAVAILABLE")
    elif ((dir_ev.bias.value == "CE_BIAS" and hourly_trend == "BELOW_EMA20")
            or (dir_ev.bias.value == "PE_BIAS" and hourly_trend == "ABOVE_EMA20")):
        context_blocks.append("HOURLY_CONTEXT_CONFLICT")

    # T-409 / U2: single-source integrity checks for the context card's evidence (fail closed: a blocking FAIL is a
    # named DATA_INTEGRITY_<CHECK> finding, never "providers disagree").
    kite_latest = ((source_state or {}).get("latest") or {}).get("ZERODHA") or {}
    # 15 Oct live defect: evidence fetched during this cycle (the option chain arrives seconds after ``now``) was
    # judged against the cycle's start and failed as "-14 s old"; freshness is judged when the checks run.
    integrity = data_integrity.run_checks(
        now=datetime.now(timezone.utc), spot_price=kite_latest.get("price", tech.close),
        spot_observed_at=kite_latest.get("observed_at"),
        chain=oi_payload, atm_strike=(oi_payload or {}).get("atm_strike") if isinstance(oi_payload, dict) else None,
        session_candles=session_candles, session_open=session_open_utc,
        freshness_seconds=settings.freshness_seconds, rate=market_rates.risk_free_rate())
    _annotate_refill(integrity, refill)
    context_blocks += [f"DATA_INTEGRITY_{name}" for name in integrity["failed"]]

    # U1: the plan codes are structural (no plan by design), not a failing trade engine.
    kept = [(code, msg) for code, msg in zip(risk_result.blocks, risk_result.reasons) if code not in NO_PLAN_BY_DESIGN]
    risk_blocks = [code for code, _ in kept] + context_blocks
    risk_decision = "BLOCKED" if risk_blocks else ("WAIT" if risk_result.warnings else "ALLOWED")
    support_level = level_tracker.nearest_support(tech.close)
    resistance_level = level_tracker.nearest_resistance(tech.close)
    context_payload = nifty_context.build_payload(
        now=now,
        summary_block=nifty_context.summary(
            close=tech.close, direction={"bias": dir_ev.bias.value, "strength": dir_ev.strength},
            regime=regime_dict, forecast=forecast.to_dict(), higher_timeframe_regime=higher_tf_regime,
            hourly_trend=hourly_trend, support=support_level, resistance=resistance_level),
        levels=nifty_context.key_levels(closed, now, session_open_utc, support=support_level,
                                        resistance=resistance_level, atr=tech.atr),
        integrity=integrity, source_state=source_state, risk_notes=risk_blocks)

    return {
        "status": "OK",
        "technical": tech_dict,
        "regime": regime_dict,
        "direction": {
            "bias": dir_ev.bias.value,
            "strength": dir_ev.strength,
            "data_confidence": dir_ev.data_confidence,
            "contributing_factors": list(dir_ev.contributing_factors),
            "opposing_factors": list(dir_ev.opposing_factors),
            "reasons": list(dir_ev.reasons),
            "block_reasons": list(dir_ev.block_reasons),
            "unavailable_factors": list(dir_ev.unavailable_factors),
        },
        "forecast": forecast.to_dict(),
        "risk": {
            # T-409 / U1: informational findings of the context card (no entry exists to gate).
            "decision": risk_decision,
            "blocks": risk_blocks,
            "reasons": [msg for _, msg in kept],
            "warnings": list(risk_result.warnings),
            "informational": True,
            "entry_plan": "NONE_BY_DESIGN (U1: NIFTY market-context card)",
        },
        "provider_agreement": provider_agreement,
        "source_state": {k: v for k, v in (source_state or {}).items() if k != "latest"} or None,
        "data_integrity": integrity,
        "nifty_context": context_payload,
        "insight_option_evidence": option_evidence,
        "higher_timeframe_regime": higher_tf_regime,
        "broader_context": context,
        "candle_count": len(closed),
        "underlying_candles": {
            tf: [{"open_time": c.open_time.isoformat(), "close_time": c.close_time.isoformat(),
                  "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                  "volume": c.volume, "interval": c.interval}
                 for c in candle_manager.latest_closed(tf, 300)]
            for tf in ("5m", "15m")
        },
        "mode": "LIVE",
    }


def _payload_atm_window(payload, atm_strike) -> int:
    """ATM±N to verify, N taken from the chain Insight actually served: Insight sends ATM±STRIKES_EACH_SIDE rows
    (insight_data.chain, 20 today), so N = rows strictly below / above our ATM, whichever side is shorter. No
    config key exists for N; option_metrics then requires every strike in that window on the Kite grid, once,
    with both sides, so a chain with gaps, duplicates or one-sided rows fails closed."""
    rows = payload.get('strikes') or payload.get('chain') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError('Insight option response has no strike rows')
    strikes = [r.get('strikePrice') for r in rows if isinstance(r, dict)]
    strikes = [s for s in strikes if not isinstance(s, bool) and isinstance(s, (int, float))]
    window = min(sum(s < atm_strike for s in strikes), sum(s > atm_strike for s in strikes))
    if window < 1:
        raise ValueError('Insight option chain has no strikes on both sides of the ATM strike')
    return window


def units_to_lots(units, lot_size) -> float | None:
    """Insight volume/OI are in units (contracts x lot size); the risk limits are in lots. None when unknown."""
    if isinstance(units, bool) or not isinstance(units, (int, float)):
        return None
    if isinstance(lot_size, bool) or not isinstance(lot_size, (int, float)) or lot_size <= 0:
        return None
    return float(units) / lot_size


def _positive(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _iso_date(value):
    from datetime import date as _date
    try:
        return _date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None  # e.g. the remote server's "CURRENT" label is not a date


async def _tracker_day_state(base_url: str) -> dict[str, Any] | None:
    """Account-wide daily state from the Trade Tracker for the ADVISORY risk_today meter (T-362 / D-006: not a gate);
    None when it cannot be read (the meter then reads unavailable)."""
    from orchestrator.loopback_url import service_client, within

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(3.0) as client:
            response = await client.get(f"{base_url.rstrip('/')}/api/tracker/risk-day")
            response.raise_for_status()
            return response.json()
    try:
        return await within(call(), 3.0)
    except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
        _log.warning("Trade Tracker day state unavailable; the advisory day meter reads unavailable")
        return None


def _annotate_refill(integrity: dict[str, Any], refill: dict[str, Any] | None) -> None:
    """T-1130: the CANDLE_CONTINUITY check names refilled bars (with their source) and, when the refill failed, why."""
    if not refill or not (refill.get("refilled") or refill.get("failed")):
        return
    for check in integrity.get("checks", []):
        if check.get("name") != "CANDLE_CONTINUITY":
            continue
        if refill.get("refilled"):
            check["refilled"] = {"source": REFILL_SOURCE, "buckets": [t.isoformat() for t in refill["refilled"]]}
            check["detail"] += f"; {len(refill['refilled'])} bar(s) refilled from Kite history"
        if refill.get("failed") and check.get("status") == data_integrity.FAIL:
            check["refill_failed"] = refill["failed"]
            retry = refill.get("retry_in_s")
            check["detail"] += f"; refill: {refill['failed']}" + (f", next try in {retry:g} s" if retry else "")


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "UNAVAILABLE",
        "reason": reason,
        "technical": None,
        "regime": None,
        "direction": None,
        "forecast": None,
        "risk": {"decision": "WAIT", "blocks": [reason], "reasons": [reason], "warnings": []},
        "mode": "LIVE",
    }
