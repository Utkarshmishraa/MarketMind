"""T-2144 (owner 29 Oct 2026: retire the old NIFTY decision engine): the one producer of the NIFTY market context.

The desk watch NIFTY bias, the paper replay labels, the live
regime snapshot the ideas engine stamps on its evidence (idea_store.regime_source) and GET /api/ideas/market/regime
read what this module records. It replaces the retired decision engine's cycle (provider refresh, direction, forecast,
index risk engine, breadth fan-out) with the reads the system already owns:

* NIFTY 5-minute index bars through the one bar path (ideas.bar_source: signal engine 1m bars, else the
  market-data history endpoint); missing closed buckets of today's session are refilled from Kite history once per gap;
* the live regime classifier (ideas.ideas.regime.classify_regime) on the one indicator implementation;
* the NIFTY spot observation and option chain from market-data (ideas.market_client) for the integrity checks;
* key levels (previous session, opening range, day open) from the same bars; the nearest support / resistance are the
  nearest of those levels below / above the close (no other level source is invented).

What the retired engine had and nothing else owns is reported as not available, never estimated: the direction
strength, the forecast state and quality, the 15-minute regime, the 60-minute trend and the NIFTY 50 breadth.

Time-aware (owner 24 Oct): the cadence follows the one session owner (shared.session through MarketSessionEngine):
every ``interval`` seconds while the index session is live, every ``preopen_interval`` seconds in the pre-open, and
nothing outside the session (the last recorded context is served, labelled by the card as the last session's).
Information only: no alert path, no approval, no order (U1 / D-007).
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import httpx

import market_rates
from ideas import bar_source, data_integrity, nifty_context
from ideas import clock as clk
from ideas.candles import CandleManager
from ideas.ideas.regime import classify_regime
from ideas.indicators import compute_snapshot
from ideas.instruments import get_registry
from ideas.market_client import ProviderError
from ideas.session import MarketSession, MarketSessionEngine
from shared.contracts.numeric import env_float

_log = logging.getLogger(__name__)

CALLER = "nifty_context"
LIVE_SESSIONS = frozenset({MarketSession.ACTIVE, MarketSession.LATE_SESSION, MarketSession.CLOSING})
HISTORY_MINUTES = 14 * 24 * 60          # the retained 5m window (continuous EMA200; T-369 / C-001)
_STEP = timedelta(minutes=5)
SOURCE_STATE = {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"],
                "label": "Kite via the market-data service (one live source; Insight is Kite-derived, not independent)"}
NOT_AVAILABLE = "not available (T-2144: the retired NIFTY engine was its only source)"


def enabled() -> bool:
    """NIFTY_CONTEXT_ENABLED (default true; the unit-test harness turns it off so no test app reads market data)."""
    return os.getenv("NIFTY_CONTEXT_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


def nifty_token() -> int:
    inst = get_registry().get("NIFTY")
    return inst.zerodha_token if inst and inst.zerodha_token else 256265


# ── pure parts (fixtures in, payload out) ───────────────────────────────────────────────────────────────────────────

def regime_dict(tech: Any) -> dict[str, Any]:
    """The live regime snapshot of the closed 5m bars (no breadth vote: its fan-out retired with the engine)."""
    ev = classify_regime(close=tech.close, ema_20=tech.ema_20, ema_50=tech.ema_50, ema_200=tech.ema_200,
                         supertrend_direction=tech.supertrend_direction,
                         supertrend_crossover=tech.supertrend_crossover, rsi=tech.rsi, vwap=None, atr=tech.atr,
                         atr_pct=tech.atr_pct, breadth_signal="UNAVAILABLE")
    return {"instrument": "NIFTY", "regime": ev.regime.value, "confidence": ev.confidence,
            "trend_score": ev.trend_score, "volatility_category": ev.volatility_category,
            "ema_alignment": ev.ema_alignment, "supertrend_signal": ev.supertrend_signal,
            "price_vs_vwap": ev.price_vs_vwap, "rsi_zone": ev.rsi_zone, "breadth_signal": "UNAVAILABLE",
            "reasons": list(ev.reasons), "conflicts": list(ev.conflicts),
            "source": "ideas.ideas.regime.classify_regime on Kite NIFTY 5-minute index bars"}


def day_high_facts(session_candles: list) -> dict[str, Any] | None:
    """T-4020 (owner 17 Nov 12:47: "is nifty market trend still up and valid?" while NIFTY sat 47 points under its
    12:00 high): words-only facts stored beside the regime snapshot, from the same closed 5-minute bars of today's
    session it is classified on: the day's high so far and when, the last close, how far the close is under the high,
    and the usual 15-minute range = the median high-low span of today's finished 15-minute spans (three 5-minute bars
    each, counted from the session's first bar). UNCALIBRATED: "off the high by more than the usual 15-minute range" is
    a chosen words rule; it never changes the regime verdict, a gate or an alert. None without a bar."""
    bars = sorted((c for c in session_candles or [] if c is not None), key=lambda c: c.open_time)
    if not bars:
        return None
    top = max(bars, key=lambda c: (c.high, -c.open_time.timestamp()))   # the first bar that made the high
    span, spans = timedelta(minutes=15), {}
    for c in bars:
        spans.setdefault((c.open_time - bars[0].open_time) // span, []).append(c)
    ranges = sorted(max(c.high for c in group) - min(c.low for c in group)
                    for group in spans.values() if len(group) * _STEP == span)
    usual = None
    if ranges:
        mid = len(ranges) // 2
        usual = ranges[mid] if len(ranges) % 2 else (ranges[mid - 1] + ranges[mid]) / 2
    last = bars[-1].close
    return {"day_high": round(top.high, 2), "day_high_at": top.open_time.isoformat(), "last_close": round(last, 2),
            "last_close_at": bars[-1].open_time.isoformat(), "off_high_pts": round(top.high - last, 2),
            "usual_15m_range": None if usual is None else round(usual, 2), "spans_15m": len(ranges),
            "status": "UNCALIBRATED",
            "basis": "today's closed 5-minute NIFTY bars: the day's high so far, the last close, and the median "
                     "high-low range of today's finished 15-minute spans"}


def nearest_levels(levels: dict, close: float) -> tuple[float | None, float | None]:
    """(nearest support below the close, nearest resistance above it) among the card's own key levels."""
    values: list[float] = []
    prev = levels.get("previous_day") or {}
    values += [prev.get(k) for k in ("high", "low", "close")]
    rng = levels.get("opening_range") or {}
    values += [rng.get("high"), rng.get("low"), levels.get("day_open")]
    real = [float(v) for v in values if nifty_context.real(v)]
    below = [v for v in real if v < close]
    above = [v for v in real if v > close]
    return (max(below) if below else None), (min(above) if above else None)


