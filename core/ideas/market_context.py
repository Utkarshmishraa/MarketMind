"""Market context for the Orchestrator page (R-089 / T-314): the Insight analytics condensed for one underlying.

INFORMATION ONLY. It never approves, blocks, alerts or orders anything and nothing it returns feeds a decision.
All numbers come from the Kite-built Insight data service (loopback :8004) with their source and timestamp; wall
distances and hint rules come from config/market_context.yaml (UNCALIBRATED). T-906 (SSOT-05): the PCR band is the ONE
Market Insight band (config/insight_signals.yaml votes, home shared.contracts.pcr_band; UNCALIBRATED, inclusive).
Optional blocks (confluence, ATR) are simply omitted when their source does not answer a usable payload: nothing is
estimated or invented.

GET /api/ideas/market-context?symbol=NIFTY[&side=CE|PE&action=BUY|SELL[&strike=22500]]
Never raises on upstream trouble: the answer is {"available": false, "reason": ...} instead.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import weakref
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi import APIRouter, Query

from shared.contracts import market_data_client, same_bet
from shared.contracts import pcr_band as pcr_band_rule   # T-3004: the one PCR band, no market_data import

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "market_context.yaml"
CONFIG_ENV = "MARKET_CONTEXT_CONFIG"
INSIGHT_ENV, ENGINE_ENV = market_data_client.BASE_URL_ENV, "SIGNAL_ENGINE_URL"   # T-2643: the env name from its one owner
CALLER = "orchestrator-market-context"   # T-1620: the X-MarketMind-Caller tag of this module's reads
import shared.session
from ideas import clock as clk
from ideas.clock import IST   # the one IST zone of the decisions engine (no second constant)
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
BUILDUP_LABEL = {"LONG_BUILDUP": "Long build-up", "SHORT_BUILDUP": "Short build-up",
                 "LONG_UNWINDING": "Long unwinding", "SHORT_COVERING": "Short covering"}
# What each build-up means for the underlying, per option side (call writing is bearish, put writing bullish).
BUILDUP_BIAS = {("CE", "LONG_BUILDUP"): "BULLISH", ("CE", "SHORT_COVERING"): "BULLISH",
                ("CE", "SHORT_BUILDUP"): "BEARISH", ("CE", "LONG_UNWINDING"): "BEARISH",
                ("PE", "SHORT_BUILDUP"): "BULLISH", ("PE", "LONG_UNWINDING"): "BULLISH",
                ("PE", "LONG_BUILDUP"): "BEARISH", ("PE", "SHORT_COVERING"): "BEARISH"}
DEFAULTS: dict[str, Any] = {
    "insight_url": None, "engine_url": None, "timeout_seconds": 10.0, "engine_timeout_seconds": 1.5, "cache_seconds": 15,
    "serve_while_refreshing_seconds": 0, "warm_interval_seconds": 60, "warm_lead_minutes": 0, "stale_after_seconds": 180, "live_sources": ["KITE_LIVE", "NSE_LIVE", "FYERS_LIVE"],
    "writer_pressure": {"dominance_pct": 55},
    "walls": {"near_wall_pct": 0.3, "atr_timeframe": "15m"}, "buildup": {"atm_strikes_each_side": 2},
    "hint": {"aligned_min_score": 2, "conflicting_max_score": -1, "wall_veto": True,
             "factors": ["pcr", "writer_pressure", "wall", "strike_vs_wall", "confluence"]},
}


def _real(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in (over or {}).items():
        out[key] = _merge(base[key], value) if isinstance(base.get(key), dict) and isinstance(value, dict) else value
    return out


def load_config(path: Path | str | None = None) -> dict:
    """config/market_context.yaml over the documented defaults; an unreadable file falls back to the defaults."""
    target = Path(path or os.environ.get(CONFIG_ENV) or CONFIG_PATH)
    try:
        loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        loaded = {}
    return _merge(DEFAULTS, loaded if isinstance(loaded, dict) else {})


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)


# ── pure condensing helpers (tested with fixture payloads) ───────────────────────────────────────────────────────────

def pcr_cut_offs() -> tuple[float, float]:
    """T-906 (SSOT-05, lead decision 17 Oct 2026): the one PCR band of MarketMind is Market Insight's (votes
    pcr_bullish_above / pcr_bearish_below in config/insight_signals.yaml, fallback PCR_BAND), read through the one
    shared reader (T-3004: shared.contracts.pcr_band, no market-data package in this process) so the Desk and Market
    Insight can never label the same PCR differently. UNCALIBRATED: no primary source publishes PCR cut-offs."""
    return pcr_band_rule.cut_offs()


def pcr_band(pcr: Any, cfg: dict | None = None) -> dict | None:
    """Inclusive like Market Insight's vote_band: >= bullish_above is put-heavy, <= bearish_below is call-heavy."""
    if not _real(pcr):
        return None
    hi, lo = pcr_cut_offs()
    vote = pcr_band_rule.vote_band(pcr, hi, lo)
    band, bias = {1: ("PUT_HEAVY", "BULLISH"), -1: ("CALL_HEAVY", "BEARISH")}.get(vote, ("BALANCED", "NEUTRAL"))
    return {"value": round(float(pcr), 3), "band": band, "bias": bias, "bullish_above": hi, "bearish_below": lo,
            "inclusive": True, "status": "UNCALIBRATED", "source": "config/insight_signals.yaml votes (one band with Market Insight)"}


