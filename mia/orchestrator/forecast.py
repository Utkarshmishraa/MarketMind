from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from orchestrator.contracts import SetupState


@dataclass
class CanonicalForecast:
    forecast_id: str = field(default_factory=lambda: str(uuid4()))
    underlying: str = "NIFTY"
    direction_candidate: str = "NEUTRAL"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime | None = None
    spot_at_creation: float = 0.0
    watch_level: float | None = None
    entry_trigger_level: float | None = None
    invalidation_level: float | None = None
    market_regime: str = "UNCERTAIN"
    data_confidence: str = "LOW"
    directional_evidence: str = "WEAK"
    trade_quality: str = "POOR"
    technical_evidence: dict = field(default_factory=dict)
    breadth_evidence: dict = field(default_factory=dict)
    oi_evidence: dict = field(default_factory=dict)
    provider_evidence: dict = field(default_factory=dict)
    support: float | None = None
    resistance: float | None = None
    reasons: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    status: SetupState = SetupState.NO_SETUP

    def to_dict(self) -> dict:
        return {
            "forecast_id": self.forecast_id,
            "underlying": self.underlying,
            "direction_candidate": self.direction_candidate,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "spot_at_creation": self.spot_at_creation,
            "watch_level": self.watch_level,
            "entry_trigger_level": self.entry_trigger_level,
            "invalidation_level": self.invalidation_level,
            "market_regime": self.market_regime,
            "data_confidence": self.data_confidence,
            "directional_evidence": self.directional_evidence,
            "trade_quality": self.trade_quality,
            "technical_evidence": self.technical_evidence,
            "breadth_evidence": self.breadth_evidence,
            "oi_evidence": self.oi_evidence,
            "provider_evidence": self.provider_evidence,
            "support": self.support,
            "resistance": self.resistance,
            "reasons": self.reasons,
            "conflicts": self.conflicts,
            "warnings": self.warnings,
            "status": self.status.value,
        }


_BULLISH_REGIMES = frozenset({"TRENDING_BULLISH", "BREAKOUT_FORMING", "BREAKOUT"})
_BEARISH_REGIMES = frozenset({"TRENDING_BEARISH", "BREAKDOWN_FORMING", "BREAKDOWN"})
_VOLATILE_WATCH_STATES = frozenset(
    {SetupState.WATCHING, SetupState.SETUP_FORMING, SetupState.WATCH_CE, SetupState.WATCH_PE}
)
_ACTIVE_WATCH = frozenset({SetupState.WATCH_CE, SetupState.WATCH_PE})


def _assess_trade_quality(
    direction_strength: str,
    regime_confidence: str,
    provider_agreement: bool,
    breadth_signal: str,
) -> str:
    breadth_confirms = breadth_signal not in ("", "NEUTRAL", "WEAK", "DIVERGING", "CONFLICTING", "INSUFFICIENT", "UNAVAILABLE")
    if (
        direction_strength == "STRONG"
        and regime_confidence == "STRONG"
        and provider_agreement
        and breadth_confirms
    ):
        return "EXCELLENT"
    if direction_strength == "STRONG" and regime_confidence == "MODERATE":
        return "GOOD"
    if direction_strength == "MODERATE" and regime_confidence == "MODERATE":
        return "FAIR"
    return "POOR"


def _build_watch_levels(
    direction: str,
    close: float,
    vwap: float | None,
    support: float | None,
    resistance: float | None,
) -> tuple[float, float, float]:
    if direction == "CE":
        watch_level = resistance if resistance is not None else close * 1.005
        entry_trigger = watch_level * 1.002
        invalidation = vwap if vwap is not None else close * 0.995
    else:
        watch_level = support if support is not None else close * 0.995
        entry_trigger = watch_level * 0.998
        invalidation = vwap if vwap is not None else close * 1.005
    return watch_level, entry_trigger, invalidation