def spot_observation(indices: Any) -> tuple[float | None, str | None]:
    """NIFTY's last price and source timestamp from market-data's index strip (None, None when absent)."""
    rows = (indices or {}).get("indices") if isinstance(indices, dict) else None
    for row in rows or []:
        if isinstance(row, dict) and str(row.get("symbol") or "").upper() == "NIFTY":
            last = row.get("last")
            return (float(last) if nifty_context.real(last) else None), row.get("timestamp")
    return None, None


def build_context(*, closed: list, now: datetime, session_open: datetime, regime: dict, atr: float | None,
                  integrity: dict, notes: list[str]) -> dict:
    """The recorded context payload (nifty_context.build_payload) from the closed bars and their regime."""
    close = closed[-1].close
    levels = nifty_context.key_levels(closed, now, session_open, atr=atr)
    support, resistance = nearest_levels(levels, close)
    levels.update(nearest_support=support, nearest_resistance=resistance)
    return nifty_context.build_payload(
        now=now, summary_block=nifty_context.summary(close=close, regime=regime, support=support,
                                                     resistance=resistance),
        levels=levels, integrity=integrity, source_state=SOURCE_STATE, risk_notes=notes)


# ── bars (the one bar path) ─────────────────────────────────────────────────────────────────────────────────────────

async def refresh_closed(candles: CandleManager, now: datetime, *, http_client: httpx.AsyncClient | None) -> int:
    """T-1176: bring the retained NIFTY 5m buffer up to ``now`` asking only for bars after its last closed one (the
    whole window only while the buffer is empty). No request while no new bar can have closed. Raises on a failed
    read (the caller records nothing: fail closed)."""
    closed = candles.buffer("5m").closed(1)
    if closed:
        last = closed[-1]
        if now < last.close_time + _STEP:
            return 0
        start = last.open_time + _STEP
    else:
        start = now - timedelta(minutes=HISTORY_MINUTES)
    got = await bar_source.read_candles(nifty_token(), "5m", start, now,
                                        history=bar_source.insight_history(http_client),
                                        engine=bar_source.default_engine(), client=http_client, caller=CALLER)
    candles.update(got, "5m")
    return len(got)