def writer_pressure(block: Any, cfg: dict) -> dict | None:
    if not isinstance(block, dict):
        return None
    call, put = block.get("call_writer_pressure_pct"), block.get("put_writer_pressure_pct")
    if not (_real(call) and _real(put)):
        return None
    limit = cfg["writer_pressure"]["dominance_pct"]
    if call >= limit:
        dominant, bias = "CALL_WRITERS", "BEARISH"
    elif put >= limit:
        dominant, bias = "PUT_WRITERS", "BULLISH"
    else:
        dominant, bias = "BALANCED", "NEUTRAL"
    return {"call_pct": call, "put_pct": put, "dominant": dominant, "bias": bias}


def _wall(spot: Any, strike: Any, oi: Any, atr: Any) -> dict | None:
    if not _real(strike):
        return None
    out: dict[str, Any] = {"strike": strike, "oi": oi if _real(oi) else None}
    if _real(spot) and spot > 0:
        points = float(strike) - float(spot)
        out["distance_pts"] = round(points, 2)
        out["distance_pct"] = round(points / spot * 100, 3)     # signed: negative = the wall is below spot
        if _real(atr) and atr > 0:
            out["distance_atr"] = round(points / atr, 2)
    return out


def walls(analytics: dict, spot: Any, atr: Any) -> dict:
    block = analytics.get("walls") if isinstance(analytics.get("walls"), dict) else {}
    return {"support": _wall(spot, block.get("support_strike"), block.get("support_oi"), atr),
            "resistance": _wall(spot, block.get("resistance_strike"), block.get("resistance_oi"), atr)}


def _strike_rows(chain: Any) -> list[dict]:
    rows = []
    for row in (chain.get("strikes") if isinstance(chain, dict) else None) or []:
        if isinstance(row, dict) and _real(row.get("strikePrice")):
            rows.append(row)
    return sorted(rows, key=lambda r: r["strikePrice"])


def _oi(row: dict, side: str) -> float:
    leg = row.get(side)
    value = leg.get("openInterest") if isinstance(leg, dict) else None
    return float(value) if _real(value) and value > 0 else 0.0


def max_pain(chain: Any) -> float | None:
    """The strike at which writers pay out least at expiry: min over K of sum(CE OI * max(0, K - s)) + sum(PE OI * max(0, s - K))."""
    rows = _strike_rows(chain)
    if len(rows) < 3 or not any(_oi(r, "CE") or _oi(r, "PE") for r in rows):
        return None
    best, best_pay = None, None
    for cand in rows:
        k = cand["strikePrice"]
        pay = sum(_oi(r, "CE") * max(0.0, k - r["strikePrice"]) + _oi(r, "PE") * max(0.0, r["strikePrice"] - k) for r in rows)
        if best_pay is None or pay < best_pay:
            best, best_pay = k, pay
    return best


def classify_buildup(price_change: Any, oi_change: Any) -> str | None:
    if not (_real(price_change) and _real(oi_change)) or price_change == 0 or oi_change == 0:
        return None
    if oi_change > 0:
        return "LONG_BUILDUP" if price_change > 0 else "SHORT_BUILDUP"
    return "SHORT_COVERING" if price_change > 0 else "LONG_UNWINDING"


def atm_buildup(chain: Any, atm: Any, cfg: dict) -> dict | None:
    """Per side (CE / PE) over ATM +/- N strikes: premium change and OI change summed, then classified."""
    rows = _strike_rows(chain)
    if not rows or not _real(atm):
        return None
    n = int(cfg["buildup"]["atm_strikes_each_side"])
    from shared.contracts.strikes import atm_from_strikes   # T-964: the one ATM tie rule (equidistant -> higher strike)

    centre_strike = atm_from_strikes(atm, [r["strikePrice"] for r in rows])
    centre = next(i for i, r in enumerate(rows) if float(r["strikePrice"]) == centre_strike)
    window = rows[max(0, centre - n): centre + n + 1]
    out: dict[str, Any] = {"strikes": [r["strikePrice"] for r in window]}
    for side in ("CE", "PE"):
        price = oi = 0.0
        seen = False
        for row in window:
            leg = row.get(side)
            if not isinstance(leg, dict) or not (_real(leg.get("change")) and _real(leg.get("changeinOpenInterest"))):
                continue
            price += leg["change"]
            oi += leg["changeinOpenInterest"]
            seen = True
        kind = classify_buildup(price, oi) if seen else None
        out[side.lower()] = {"class": kind, "label": BUILDUP_LABEL.get(kind), "oi_change": int(oi) if seen else None,
                             "premium_change": round(price, 2) if seen else None,
                             "bias": BUILDUP_BIAS.get((side, kind), "NEUTRAL") if kind else None}
    return out if (out["ce"]["class"] or out["pe"]["class"]) else None


