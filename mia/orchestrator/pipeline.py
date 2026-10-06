from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from orchestrator.breadth import compute_breadth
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

_log = logging.getLogger(__name__)


def _nifty_token() -> int:
    inst = get_registry().get("NIFTY")
    return inst.zerodha_token if inst and inst.zerodha_token else 256265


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

    now = datetime.now(timezone.utc)
    history_minutes = max(settings.candle_history_minutes, 14 * 24 * 60)
    from_dt = now - timedelta(minutes=history_minutes)

    try:
        candles_5m = await fetch_zerodha_candles(
            client=http_client,
            api_base=settings.zerodha_api_base_url,
            api_key=api_key,
            access_token=access_token,
            instrument_token=_nifty_token(),
            interval="5m",
            from_dt=from_dt,
            to_dt=now,
        )
    except Exception as exc:
        _log.warning("Candle fetch failed: %s", exc)
        candles_5m = []

    if not candles_5m:
        return _unavailable("No 5m candles returned from Zerodha")

    candle_manager.update(candles_5m, "5m")

    # Indicators use only confirmed closed candles (no live partial candle)
    closed = candle_manager.latest_closed("5m", 300)
    if len(closed) < 5:
        return _unavailable("Insufficient closed candles for analysis")

    # VWAP uses today's session candles only (09:15 IST onward)
    sess = MarketSessionEngine()
    session_open_utc = sess.session_open_time()
    session_candles = [c for c in closed if c.open_time >= session_open_utc]

    tech = compute_snapshot(closed, "NIFTY", session_candles=session_candles)
    if tech is None:
        return _unavailable("Not enough candle data to compute indicators")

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
        "vwap_upper_1": tech.vwap_upper_1,
        "vwap_lower_1": tech.vwap_lower_1,
        "vwap_upper_2": tech.vwap_upper_2,
        "vwap_lower_2": tech.vwap_lower_2,
        "ema_20": tech.ema_20,
        "ema_44": tech.ema_44,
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
    repo.save_technical_snapshot(tech_dict)

    # Fetch NIFTY-50 constituent quotes for real breadth; fall back to NEUTRAL on any failure
    breadth_signal = "NEUTRAL"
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
        ema_44=tech.ema_44,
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
    repo.save_regime_snapshot(regime_dict)

    # 15m higher-timeframe regime for confluence
    higher_tf_regime: str | None = None
    try:
        history_minutes_15 = max(settings.candle_history_minutes, 30 * 24 * 60)
        from_dt_15 = now - timedelta(minutes=history_minutes_15)
        candles_15m = await fetch_zerodha_candles(
            client=http_client,
            api_base=settings.zerodha_api_base_url,
            api_key=api_key,
            access_token=access_token,
            instrument_token=_nifty_token(),
            interval="15m",
            from_dt=from_dt_15,
            to_dt=now,
        )
        if candles_15m:
            candle_manager.update(candles_15m, "15m")
            closed_15 = candle_manager.latest_closed("15m", 300)
            if len(closed_15) >= 5:
                tech_15 = compute_snapshot(closed_15, "NIFTY", session_candles=[c for c in closed_15 if c.open_time >= session_open_utc])
                if tech_15 is not None:
                    regime_15 = classify_regime(
                        close=tech_15.close,
                        ema_20=tech_15.ema_20,
                        ema_44=tech_15.ema_44,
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
        provider_agreement=provider_agreement,
        higher_timeframe_regime=higher_tf_regime,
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
    if provider_manager is not None and (settings.insight_option_base_url or settings.insight_base_url):
        try:
            oi_payload = await provider_manager.fetch_insight_options(symbol=option_symbol)
            option_expiry = _iso_date(oi_payload.get('expiry')) if isinstance(oi_payload, dict) else None
            # R-068 / T-189: strike step, lot and expiry come from today's Kite contract facts (loaded at start-up
            # and refreshed daily by contract_facts_worker). No config or literal fallback: missing, stale or
            # pre-08:35 facts block with CONTRACT_FACTS_<reason>.
            facts, facts_reason = get_contract_facts().fresh(option_symbol, now=now)
            if facts is None:
                option_blocks.append(facts_reason)
                raise ValueError(f'Kite contract facts for {option_symbol} are unavailable: {facts_reason}')
            step = facts.strike_step
            atm_strike = round(tech.close / step) * step
            if float(atm_strike).is_integer():
                atm_strike = int(atm_strike)
            from orchestrator.insight_options import option_metrics
            if dir_ev.bias.value not in {'CE_BIAS', 'PE_BIAS'}:
                raise ValueError('No directional option side selected')
            bias_side = 'CE' if dir_ev.bias.value == 'CE_BIAS' else 'PE'
            metrics = option_metrics(oi_payload, atm_strike, bias_side, symbol=option_symbol, now=now,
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
        regime_confidence=regime_ev.confidence,
        data_confidence=dir_ev.data_confidence,
        vwap=tech.vwap,
        ema_20=tech.ema_20,
        atr=tech.atr,
        support=level_tracker.nearest_support(tech.close),
        resistance=level_tracker.nearest_resistance(tech.close),
        breadth_signal=breadth_signal,
        provider_agreement=provider_agreement,
    )
    repo.save_forecast(forecast.to_dict())

    if breadth_metrics is not None:
        repo.save_breadth_snapshot({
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
        provider_agreement=provider_agreement,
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
        option_stop=None,
        option_target_1=None,
    )
    # Fail closed: no Tracker configured means today's trades and losses are unknown (Codex review of T-020).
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
        },
        "forecast": forecast.to_dict(),
        "risk": {
            "decision": "BLOCKED" if context_blocks else risk_result.decision.value,
            "blocks": list(risk_result.blocks) + context_blocks,
            "reasons": list(risk_result.reasons),
            "warnings": list(risk_result.warnings),
        },
        "provider_agreement": provider_agreement,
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
    """Account-wide daily risk state from the Trade Tracker; None when it cannot be read (risk fails closed)."""
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            response = await client.get(f"{base_url.rstrip('/')}/api/tracker/risk-day")
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError):
        _log.warning("Trade Tracker day state unavailable; new entries blocked")
        return None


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