# T-1130 (22 Oct live): a bucket the incremental read did not return became a permanent hole and CANDLE_CONTINUITY
# failed for the rest of the day. A missing closed bucket of today's session is refilled from the closed 5-minute
# history (market-data, the one Kite history gateway with the shared limiter; never the engine), once per gap, with
# a back-off after a failed refill.
REFILL_SOURCE = "KITE_HISTORY_REFILL"
REFILL_BACKOFF_S = (30.0, 60.0, 120.0, 300.0)   # UNCALIBRATED: retry spacing after failed refills of one gap
_REFILL_STATE: dict[datetime, tuple[int, float]] = {}   # first missing bucket open -> (failures, next try monotonic)


def missing_session_buckets(closed: list, session_open: datetime, session_close: datetime | None, now: datetime,
                            step: timedelta = _STEP) -> list[datetime]:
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


async def refill_session_gaps(candles: CandleManager, session_open: datetime, session_close: datetime | None,
                              now: datetime, *, http_client: httpx.AsyncClient | None,
                              clock: Callable[[], float] = clk.monotonic) -> dict[str, Any]:
    """Refill missing closed 5m buckets of today's session from Kite history; returns
    ``{"missing": [...], "refilled": [...], "failed": reason | None, "retry_in_s": float | None}``."""
    missing = missing_session_buckets(candles.closed_history("5m"), session_open, session_close, now)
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
    try:   # the one bar path with the engine left out: the engine's answer is what left the gap
        fetched = await bar_source.read_candles(nifty_token(), "5m", missing[0], missing[-1] + _STEP,
                                                history=bar_source.insight_history(http_client), engine=None,
                                                client=http_client)
        wanted = set(missing)
        bars = [dataclasses.replace(c, source=REFILL_SOURCE) for c in fetched if c.is_closed and c.open_time in wanted]
        reason = None if len(bars) == len(missing) else (
            f"Kite history returned {len(bars)} of {len(missing)} missing bucket(s)")
    except Exception as exc:   # noqa: BLE001 - any failure leaves the gap and the check fails closed with this reason
        bars, reason = [], f"Kite history refill failed ({type(exc).__name__}: {exc})"
    candles.update(bars, "5m")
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


def annotate_refill(integrity: dict[str, Any], refill: dict[str, Any] | None) -> None:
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


# ── the producer ────────────────────────────────────────────────────────────────────────────────────────────────────