class ForecastEngine:
    def __init__(self) -> None:
        self._current: CanonicalForecast | None = None
        self._history: list[CanonicalForecast] = []

    @property
    def current(self) -> CanonicalForecast | None:
        return self._current

    def _push_history(self, forecast: CanonicalForecast) -> None:
        self._history.append(forecast)
        if len(self._history) > 10:
            self._history = self._history[-10:]

    def _terminate_current(self, status: SetupState, now: datetime) -> None:
        if self._current is not None:
            self._current.status = status
            self._current.updated_at = now
            self._push_history(self._current)
            self._current = None

    def _no_setup_forecast(
        self, close: float, now: datetime, regime: str, data_confidence: str
    ) -> CanonicalForecast:
        return CanonicalForecast(
            underlying="NIFTY",
            spot_at_creation=close,
            created_at=now,
            updated_at=now,
            market_regime=regime,
            data_confidence=data_confidence,
            status=SetupState.NO_SETUP,
        )

    def evaluate(
        self,
        close: float,
        direction_bias: str,
        direction_strength: str,
        regime: str,
        regime_confidence: str,
        data_confidence: str,
        vwap: float | None,
        ema_20: float | None,
        atr: float | None,
        support: float | None,
        resistance: float | None,
        breadth_signal: str,
        provider_agreement: bool,
        now: datetime | None = None,
        source_state: str | None = None,
    ) -> CanonicalForecast:
        # T-409 / U2: with a source state, provider_agreement means "the live source is usable" (AGREE or
        # SINGLE_SOURCE); the wording below never says "providers disagree" when there is only one source.
        if now is None:
            now = datetime.now(timezone.utc)

        hard_clear = (
            direction_bias == "NO_TRADE"
            or regime == "RANGE_BOUND"
            or data_confidence == "LOW"
        )

        regime_invalidates = (
            self._current is not None
            and self._current.status in _VOLATILE_WATCH_STATES
            and regime in ("UNCERTAIN", "RANGE_BOUND")
        )

        if hard_clear or regime_invalidates:
            terminal = SetupState.INVALIDATED if regime_invalidates else SetupState.CANCELLED
            self._terminate_current(terminal, now)
            return self._no_setup_forecast(close, now, regime, data_confidence)

        if (
            self._current is not None
            and self._current.expires_at is not None
            and now >= self._current.expires_at
        ):
            self._terminate_current(SetupState.EXPIRED, now)

        if self._current is not None:
            f = self._current
            f.updated_at = now
            f.support = support
            f.resistance = resistance
            f.market_regime = regime
            f.data_confidence = data_confidence
            f.directional_evidence = direction_strength
            f.technical_evidence = {
                "vwap": vwap,
                "ema_20": ema_20,
                "atr": atr,
                "close": close,
            }
            f.breadth_evidence = {"signal": breadth_signal}
            f.provider_evidence = {"agreement": provider_agreement, "source_state": source_state}

            direction = f.direction_candidate
            inval = f.invalidation_level

            if direction == "CE" and inval is not None and close < inval:
                self._terminate_current(SetupState.INVALIDATED, now)
                return f

            if direction == "PE" and inval is not None and close > inval:
                self._terminate_current(SetupState.INVALIDATED, now)
                return f

            if f.status in _ACTIVE_WATCH:
                et = f.entry_trigger_level
                if et is not None:
                    if direction == "CE":
                        if close > et * 1.003:
                            self._terminate_current(SetupState.CHASE_BLOCKED, now)
                            return f
                        if close > et:
                            f.status = SetupState.ARMED
                            f.expires_at = now + timedelta(minutes=5)
                            return f
                    else:
                        if close < et * 0.997:
                            self._terminate_current(SetupState.CHASE_BLOCKED, now)
                            return f
                        if close < et:
                            f.status = SetupState.ARMED
                            f.expires_at = now + timedelta(minutes=5)
                            return f

            return f

        if data_confidence not in ("PARTIAL", "HIGH"):
            return self._no_setup_forecast(close, now, regime, data_confidence)

        ce_watch = (
            direction_bias == "CE_BIAS"
            and direction_strength in ("MODERATE", "STRONG")
            and regime in _BULLISH_REGIMES
            and regime_confidence != "WEAK"
        )
        pe_watch = (
            direction_bias == "PE_BIAS"
            and direction_strength in ("MODERATE", "STRONG")
            and regime in _BEARISH_REGIMES
            and regime_confidence != "WEAK"
        )

        if not ce_watch and not pe_watch:
            return self._no_setup_forecast(close, now, regime, data_confidence)

        direction = "CE" if ce_watch else "PE"
        watch_level, entry_trigger, inval_level = _build_watch_levels(
            direction, close, vwap, support, resistance
        )
        trade_quality = _assess_trade_quality(
            direction_strength, regime_confidence, provider_agreement, breadth_signal
        )
        state = SetupState.WATCH_CE if direction == "CE" else SetupState.WATCH_PE

        reasons: list[str] = [
            f"{direction_strength} {direction} directional signal",
            f"Regime: {regime}",
        ]
        if source_state == "SINGLE_SOURCE":
            reasons.append("Single live source: Kite")
        elif provider_agreement:
            reasons.append("Providers in agreement")
        warnings: list[str] = []
        if data_confidence == "PARTIAL":
            warnings.append("Data confidence PARTIAL — some signals unavailable")
        conflicts: list[str] = []
        if source_state == "NONE":
            warnings.append("No fresh live price source")
            conflicts.append("NO_FRESH_LIVE_SOURCE")
        elif not provider_agreement:
            warnings.append("Provider disagreement present")
            conflicts.append("PROVIDER_DISAGREEMENT")

        f = CanonicalForecast(
            underlying="NIFTY",
            direction_candidate=direction,
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(minutes=30),
            spot_at_creation=close,
            watch_level=watch_level,
            entry_trigger_level=entry_trigger,
            invalidation_level=inval_level,
            market_regime=regime,
            data_confidence=data_confidence,
            directional_evidence=direction_strength,
            trade_quality=trade_quality,
            technical_evidence={"vwap": vwap, "ema_20": ema_20, "atr": atr, "close": close,
                                # T-364 (D-002): say which basis the invalidation used; VWAP is UNAVAILABLE for an
                                # index (no traded volume), so the level is the fixed close +/- 0.5 % fallback.
                                "invalidation_basis": "VWAP" if vwap is not None else
                                "CLOSE_0.5PCT_FALLBACK (VWAP unavailable: index has no traded volume)"},
            breadth_evidence={"signal": breadth_signal},
            oi_evidence={},
            provider_evidence={"agreement": provider_agreement, "source_state": source_state},
            support=support,
            resistance=resistance,
            reasons=reasons,
            conflicts=conflicts,
            warnings=warnings,
            status=state,
        )
        self._current = f
        return f

    def reset(self) -> None:
        if self._current is not None:
            self._push_history(self._current)
            self._current = None

    def summary_dict(self) -> dict:
        if self._current is None:
            return {"status": SetupState.NO_SETUP.value, "forecast": None}
        return {
            "status": self._current.status.value,
            "forecast": self._current.to_dict(),
        }
