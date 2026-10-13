"""Point-in-time underlying replay; never invents option fills or missing evidence."""
from datetime import date, datetime
from hashlib import sha256
import json
from zoneinfo import ZoneInfo
from typing import Literal

from pydantic import BaseModel, Field, model_validator
import market_schedule
from orchestrator.candles import Candle
from orchestrator.indicators import compute_snapshot
from orchestrator.regime import classify_regime

IST = ZoneInfo("Asia/Kolkata")


def _index_minutes(day: date) -> tuple[int, int] | None:
    """(open, close) of the published index's continuous session in minutes after midnight IST (T-360 schedule):
    09:15-15:30 before 3 Aug 2026, 09:15-15:15 since (the index is frozen during the closing auction and its 15:29 bar
    carries the official close published after 15:30: never replayed as known, D-X2)."""
    w = market_schedule.load().window(day, "INDEX")
    return (w[0].hour * 60 + w[0].minute, w[1].hour * 60 + w[1].minute) if w else None


def broader_context(candles: list[Candle], as_of: datetime):
    """Aggregate only complete contiguous bars anchored to the NSE session open."""
    from datetime import timedelta
    output = {}
    for minutes in (15, 60):
        groups = {}
        for candle in candles:
            local = candle.open_time.astimezone(IST)
            window = _index_minutes(local.date())
            if window is None:
                continue
            elapsed = local.hour*60+local.minute - window[0]
            if elapsed < 0 or elapsed >= window[1] - window[0] or candle.close_time > as_of:
                continue
            key = (local.date(), elapsed // minutes)
            groups.setdefault(key, []).append(candle)
        aggregated = []
        for group in groups.values():
            if len(group) != minutes//5:
                continue
            if any(a.close_time != b.open_time for a,b in zip(group,group[1:])):
                continue
            first,last=group[0],group[-1]
            if last.close_time-first.open_time != timedelta(minutes=minutes):
                continue
            aggregated.append(Candle(first.open_time,last.close_time,first.open,
                max(c.high for c in group),min(c.low for c in group),last.close,
                sum(c.volume for c in group),True,f"{minutes}m"))
        session = [c for c in aggregated if c.open_time.astimezone(IST).date()==as_of.astimezone(IST).date()]
        tech = compute_snapshot(aggregated,"NIFTY",session_candles=session)
        output[f"{minutes}m"] = {"closed_bars":len(aggregated),
            "as_of":aggregated[-1].close_time.isoformat() if aggregated else None,
            "ema_20":tech.ema_20 if tech else None,
            "ema_44":tech.ema_44 if tech else None,
            "ema_200":tech.ema_200 if tech else None,
            "trend":("ABOVE_EMA20" if tech.close > tech.ema_20 else "BELOW_EMA20") if tech and tech.ema_20 else "INSUFFICIENT",
            "warmup_complete":len(aggregated)>=200}
    today=as_of.astimezone(IST).date()
    prior=[c for c in candles if c.close_time<=as_of and c.open_time.astimezone(IST).date()<today]
    previous_date=max((c.open_time.astimezone(IST).date() for c in prior),default=None)
    previous=[c for c in prior if c.open_time.astimezone(IST).date()==previous_date]
    output["previous_session"]={"date":str(previous_date) if previous_date else None,
        "high":max((c.high for c in previous),default=None),
        "low":min((c.low for c in previous),default=None),
        "close":previous[-1].close if previous else None}
    return output


class ReplayBar(BaseModel):
    open_time: datetime
    close_time: datetime
    open: float = Field(gt=0, allow_inf_nan=False)
    high: float = Field(gt=0, allow_inf_nan=False)
    low: float = Field(gt=0, allow_inf_nan=False)
    close: float = Field(gt=0, allow_inf_nan=False)
    volume: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_bar(self):
        if any(t.tzinfo is None for t in (self.open_time, self.close_time)):
            raise ValueError("Replay timestamps require timezone")
        if (self.close_time-self.open_time).total_seconds() != 300:
            raise ValueError("Replay currently requires 5-minute candles")
        if self.low > min(self.open,self.close) or self.high < max(self.open,self.close) or self.low > self.high:
            raise ValueError("Invalid OHLC ordering")
        return self


class ReplayRequest(BaseModel):
    underlying: Literal["NIFTY"] = "NIFTY"
    session_date: date
    candles: list[ReplayBar] = Field(min_length=1, max_length=3000)


class KiteReplayRequest(BaseModel):
    session_date: date


async def fetch_replay_session(client, settings, session_date: date):
    from datetime import timedelta, time, timezone
    from orchestrator.candles import fetch_zerodha_candles
    from orchestrator.instruments import get_registry
    now = datetime.now(timezone.utc)
    if session_date > now.astimezone(IST).date():
        raise ValueError("Cannot replay a future session")
    from orchestrator.config import current_kite_credentials
    api_key, access_token = current_kite_credentials(settings)
    if not api_key or not access_token:
        raise ValueError("Kite credentials are not configured")
    instrument = get_registry().get("NIFTY")
    if not instrument or not instrument.zerodha_token:
        raise ValueError("Canonical NIFTY token is unavailable")
    start = market_schedule.fetch_start(session_date - timedelta(days=14))   # T-492: open from the schedule
    window = _index_minutes(session_date)
    if window is None:
        raise ValueError(f"No session schedule row covers {session_date.isoformat()}")
    end = min(datetime.combine(session_date, time(window[1] // 60, window[1] % 60), IST), now)
    candles = await fetch_zerodha_candles(client=client,
        api_base=settings.zerodha_api_base_url, api_key=api_key,
        access_token=access_token, instrument_token=instrument.zerodha_token,
        interval="5m", from_dt=start, to_dt=end)
    bars = [ReplayBar(open_time=c.open_time, close_time=c.close_time,
        open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume)
        for c in candles if c.is_closed and c.close_time <= end]
    if not any(b.open_time.astimezone(IST).date() == session_date for b in bars):
        raise ValueError("No closed session candles returned; check session date, Kite access and provider availability")
    return ReplayRequest(session_date=session_date, candles=bars)


def replay_day(
    request: ReplayRequest,
    recorded_decisions: list[dict],
    evidence_by_id: dict[str, dict | None] | None = None,
):
    evidence_by_id = evidence_by_id or {}

    def evidence_reference(decision: dict) -> dict:
        bundle_id = decision.get("evidence_bundle_id")
        bundle = evidence_by_id.get(str(bundle_id)) if bundle_id else None
        if not isinstance(bundle, dict):
            return {"status": "BUNDLE_NOT_FOUND", "bundle_id": bundle_id}
        return {
            "status": "BUNDLE_LINKED_NOT_REPLAYED",
            "bundle_id": bundle_id,
            "schema_version": bundle.get("schema_version"),
            "methodology_version": bundle.get("methodology_version"),
            "code_commit": bundle.get("code_commit"),
            "config_id": bundle.get("config_id"),
            "analysis_captured": isinstance(bundle.get("analysis"), dict),
        }

    bars = request.candles
    if any(a.close_time > b.open_time for a,b in zip(bars,bars[1:])):
        raise ValueError("Candles must be ordered, unique and non-overlapping")
    rows, prefix = [], []
    previous_time = None
    for bar in bars:
        candle = Candle(bar.open_time, bar.close_time, bar.open, bar.high,
                        bar.low, bar.close, bar.volume, True, "5m")
        prefix.append(candle)
        local = bar.open_time.astimezone(IST)
        if local.date() != request.session_date:
            continue
        window = _index_minutes(local.date())
        if window is None or not (window[0] <= local.hour*60+local.minute < window[1]):
            continue
        session = [c for c in prefix if c.open_time.astimezone(IST).date() == request.session_date]
        tech = compute_snapshot(prefix, "NIFTY", session_candles=session)
        regime = None
        if tech:
            regime = classify_regime(tech.close, tech.ema_20, tech.ema_44, tech.ema_200,
                tech.supertrend_direction, tech.supertrend_crossover, tech.rsi,
                tech.vwap, tech.atr, tech.atr_pct, timestamp=bar.close_time)
        matched = [d for d in recorded_decisions
            if (previous_time or bar.open_time) < datetime.fromisoformat(d["created_at"]) <= bar.close_time]
        rows.append({"timestamp": bar.close_time.isoformat(), "spot": bar.close,
            "broader_context": broader_context(prefix, bar.close_time),
            "regime": regime.regime.value if regime else "UNCERTAIN",
            "warmup_complete": len(prefix) >= 200,
            "recorded_decisions": [{"decision_id":d["decision_id"],"decision":d["decision"],
                "created_at": d["created_at"], "reasons":d.get("reasons",[]),
                "evidence": evidence_reference(d)} for d in matched],
            "trade_eligibility": "UNVERIFIED",
            "blocks": ["OPTION_HISTORY_MISSING", "PROVIDER_HISTORY_MISSING", "BREADTH_HISTORY_MISSING"],
            "candle": bar.model_dump(mode="json")})
        previous_time = bar.close_time
    content = request.model_dump(mode="json")
    return {"report_id":sha256(json.dumps(content,sort_keys=True).encode()).hexdigest(),
        "version":"underlying-replay-v2", "timeframes":{"setup":"5m","context":["15m","60m","previous_session"]}, "session_date":str(request.session_date),
        "underlying":"NIFTY", "mode":"REPLAY", "timeline":rows,
        "summary":{"candles_replayed":len(rows),
            "recorded_alerts":sum(d["decision"] in {"ALERT_CE","ALERT_PE"} for d in recorded_decisions),
            "evidence_bundles_linked":sum(
                evidence_reference(d)["status"] == "BUNDLE_LINKED_NOT_REPLAYED"
                for d in recorded_decisions
            ),
            "evidence_bundles_missing":sum(
                evidence_reference(d)["status"] == "BUNDLE_NOT_FOUND"
                for d in recorded_decisions
            ),
            "warmup_incomplete_bars":sum(not r["warmup_complete"] for r in rows)},
        "limitations":["Underlying-only diagnostics; no option P&L or proven missed trades.",
            "Trade eligibility and latency attribution require original point-in-time evidence.",
            "Current deterministic indicator/regime code is used; historical rule versions are not reconstructed."]}