class NiftyContextSource:
    """Records one NIFTY context (and the live regime snapshot) per refresh; ``loop`` runs it on market time."""

    def __init__(self, settings: Any, repo: Any, market: Any, *, candles: CandleManager | None = None,
                 sessions: MarketSessionEngine | None = None,
                 beat: Callable[[], None] | None = None, report: Callable[[BaseException | None], None] | None = None,
                 sleep: Callable[[float], Awaitable[None]] | None = None,
                 after_refresh: Callable[[], Awaitable[None]] | None = None) -> None:
        self.settings, self.repo, self.market = settings, repo, market
        self.candles = candles or CandleManager()
        self.sessions = sessions or MarketSessionEngine()
        self.beat = beat or (lambda: None)
        self.report = report or (lambda error=None: None)
        self.sleep = sleep or clk.sleep
        # T-289 ADR-11: the config snapshot check rode on the retired decision cycle; it now runs after each refresh
        self.after_refresh = after_refresh
        self.interval = env_float("NIFTY_CONTEXT_INTERVAL_SECONDS", 30.0)
        self.preopen_interval = env_float("NIFTY_CONTEXT_PREOPEN_INTERVAL_SECONDS", 60.0)
        self.idle_poll = env_float("NIFTY_CONTEXT_IDLE_POLL_SECONDS", 15.0)
        self._lock = asyncio.Lock()
        self.state: dict[str, Any] = {"runs": 0, "last_run_at": None, "last_error": None, "session": None,
                                      "idle_reason": None, "next_run_at": None, "consecutive_errors": 0}

    def interval_for(self, session: MarketSession) -> float | None:
        if session in LIVE_SESSIONS:
            return self.interval
        if session == MarketSession.PRE_MARKET:
            return self.preopen_interval
        return None

    def status(self) -> dict[str, Any]:
        return {"interval_seconds": self.interval, "preopen_interval_seconds": self.preopen_interval, **self.state}

    async def refresh(self) -> dict | None:
        """One context: bars -> indicators -> regime -> integrity -> recorded payload. None (nothing recorded) when the
        bars cannot be read or are too few: the card then keeps the last recorded context with its age."""
        async with self._lock:   # single flight: a second caller waits for the running refresh
            return await self._refresh()

    async def _refresh(self) -> dict | None:
        now = clk.now()
        client = getattr(self.market, "client", None)
        try:
            await refresh_closed(self.candles, now, http_client=client)
        except Exception as exc:   # noqa: BLE001 - fail closed: never a context on the retained (stale) bars
            _log.warning("nifty_context_bars_failed error=%s", type(exc).__name__)
            raise
        day = now.astimezone(clk.IST).date()
        session_open = self.sessions.session_open_time(day, any_day=True)   # F1: the era's open on any day
        refill = None
        if self.sessions.is_market_open_today(day) and now >= session_open:
            try:
                session_close = self.sessions.session_close_time(day)
            except ValueError:
                session_close = None
            refill = await refill_session_gaps(self.candles, session_open, session_close, now, http_client=client)
        closed = self.candles.closed_history("5m")
        if len(closed) < 5:
            return None
        session_candles = [c for c in closed if c.open_time >= session_open]
        tech = compute_snapshot(closed, "NIFTY", session_candles=session_candles)
        if tech is None:
            return None
        regime = regime_dict(tech)
        regime["day_range"] = day_high_facts(session_candles)   # T-4020: words-only, never part of the verdict
        await asyncio.to_thread(self.repo.save_regime_snapshot, regime)
        spot, spot_at, chain = None, None, None
        try:
            spot, spot_at = spot_observation(await self.market.fetch_kite_indices())
        except (ProviderError, ValueError) as exc:
            _log.info("nifty_context_spot_unavailable reason=%s", exc)
        try:
            chain = await self.market.fetch_insight_options(symbol="NIFTY")
        except (ProviderError, ValueError) as exc:
            _log.info("nifty_context_chain_unavailable reason=%s", exc)
        integrity = data_integrity.run_checks(
            now=clk.now(), spot_price=spot if spot is not None else tech.close, spot_observed_at=spot_at, chain=chain,
            atm_strike=chain.get("atm_strike") if isinstance(chain, dict) else None, session_candles=session_candles,
            session_open=session_open, freshness_seconds=float(getattr(self.settings, "freshness_seconds", 60)),
            rate=market_rates.risk_free_rate())
        annotate_refill(integrity, refill)
        notes = [f"DATA_INTEGRITY_{name}" for name in integrity["failed"]]
        context = build_context(closed=closed, now=now, session_open=session_open, regime=regime, atr=tech.atr,
                                integrity=integrity, notes=notes)
        await asyncio.to_thread(self.repo.save_nifty_context, context)
        return context

    async def loop(self) -> None:
        """Supervisor worker: refresh on market time; a failed refresh is reported and retried next tick."""
        if not enabled():
            self.state["idle_reason"] = "disabled (NIFTY_CONTEXT_ENABLED=false)"
            while True:                       # stay alive and beating so the supervisor sees a healthy worker
                self.beat()
                await self.sleep(60)
        while True:
            self.beat()
            session = self.sessions.current_session(clk.now())
            self.state["session"] = session.value
            interval = self.interval_for(session)
            if interval is None:
                self.state.update(idle_reason=f"market session {session.value}: no NIFTY context outside the session",
                                  next_run_at=None)
                await self.sleep(self.idle_poll)
                continue
            self.state["idle_reason"] = None
            started = clk.monotonic()
            try:
                await self.refresh()
                if self.after_refresh is not None:
                    await self.after_refresh()
                self.state.update(runs=self.state["runs"] + 1, last_run_at=clk.now().isoformat(), last_error=None,
                                  consecutive_errors=0)
                self.report(None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:   # noqa: BLE001 - recorded and retried next tick, never fatal
                self.state.update(last_error=f"{type(exc).__name__}: {exc}"[:300],
                                  consecutive_errors=self.state["consecutive_errors"] + 1)
                _log.warning("nifty_context_refresh_failed error=%s", type(exc).__name__,
                             extra={"error_class": type(exc).__name__})
                self.report(exc)
            wait = max(1.0, interval - (clk.monotonic() - started))
            self.state["next_run_at"] = (clk.now() + timedelta(seconds=wait)).astimezone(timezone.utc).isoformat()
            await self.sleep(wait)
