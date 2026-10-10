from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from orchestrator.contracts import SetupState

_log = logging.getLogger(__name__)
_IST = ZoneInfo("Asia/Kolkata")
# T-487 (01 D7, P1-14): the restart marker named by the architecture review.
FORECAST_RESET_BY_RESTART = "FORECAST_RESET_BY_RESTART"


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
# States the engine holds as its live setup (evaluate keeps self._current only in these). A stored row in one of
# them means a setup was in progress when the process stopped.
_LIVE_STATES = _VOLATILE_WATCH_STATES | {SetupState.ARMED}


def _parse_ts(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {value!r}")
    return parsed


def _forecast_from_payload(payload: dict) -> CanonicalForecast:
    """Rebuild a live setup from its stored `forecasts.payload_json`. Raises on any missing or malformed field the
    state machine needs (direction, levels, expiry), so a damaged row is reset, never half-restored."""
    direction = payload["direction_candidate"]
    if direction not in ("CE", "PE"):
        raise ValueError(f"direction_candidate {direction!r} is not CE or PE")
    levels = {}
    for name in ("watch_level", "entry_trigger_level", "invalidation_level"):
        value = payload[name]
        if value is None:
            raise ValueError(f"{name} is missing")
        levels[name] = float(value)
    if payload.get("expires_at") is None:
        raise ValueError("expires_at is missing")
    return CanonicalForecast(
        forecast_id=str(payload["forecast_id"]),
        underlying=payload.get("underlying", "NIFTY"),
        direction_candidate=direction,
        created_at=_parse_ts(payload["created_at"]),
        updated_at=_parse_ts(payload["updated_at"]),
        expires_at=_parse_ts(payload["expires_at"]),
        spot_at_creation=float(payload.get("spot_at_creation") or 0.0),
        market_regime=payload.get("market_regime", "UNCERTAIN"),
        data_confidence=payload.get("data_confidence", "LOW"),
        directional_evidence=payload.get("directional_evidence", "WEAK"),
        trade_quality=payload.get("trade_quality", "POOR"),
        technical_evidence=dict(payload.get("technical_evidence") or {}),
        breadth_evidence=dict(payload.get("breadth_evidence") or {}),
        oi_evidence=dict(payload.get("oi_evidence") or {}),
        provider_evidence=dict(payload.get("provider_evidence") or {}),
        support=payload.get("support"),
        resistance=payload.get("resistance"),
        reasons=list(payload.get("reasons") or []),
        conflicts=list(payload.get("conflicts") or []),
        warnings=list(payload.get("warnings") or []),
        status=SetupState(payload["status"]),
        **levels,
    )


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
        # T-487: outcome of the startup restore (None until restore() runs) and the active reset marker. While the
        # marker is set every NO_SETUP forecast carries FORECAST_RESET_BY_RESTART; a freshly established setup
        # clears it.
        self._restart: dict | None = None
        self._reset_marker: dict | None = None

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
        warnings: list[str] = []
        if self._reset_marker is not None:
            warnings.append(
                f"{FORECAST_RESET_BY_RESTART}: setup {self._reset_marker['previous_forecast_id']} "
                f"({self._reset_marker['previous_status']}) was lost in a restart; NO_TRADE until a new setup forms"
            )
        return CanonicalForecast(
            underlying="NIFTY",
            spot_at_creation=close,
            created_at=now,
            updated_at=now,
            market_regime=regime,
            data_confidence=data_confidence,
            warnings=warnings,
            status=SetupState.NO_SETUP,
        )

    def restore(self, stored: dict | None, now: datetime | None = None) -> dict | None:
        """T-487 (01 D7, P1-14): rehydrate the setup state machine from the last stored `forecasts` row.

        * No row, a row from an earlier IST session, or a row in a non-live state: clean start, returns None.
        * A live row (WATCH_CE / WATCH_PE / ARMED) from today's IST session that parses and has not expired:
          restored as the current setup with the same forecast_id, so the next cycle continues it (no re-trigger,
          no missed entry). Returns None.
        * A live row from today that cannot be continued (expired during the outage, or damaged): the engine sets
          the FORECAST_RESET_BY_RESTART marker and stays at NO_SETUP (no trade) until a new setup is established.
          Returns the closed row (status CANCELLED, marker in warnings) for the caller to persist.
        """
        if now is None:
            now = datetime.now(timezone.utc)
        self._restart = {"outcome": "CLEAN_START", "at": now.isoformat(), "previous_forecast_id": None}
        if not stored:
            return None
        status = str(stored.get("status") or "")
        try:
            live = SetupState(status) in _LIVE_STATES
        except ValueError:
            live = False
        if not live:
            return None
        try:
            previous_day = _parse_ts(stored["updated_at"]).astimezone(_IST).date()
        except (KeyError, TypeError, ValueError):
            previous_day = None   # unreadable time: cannot prove it is an old session, so it is reset below
        if previous_day is not None and previous_day != now.astimezone(_IST).date():
            return None   # an earlier session's setup ended with that session

        try:
            forecast = _forecast_from_payload(stored)
        except (KeyError, TypeError, ValueError) as exc:
            reason = f"stored row could not be restored: {exc}"
        else:
            if now < forecast.expires_at:
                self._current = forecast
                self._reset_marker = None
                self._restart = {"outcome": "RESTORED", "at": now.isoformat(),
                                 "previous_forecast_id": forecast.forecast_id, "previous_status": status}
                _log.info("T-487 forecast restored after restart: %s %s", forecast.forecast_id, status)
                return None
            reason = f"setup expired at {forecast.expires_at.isoformat()} during the restart"

        previous_id = str(stored.get("forecast_id") or "unknown")
        self._current = None
        self._reset_marker = {"event": FORECAST_RESET_BY_RESTART, "previous_forecast_id": previous_id,
                              "previous_status": status, "reason": reason, "at": now.isoformat()}
        self._restart = {"outcome": FORECAST_RESET_BY_RESTART, **self._reset_marker}
        _log.warning("%s: setup %s (%s) not restored: %s", FORECAST_RESET_BY_RESTART, previous_id, status, reason)
        closed = dict(stored)
        closed["forecast_id"] = previous_id
        closed["status"] = SetupState.CANCELLED.value
        closed["updated_at"] = now.isoformat()
        closed["warnings"] = [*list(stored.get("warnings") or []), f"{FORECAST_RESET_BY_RESTART}: {reason}"]
        return closed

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
        self._reset_marker = None   # T-487: the setup is re-established from fresh evidence
        return f

    def reset(self) -> None:
        if self._current is not None:
            self._push_history(self._current)
            self._current = None

    def summary_dict(self) -> dict:
        restart = {"restart": self._restart, "reset_marker": self._reset_marker}
        if self._current is None:
            return {"status": SetupState.NO_SETUP.value, "forecast": None, **restart}
        return {
            "status": self._current.status.value,
            "forecast": self._current.to_dict(),
            **restart,
        }


def rehydrate(engine: ForecastEngine, repo: Any, now: datetime | None = None) -> dict | None:
    """T-487: restore `engine` from the last NIFTY `forecasts` row at startup, and persist the closed row when the
    setup had to be reset, so the store and the live engine agree."""
    closed = engine.restore(repo.latest_forecast("NIFTY"), now=now)
    if closed is not None:
        repo.save_forecast(closed)
    return engine.summary_dict()["restart"]