_BIAS_KEYS = ("bias", "overall_bias", "signal", "direction", "label", "verdict")
_SCORE_KEYS = ("score", "confluence_score", "total_score", "net_score", "total")


def _bias_word(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    upper = value.strip().upper()
    return "BULLISH" if "BULL" in upper else "BEARISH" if "BEAR" in upper else "NEUTRAL" if "NEUTRAL" in upper else upper[:24]


def confluence(payload: Any) -> dict | None:
    """Bias / score / components from the Insight confluence payload, or None when it is not a usable answer."""
    if not isinstance(payload, dict) or str(payload.get("status", "")).upper() in {"INSUFFICIENT_DATA", "NOT_IMPLEMENTED", "UNAVAILABLE"}:
        return None
    bias = next((w for w in (_bias_word(payload.get(k)) for k in _BIAS_KEYS) if w), None)
    score = next((payload[k] for k in _SCORE_KEYS if _real(payload.get(k))), None)
    if bias is None and score is None:
        return None
    comps = []
    raw = next((payload[k] for k in ("components", "factors", "breakdown") if payload.get(k)), None)
    items = raw.items() if isinstance(raw, dict) else enumerate(raw) if isinstance(raw, list) else []
    for key, item in items:
        if isinstance(item, dict):
            name = item.get("name") or item.get("label") or item.get("id") or (key if isinstance(key, str) else None)
            value = next((item[k] for k in ("score", "value", "points") if _real(item.get(k))), None)
            item_bias = next((w for w in (_bias_word(item.get(k)) for k in _BIAS_KEYS) if w), None)
            comps.append({"name": str(name)[:40] if name else "?", "value": value, "bias": item_bias})
        elif _real(item) and isinstance(key, str):
            comps.append({"name": key[:40], "value": item, "bias": None})
    return {"bias": bias, "score": score, "components": comps[:12]}


# ── position hint ────────────────────────────────────────────────────────────────────────────────────────────────────

def position_direction(side: str, action: str) -> str:
    """Long CE / short PE lean up; long PE / short CE lean down."""
    return "BULLISH" if same_bet.direction("OPTION", side, action) == 1 else "BEARISH"


def position_hint(ctx: dict, side: str, action: str, strike: Any, cfg: dict) -> dict:
    """ALIGNED / CONFLICTING / NEUTRAL with the reasons. Each enabled factor votes +1 / 0 / -1; a wall veto conflicts outright."""
    direction = position_direction(side, action)
    sign = 1 if direction == "BULLISH" else -1
    enabled = set(cfg["hint"]["factors"])
    votes: list[tuple[int, str]] = []
    veto = False
    near = cfg["walls"]["near_wall_pct"]
    spot = ctx.get("spot")
    d = direction.lower()

    def bias_vote(bias: str | None) -> int:
        return 0 if bias in (None, "NEUTRAL") else (1 if (bias == "BULLISH") == (sign == 1) else -1)

    def verb(v: int) -> str:
        return "supports" if v > 0 else "works against" if v < 0 else "is neutral for"

    if "pcr" in enabled and ctx.get("pcr"):
        p = ctx["pcr"]
        v = bias_vote(p["bias"])
        votes.append((v, f"PCR {p['value']:.2f} is {p['band'].lower().replace('_', '-')} ({p['bias'].lower()} bias): {verb(v)} a {d} position"))
    if "writer_pressure" in enabled and ctx.get("writer_pressure"):
        w = ctx["writer_pressure"]
        v = bias_vote(w["bias"])
        votes.append((v, f"Writer pressure {w['dominant'].lower().replace('_', ' ')} (calls {w['call_pct']:.0f}% / puts {w['put_pct']:.0f}%): {verb(v)} the {d} view"))
    sup, res = (ctx.get("walls") or {}).get("support"), (ctx.get("walls") or {}).get("resistance")
    if "wall" in enabled and _real(spot) and spot > 0:
        # In the position's way = the call wall when bullish, the put wall when bearish; behind it = the other wall.
        ahead, behind, ahead_name, behind_name = (res, sup, "call wall", "put wall") if sign == 1 else (sup, res, "put wall", "call wall")
        if ahead and _real(ahead.get("distance_pct")):
            gap = abs(ahead["distance_pct"])
            through = (ahead["distance_pct"] <= 0) if sign == 1 else (ahead["distance_pct"] >= 0)
            if through:
                votes.append((1, f"Spot is through the {ahead_name} at {ahead['strike']:g}: that barrier has been cleared"))
            elif gap <= near:
                votes.append((-1, f"Spot is within {gap:.2f}% of the {ahead_name} at {ahead['strike']:g} (limit {near}%): writers defend it"))
                veto = veto or bool(cfg["hint"]["wall_veto"])
            else:
                votes.append((0, f"The {ahead_name} at {ahead['strike']:g} is {gap:.2f}% away"))
        if behind and _real(behind.get("distance_pct")):
            intact = (behind["distance_pct"] <= 0) if sign == 1 else (behind["distance_pct"] >= 0)
            if intact:
                votes.append((1, f"Spot is {'above' if sign == 1 else 'below'} the {behind_name} at {behind['strike']:g}: that wall still backs the move"))
            else:
                votes.append((-1, f"Spot has broken the {behind_name} at {behind['strike']:g}: the backing is gone"))
                veto = veto or bool(cfg["hint"]["wall_veto"])
    if "strike_vs_wall" in enabled and _real(strike) and action == "BUY":
        target_wall = res if side == "CE" else sup
        if target_wall and _real(target_wall.get("strike")) and ((side == "CE" and strike > target_wall["strike"]) or (side == "PE" and strike < target_wall["strike"])):
            votes.append((-1, f"Bought strike {strike:g} lies beyond the {'call' if side == 'CE' else 'put'} wall at {target_wall['strike']:g}"))
    if "confluence" in enabled and ctx.get("confluence") and ctx["confluence"].get("bias"):
        c = ctx["confluence"]
        v = bias_vote(c["bias"])
        score = f" (score {c['score']:g})" if _real(c.get("score")) else ""
        votes.append((v, f"Insight confluence reads {c['bias'].lower()}{score}: {verb(v)} the {d} view"))
    score = sum(v for v, _ in votes)
    h = cfg["hint"]
    if not votes:
        status, votes = "NEUTRAL", [(0, "No evidence available to weigh")]
    elif veto or score <= h["conflicting_max_score"]:
        status = "CONFLICTING"
    elif score >= h["aligned_min_score"]:
        status = "ALIGNED"
    else:
        status = "NEUTRAL"
    return {"status": status, "direction": direction, "side": side, "action": action, "strike": strike if _real(strike) else None,
            "score": score, "reasons": [r for _, r in votes], "wall_veto": veto,
            "note": "Information only: not a signal, not an approval, never an order. Thresholds are UNCALIBRATED."}


def stale_reason(live: bool, source: Any, age: Any, cfg: dict, refresh_failed: str | None = None) -> str | None:
    """T-836: why a context is STALE, shown next to the label (never a bare STALE): not a live source, no time,
    older than the limit, and whether the last refresh failed (the answer is then the last good one)."""
    parts = []
    if not live:
        parts.append(f"source {source or 'UNKNOWN'} is not live")
    if age is None:
        parts.append("no timestamp")
    elif age > cfg["stale_after_seconds"]:
        parts.append(f"{age} s old (limit {cfg['stale_after_seconds']} s)")
    if parts and refresh_failed:
        parts.append(f"last refresh failed: {refresh_failed}")
    return "; ".join(parts) or None


def closed_market_since(as_of: datetime | None, now: datetime, schedule=None) -> datetime | None:
    """G7 / time-awareness audit #14: the F&O close that began the current quiet spell (shared.session.quiet_since)
    when ``as_of`` belongs to the session that ended it (at or after that session's CM_CAS open), else None.

    Such data cannot change before the next pre-open, so off-market it is the last close data, not stale (before: the
    age rule alone made the NIFTY / BANKNIFTY context STALE all weekend, every staged NIFTY idea's label UNAVAILABLE and
    the Desk said "Market Insight is stale"). The bound is the session's open, not the F&O close itself: Insight stamps
    a quote with its last trade time and a last-session index row with the CM close (market_data/chain.py), both before
    15:40. None while prices can move or the calendar cannot say (quiet_since fails closed), and for data older than
    the last session (still stale)."""
    if as_of is None:
        return None
    since = shared.session.quiet_since(now, schedule)
    if since is None:
        return None
    opened = shared.session.session_open_at(since.astimezone(IST).date(), "CM_CAS", schedule)
    return since if opened is not None and as_of >= opened else None


def freshness(live: bool, source: Any, as_of: datetime | None, now: datetime, cfg: dict,
              refresh_failed: str | None = None, schedule=None) -> dict:
    """The one freshness answer of a context (build time and every cached read): age, stale flag and reason, and
    off-market whether it is the last close data (``market_closed`` with a plain label; never stale then)."""
    age = max(0, int((now - as_of).total_seconds())) if as_of else None
    closed = closed_market_since(as_of, now, schedule)
    if closed is not None:
        when = as_of.astimezone(IST)
        return {"age_seconds": age, "stale": False, "stale_reason": None, "market_closed": True,
                "closed_label": f"Market closed: last close data ({when:%a %d %b %H:%M} IST)"}
    stale = (not live) or age is None or age > cfg["stale_after_seconds"]
    return {"age_seconds": age, "stale": stale, "market_closed": False, "closed_label": None,
            "stale_reason": stale_reason(live, source, age, cfg, refresh_failed) if stale else None}


# ── fetch + assemble ─────────────────────────────────────────────────────────────────────────────────────────────────

def build_context(symbol: str, analytics: Any, chain: Any, index_row: Any, conf_payload: Any, atr: Any, cfg: dict,
                  now: datetime | None = None) -> dict:
    """Pure assembly: fixture payloads in, the condensed answer out."""
    now = now or clk.now()
    if not isinstance(analytics, dict) or not _real(analytics.get("spot_price")):
        return {"symbol": symbol, "available": False, "reason": "NO_OPTION_DATA"}
    chain_d = chain if isinstance(chain, dict) else {}
    source = analytics.get("source") or chain_d.get("source")
    as_of_dt = _parse_time(analytics.get("timestamp") or chain_d.get("timestamp"))
    live = source in cfg["live_sources"]
    spot = float(analytics["spot_price"])
    atr = atr if _real(atr) and atr > 0 else None
    atm = analytics.get("atm_strike") if _real(analytics.get("atm_strike")) else chain_d.get("atm_strike")
    out: dict[str, Any] = {
        "symbol": symbol, "available": True, "expiry": analytics.get("expiry") or chain_d.get("expiry"),
        "source": source or "UNKNOWN", "as_of": as_of_dt.isoformat() if as_of_dt else None,
        "live": live, **freshness(live, source, as_of_dt, now, cfg), "spot": spot, "atm_strike": atm if _real(atm) else None,
        "pcr": pcr_band(analytics.get("pcr"), cfg), "pcr_atm5": analytics.get("pcr_atm_5") if _real(analytics.get("pcr_atm_5")) else None,
        "writer_pressure": writer_pressure(analytics.get("pressure"), cfg),
        "walls": walls(analytics, spot, atr), "atr": atr, "atr_timeframe": cfg["walls"]["atr_timeframe"] if atr else None,
        "buildup": atm_buildup(chain_d, atm, cfg), "confluence": confluence(conf_payload),
        # T-4222: the chain's own answer on whether it may be read for a direction (market-data no_direction: not live, or
        # no trades near the price) and the near-price test behind it; the market mood's positioning applies it
        "no_direction": analytics.get("no_direction") if isinstance(analytics.get("no_direction"), dict) else None,
        "near_price": analytics.get("near_price") if isinstance(analytics.get("near_price"), dict) else None,
    }
    if isinstance(index_row, dict) and _real(index_row.get("previous_close")) and index_row["previous_close"] > 0:
        out["previous_close"] = index_row["previous_close"]
        out["spot_change"] = round(spot - index_row["previous_close"], 2)
        out["spot_change_pct"] = round((spot - index_row["previous_close"]) / index_row["previous_close"] * 100, 2)
    mp, mp_src = analytics.get("max_pain"), "Insight"
    if not _real(mp):
        mp, mp_src = max_pain(chain_d), "computed from the chain"
    out["max_pain"] = {"strike": mp, "source": mp_src, "distance_pct": round((mp - spot) / spot * 100, 3)} if _real(mp) else None
    return out


def not_served(symbol: str) -> dict:
    """T-2231: the answer for an underlying market-data builds no option chain for (chain_symbols: not in its served
    list, or refused "Unknown symbol" today): said as that, with the plain line the option guide uses."""
    from ideas import chain_symbols
    return {"symbol": symbol, "available": False, "reason": chain_symbols.NOT_SERVED,
            "detail": chain_symbols.NOT_SERVED_TEXT.format(symbol=symbol)}


class MarketContext:
    """Fetches from Insight (and optionally the engine) with short timeouts and a small per-symbol cache; never raises."""

    def __init__(self, cfg: dict | None = None, client_factory=None):
        self.cfg = cfg or load_config()
        self._factory = client_factory
        self._cache: dict[str, tuple[float, dict]] = {}
        self._last_good: dict[str, tuple[float, dict]] = {}
        # T-968: the last failed fetch's answer, shared for cache_seconds: (failed at, answer, its last good fetch time)
        self._failed: dict[str, tuple[float, dict, float]] = {}
        # per event loop (one shared instance serves every router of the app; a test client runs its own loop)
        self._locks: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
        self._refreshing: dict[str, asyncio.Task] = {}   # T-966: the one background refresh per symbol
        from shared.contracts.kite_session import LoginBackoff
        # 24 Oct (Kite logged out): every Desk open asked market-data three times for the same 503; now one ask per
        # market-data Retry-After for all symbols
        self._login = LoginBackoff()

    def _base(self, key: str, env: str, default: str) -> str:
        url = str(self.cfg.get(key) or os.environ.get(env) or default).rstrip("/")
        if self._factory is not None:      # tests inject a transport; real calls go to loopback services only
            return url
        from ideas.loopback_url import require_loopback
        return require_loopback(url, default, env)

    def _client(self, timeout: float):
        # T-1381: shared TLS context (no CA-bundle load on the loop). T-1620: tagged with this module's caller, so
        # market-data's "Kite API use" counts the chain / analytics / indices / confluence reads (and the served-list
        # read) as orchestrator-market-context, not "unknown".
        from ideas.loopback_url import caller_headers, service_client
        return self._factory(timeout) if self._factory else service_client(timeout, headers=caller_headers(CALLER))

    @staticmethod
    async def _get(client, url: str, expired: list | None = None, timeout: float | None = None,
                   answered: list | None = None) -> Any:
        from ideas.loopback_url import within
        try:
            # T-1381: a total deadline per read (httpx's timeout is per phase); a timeout is a missing block as before
            response = await (within(client.get(url), timeout) if timeout is not None else client.get(url))
            if response.status_code == 200:
                return response.json()
            if answered is not None and response.status_code == 400:   # T-1566: an "Unknown symbol" is remembered
                from ideas import chain_symbols
                answered.append(chain_symbols.detail_of(response))
            # T-774: keep WHY an answer is missing; an expired Kite session is not 'Insight not answering'
            from shared.contracts.kite_session import response_session_expired
            if expired is not None and response_session_expired(response):
                expired.append(response)   # its Retry-After sets the Kite-login pause (MarketContext._login)
            return None
        except Exception:   # noqa: BLE001 - upstream trouble becomes a missing block, never an error
            return None

    async def _fetch(self, symbol: str) -> dict:
        base = self._base("insight_url", INSIGHT_ENV, "http://127.0.0.1:8004")
        engine = self._base("engine_url", ENGINE_ENV, "http://127.0.0.1:8005")
        tf = self.cfg["walls"]["atr_timeframe"]
        try:
            expired: list = []
            wait = float(self.cfg["timeout_seconds"])
            # T-1566 / T-1573: market-data builds the chain, the OI analytics and the confluence of the underlyings in
            # its served list only (each is read from the symbol's chain); any other symbol is a 400 "Unknown symbol" on
            # all three (23 Oct: ~1,500 analytics + confluence 400s a session). An unserved symbol is not asked at all:
            # the answer is the one the three 400s gave (no option data), without the requests.
            # T-2231 (29 Oct live: RELIANCE options trade but the card said "no option data"): an unserved symbol is
            # answered CHAIN_NOT_SERVED with its plain line (the chain is not built for it), never NO_OPTION_DATA. A
            # per-contract quote cannot stand in: the context (PCR, walls, max pain, ATM build-up) needs the whole chain.
            from ideas import chain_symbols
            if not chain_symbols.may_ask(symbol, base, self._client):
                return not_served(symbol)
            if self._login.waiting():   # Kite logged out: no market-data read until its Retry-After has passed
                return {"symbol": symbol, "available": False, "reason": "KITE_SESSION_EXPIRED"}
            refused: list = []
            # T-1955 (live 26-30 Oct: market-data /api/oi/analytics p95 1.2-3.8 s): the analytics, the chain, the
            # confluence and the whole index list were four concurrent reads, each serving the symbol's chain again.
            # market-data's option-context answers all of it from one served chain in one request.
            async with self._client(wait) as client:
                context = await self._get(client, f"{base}/api/market/option-context/{symbol}", expired, wait, refused)
            for detail in refused:   # while the served list is unknown: a refusal is remembered for the IST day
                chain_symbols.note_answer(symbol, base, 400, detail)
            if expired:
                self._login.note(expired[0])
            elif isinstance(context, dict):
                self._login.clear()
            block = lambda name: context.get(name) if isinstance(context, dict) else None   # noqa: E731
            analytics, chain, row, conf = block("analytics"), block("chain"), block("index"), block("confluence")
            if not isinstance(analytics, dict) or not _real(analytics.get("spot_price")):
                if not expired and not chain_symbols.may_ask(symbol, base, self._client):   # refused just now (400)
                    return not_served(symbol)
                reason = ("KITE_SESSION_EXPIRED" if expired else
                          "INSIGHT_UNREACHABLE" if context is None and not refused else "NO_OPTION_DATA")
                return {"symbol": symbol, "available": False, "reason": reason}
            engine_wait = float(self.cfg["engine_timeout_seconds"])
            from shared import collector_state
            if collector_state.resting(clk.now(), reader="ideas.market_context"):
                ind = None   # T-3520: the collector rests for the night: no ATR read (the walls say ATR unknown)
            else:
                async with self._client(engine_wait) as client:
                    ind = await self._get(client, f"{engine}/indicators/{symbol}", None, engine_wait)
            value = (((ind or {}).get("tf") or {}).get(tf) or {}).get("atr14") if isinstance(ind, dict) else None
            if isinstance(chain, dict):
                _CHAINS[symbol] = chain   # T-3747: the market mood reads this served chain (no second read)
            return build_context(symbol, analytics, chain, row, conf, value, self.cfg)
        except Exception:   # noqa: BLE001
            return {"symbol": symbol, "available": False, "reason": "INSIGHT_UNREACHABLE"}

    def _lock(self, symbol: str) -> asyncio.Lock:
        return self._locks.setdefault(asyncio.get_running_loop(), {}).setdefault(symbol, asyncio.Lock())

    async def _load(self, symbol: str) -> dict:
        """The cached answer while younger than cache_seconds, else one fetch (concurrent callers share it).
        T-968 (19 Oct live: market-context 1.5-6.7 s in session even in use): a failed fetch with a last good answer did
        not touch the cache, so every reader queued on this lock behind it ran its own fetch in turn (N readers, N
        sequential fetches of up to timeout_seconds each). The failed fetch's answer is now shared for cache_seconds
        like a good one, so queued readers and the warm-up get it without fetching again."""
        async with self._lock(symbol):
            hit = self._cache.get(symbol)
            ttl = float(self.cfg["cache_seconds"])
            if hit and (clk.monotonic() - hit[0] < ttl or self._settled(hit[1])):
                return hit[1]
            failed = self._failed.get(symbol)
            if failed and clk.monotonic() - failed[0] < ttl:
                # T-1734: a reader of the shared failed answer gets the true age of its last good answer, not the
                # age it had when the fetch failed
                return {**failed[1], "cache_age_seconds": max(0, int(clk.monotonic() - failed[2]))}
            data = await self._fetch(symbol)
            fetched_at = clk.monotonic()
            if data.get("available") is True:
                self._cache[symbol] = (fetched_at, data)
                self._last_good[symbol] = (fetched_at, data)
                self._failed.pop(symbol, None)
                return data
            last_good = self._last_good.get(symbol)
            if last_good is None:
                self._cache[symbol] = (fetched_at, data)
                return data
            good_at, cached_data = last_good
            data, failed = dict(cached_data), data.get("reason")
            data["cached"] = True
            data["refresh_failed"] = failed or "UNKNOWN"
            data["cache_age_seconds"] = max(0, int(clk.monotonic() - good_at))
            self._failed[symbol] = (clk.monotonic(), data, good_at)
            return data

    @staticmethod
    def _settled(data: dict) -> bool:
        """G7 #14: a good answer that is the last close data (closed_market_since) cannot change before the next
        pre-open, so it is served from the cache without a new Insight read (cache_seconds 15 made four Insight reads
        per Desk read all weekend)."""
        return data.get("available") is True and closed_market_since(_parse_time(data.get("as_of")), clk.now()) is not None

    def _refresh_in_background(self, symbol: str) -> None:
        task = self._refreshing.get(symbol)
        loop = asyncio.get_running_loop()
        if task is not None and not task.done() and task.get_loop() is loop:
            return
        task = loop.create_task(self._load(symbol))
        self._refreshing[symbol] = task
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never an unretrieved-exception warning

    def answered(self, symbol: str) -> bool:
        """T-2840: this process holds an answer for ``symbol`` (good, last good or a shared failure), so a reader that
        can show it with its own age need not wait for a fresh Insight read."""
        return symbol in self._cache or symbol in self._last_good

    async def get(self, symbol: str, wait: bool = True) -> dict:
        """The base context (no hint) for ``symbol``, cached for cache_seconds.

        T-966 (17 Oct live: a cold Insight read took 5.9 s, and the Desk's plan, NIFTY context and watch panel each waited
        for their own): once the cached good answer is older than cache_seconds but younger than
        serve_while_refreshing_seconds, it is returned at once (its age and stale flag are computed from its own as_of
        below, so it is never shown as fresher than it is) and ONE background refresh replaces it. Older than that, or
        nothing good cached, the read waits for the fetch as before.

        T-1648 (smoke of 387f5b60: the Dashboard's first card after 8.5 s): ``wait=False`` is for a reader that must not
        wait on Insight (the pre-market plan, which every Dashboard open waits for). Outside the session, with Kite logged
        out, no answer is good, so the serve-while-refreshing path never applied and each plan build waited for both
        index fetches (~2.6-3.7 s alone, up to the plan's 8 s source limit inside a build: "contexts TimeoutError" on
        every build). Such a reader gets the newest answer this process has (good, last good or the last failure, with
        ``refreshing``), or ``NOT_READ_YET`` when there is none, and ONE background refresh starts; a later read has it."""
        if not _SYMBOL.match(symbol or ""):
            return {"symbol": symbol, "available": False, "reason": "INVALID_SYMBOL"}
        hit = self._cache.get(symbol)
        age = clk.monotonic() - hit[0] if hit else None
        keep = float(self.cfg.get("serve_while_refreshing_seconds") or 0)
        settled = hit is not None and self._settled(hit[1])   # last close data: no read before the next pre-open
        fresh = hit is not None and (age < float(self.cfg["cache_seconds"]) or settled)
        if settled:
            data = hit[1]
        elif hit and hit[1].get("available") is True and float(self.cfg["cache_seconds"]) <= age < keep:
            self._refresh_in_background(symbol)
            data = dict(hit[1])
            data["refreshing"] = True
        elif not wait and not fresh:
            self._refresh_in_background(symbol)
            known = hit or self._last_good.get(symbol)
            # T-3246: the kept answer says how old it is (seconds since this process read it), not only its as_of age
            data = ({**known[1], "refreshing": True, "cache_age_seconds": max(0, int(clk.monotonic() - known[0]))}
                    if known else {"symbol": symbol, "available": False, "reason": "NOT_READ_YET"})
        else:
            data = await self._load(symbol)
        data = dict(data)
        stamp = _parse_time(data.get("as_of"))
        if stamp:   # the age keeps moving while the answer is cached
            data.update(freshness(bool(data.get("live")), data.get("source"), stamp, clk.now(), self.cfg,
                                  data.get("refresh_failed")))
        return data


_SHARED: MarketContext | None = None
_CHAINS: dict[str, dict] = {}   # T-3747: the last served chain per symbol (one per index root, replaced on each read)


def kept_chain(symbol: str) -> dict | None:
    """The chain of this process's last good context read of ``symbol`` (the market mood's positioning part reads it
    instead of asking market-data a second time)."""
    return _CHAINS.get(symbol)


def shared_context() -> MarketContext:
    """T-966: the ONE MarketContext of the process. The plan, the NIFTY context card, the desk watch panel and
    /market-context read the same symbols; one cache and one in-flight fetch per symbol serve them all (four separate
    instances made four cold Insight reads of NIFTY at every Desk open)."""
    global _SHARED
    if _SHARED is None:
        _SHARED = MarketContext()
    return _SHARED


# ── T-968: session-hours warm-up ─────────────────────────────────────────────────────────────────────────────────────

_log = logging.getLogger(__name__)
WARM_ENV = "MARKET_CONTEXT_WARM_ENABLED"   # default on (Docker / systemd); ideas/tests/conftest.py turns it off


def warm_enabled() -> bool:
    return os.getenv(WARM_ENV, "true").strip().lower() in {"1", "true", "yes"}


def warm_symbols() -> tuple[str, ...]:
    """The symbols the Desk opens with: the pre-market plan's indices (NIFTY, BANKNIFTY; the NIFTY card and the watch
    panel read NIFTY, which is one of them). One list, premarket_plan.INDICES, not a copy here."""
    from ideas import premarket_plan
    return tuple(premarket_plan.INDICES)


def in_session(now: datetime | None = None, schedule=None, lead_minutes: float = 0) -> bool:
    """True only on a verified trading day (shared.session.is_trading_day is True: UNKNOWN / SPECIAL_PENDING fail
    closed) from lead_minutes before the day's trading window opens until it ends (window over all segments, CAS era
    09:15-15:40 IST, from the one session schedule; T-1717: the warm-up starts warm_lead_minutes early so the first
    Desk open after 08:45 is served warm). Read-only use of the schedule; no session time is written here."""
    sched = schedule or shared.session.load()
    now_ist = (now or clk.now()).astimezone(IST)
    day = now_ist.date()
    if sched.is_trading_day(day) is not True:
        return False
    window = sched.trading_window(day)
    if not window:
        return False
    start = sched.at(day, window[0]) - timedelta(minutes=float(lead_minutes or 0))
    return start <= now_ist < sched.at(day, window[1])


async def warm_once(service: MarketContext | None = None, symbols=None, now: datetime | None = None, schedule=None) -> list[str]:
    """One warm-up pass: outside the session nothing is read (no Insight call, so no Kite call). Inside it each symbol
    is loaded through the shared cache one after another (never a burst on Insight's Kite budget): an answer still
    younger than cache_seconds (a Desk read just refreshed it) is kept, and a refresh a reader already started is
    joined through the per-symbol lock, not repeated. Returns the symbols loaded."""
    svc = service or shared_context()
    if not in_session(now, schedule, svc.cfg.get("warm_lead_minutes") or 0):
        return []
    done = []
    for symbol in symbols or warm_symbols():
        await svc._load(symbol)       # never raises: upstream trouble keeps the last good answer (T-836)
        done.append(symbol)
    return done


async def warm_worker(service: MarketContext | None = None, symbols=None, sleep=None, clock=None, schedule=None) -> None:
    """T-968 (17 Oct: after > 120 s idle the first Desk open waited ~6 s on a cold Insight for NIFTY + BANKNIFTY).
    Supervised loop (api.py lifespan, switch MARKET_CONTEXT_WARM_ENABLED): every warm_interval_seconds, during the
    session only, the shared cache is refreshed, so a Desk read finds an answer younger than
    serve_while_refreshing_seconds and is served at once with its real age. Cancellation ends it at the next await."""
    svc = service or shared_context()
    sleep = sleep or clk.sleep   # the clock seam (a sandbox run moves simulated time)
    while True:
        try:
            await warm_once(svc, symbols, clock() if clock else None, schedule)
        except Exception:  # noqa: BLE001 - one failed pass is logged and never stops the loop
            _log.warning("market_context_warm_pass_failed", exc_info=True)
        await sleep(float(svc.cfg.get("warm_interval_seconds") or 60))


def router(service: MarketContext | None = None) -> APIRouter:
    svc = service or shared_context()
    api = APIRouter()

    @api.get("/api/ideas/market-context")
    async def market_context(symbol: str = Query("NIFTY", max_length=30), side: str | None = Query(None, pattern="^(CE|PE)$"),
                             action: str = Query("BUY", pattern="^(BUY|SELL)$"), strike: float | None = Query(None, gt=0)):
        sym = symbol.strip().upper()
        # T-3246 (T-2930 8 Nov: the Desk's NIFTY context read waited 0.4-3.4 s on market-data in session): once this
        # process holds an answer for the symbol it is served at once, labelled with its age and "refreshing", while ONE
        # background read refreshes it (as T-1974 / T-2194 do for the chain and quotes). Only the first read waits.
        data = await svc.get(sym, wait=not svc.answered(sym))
        if data.get("available") and side:
            data["position_hint"] = position_hint(data, side, action, strike, svc.cfg)
        data["information_only"] = True
        return data

    return api
