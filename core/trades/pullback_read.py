"""Pullback read (owner 7 Nov 2026: "20ema dip in trending market should kick our system to do deep analysis at that very
moment"; docs/DECISIONS.md "AI assists on live positions"): the trades service's side. The AI's side is ai/ (intelligence/
pullback.py): this module only spots the moment, assembles the facts by rules and shows what comes back.

Flow, on its own background task so a pass, an alert or a read never waits for it:
  * in session only (shared.session), for each open leg whose underlying is within the band of its 5 or 15 minute 20 EMA
    in a trend the leg's way (shared.contracts.ema_pullback), at most once per position, level and candle;
  * the rule facts are stored and shown at once, from what is held, with no Kite call (the collector's closed bars and
    the facts the leg already carries; daily candles from market-data's recorded read, once a day per name);
  * the read goes to ai/ as one job with a stated time limit and is polled in later passes; a failure leaves the facts
    standing with "AI read not available";
  * one alert at the first read of a position in a session and one at each change of read; the first answer itself makes
    no sound, it updates the panel in place;
  * one alert per dip (owner's review 7 Nov 2026): a stop alert inside the line's band carries the read
    (``stop_read_words``) and the read's own first alert then stays in History (trades/position_state.decide); a stop
    alert ends an open read alert (config/alerts.yaml supersedes).

No order path, no gate, no approval: nothing outside this module and the panel reads a read.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from config_cache import load_yaml
from fastapi import APIRouter

import shared.session
from shared.contracts import ema_pullback as rule
from shared.contracts import option_facts
from shared.contracts.ai_client import client_token
from shared.contracts.engine_bars import SESSION_GRID, bucket_open, parse_bars_body
from shared.contracts.kite_names import is_index, option_is_index
from shared.contracts.market_data_client import recorded_url
from shared.contracts.session_date import IST
from shared.observability.packed_read import packed_dicts
from trades.position_state import PULLBACK_READ   # the one name: position_state folds it inside a dip at the line

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "pullback_read.yaml"
READ_KINDS = {"HOLDING": "PULLBACK_HOLDING", "FAILING": "PULLBACK_FAILING", "UNCLEAR": "PULLBACK_UNCLEAR"}
AI_NOT_AVAILABLE = "AI read not available"
RECORD_NOT_AVAILABLE = "AI record: not available"
PENDING = "PENDING"
# T-3207: the numeric model's numbers and record; T-3623: the verdict (numeric model or base rate, never the AI's call) and
# its record, the hallucination count. All from ai/; this service only stores and shows them.
MODEL_KEYS = ("model_read", "model_record_line", "verdict", "verdict_record_line", "hallucination_line")
log = logging.getLogger(__name__)


def load_config() -> dict[str, Any]:
    return load_yaml(CONFIG_PATH)


def _ai() -> tuple[str, str]:
    return os.getenv("AI_URL", "http://127.0.0.1:8766").strip().rstrip("/"), client_token()


def read_id_of(position_id: str, timeframe: str, candle_at: datetime) -> str:
    """One read per position, level and candle."""
    return sha256(f"{position_id}|{timeframe}|{candle_at.isoformat()}".encode()).hexdigest()[:32]


def _n(value: Any, digits: int = 2) -> float | None:
    try:
        return None if value is None else round(float(value), digits)
    except (TypeError, ValueError):
        return None


def not_available(why: str) -> dict[str, Any]:
    return {"available": False, "why": why}


# T-3204 (owner 7 Nov 2026: the sector should be held, not "not available"): a stock's sector is its industry in NSE's
# NIFTY 500 constituent file, the list the broker keeps for the Dashboard heatmap (GET /kite/dashboard/members; a
# primary-source file, refreshed by the broker, no Kite call). Read once a day.
SECTOR_LIST = "NIFTY 500"
SECTOR_SOURCE = "NSE NIFTY 500 constituent list (industry)"


def broker_base() -> str:
    return os.getenv("SERVER_API_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")


def sector_fact(underlying: str | None, members: dict[str, Any] | None) -> dict[str, Any]:
    """The stock's sector from the member list body ({members: [{symbol, sector}], status}), or why it is not held."""
    name = str(underlying or "").strip().upper()
    if not name or is_index(name):
        return not_available("an index has no sector")
    if not isinstance(members, dict) or not members.get("members"):
        return not_available(f"the {SECTOR_LIST} member list could not be read")
    sector = next((m.get("sector") for m in members["members"] if isinstance(m, dict)
                   and str(m.get("symbol") or "").upper() == name and m.get("sector")), None)
    if not sector:
        return not_available(f"{name} is not in the {SECTOR_LIST} list")
    return {"available": True, "name": str(sector), "source": SECTOR_SOURCE,
            **({"list_status": members["status"]} if members.get("status") else {})}


# T-3204 (owner 7 Nov 2026: futures OI should be held, not "not available"): the underlying's near-month future, its open
# interest from the collector's Kite WebSocket (full-mode packet field ``oi``, https://kite.trade/docs/connect/v3/websocket/,
# retrieved 12 Nov 2026; POST /ticks/latest leases the token, tier D as the Tracker's own legs: no Kite REST call). The
# contract comes from market-data's held NFO instrument list (segment NFO-FUT, nearest unexpired expiry), read once a day.
# Sampled while a leg on the name is open, so a dip read compares OI now with OI before the dip. Technical windows only,
# UNCALIBRATED (no trading value): one sample a minute, the change over the last 30 minutes.
OI_SOURCE = "Kite WebSocket open interest of the near-month future"
OI_SAMPLE_SECONDS = 60
OI_LOOKBACK_MINUTES = 30
OI_SAMPLES_KEPT = 400          # more than one 375-minute session at one a minute


def fut_root(underlying: str | None) -> str:
    """The NFO ``name`` of an underlying's futures: an index by its root (NIFTY 50 -> NIFTY), a stock by its symbol."""
    from shared.contracts.kite_names import index_root
    name = str(underlying or "").strip().upper()
    return index_root(name) or name


def near_futures(rows: list[dict], today: date) -> dict[str, dict[str, Any]]:
    """root -> {token, tradingsymbol, expiry} of the nearest unexpired NFO-FUT in an instrument list."""
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("segment") != "NFO-FUT":
            continue
        name, expiry = str(row.get("name") or "").strip().upper(), str(row.get("expiry") or "")[:10]
        try:
            token = int(row.get("instrument_token"))
        except (TypeError, ValueError):
            continue
        if not name or not expiry or expiry < today.isoformat():
            continue
        if name not in best or expiry < best[name]["expiry"]:
            best[name] = {"token": token, "tradingsymbol": row.get("tradingsymbol"), "expiry": expiry}
    return best


def futures_oi_fact(contract: dict[str, Any] | None, samples: list[tuple[float, float, float | None]], now: datetime,
                    direction: int, why: str | None = None) -> dict[str, Any]:
    """OI now and its change over ``OI_LOOKBACK_MINUTES`` from samples ``(epoch, oi, future price)`` of today, oldest
    first; the future's price change over the same span and whether price went against the leg while OI rose (the
    practitioner review's strongest warning). Anything missing says why."""
    if contract is None:
        return not_available(why or "no near-month future of this name in the instrument list")
    if not samples:
        return not_available(why or f"no open-interest tick yet for {contract['tradingsymbol']}")
    at, oi, price = samples[-1]
    cut = now.timestamp() - OI_LOOKBACK_MINUTES * 60
    earlier = [s for s in samples if s[0] <= cut]
    base = earlier[-1] if earlier else samples[0]
    out: dict[str, Any] = {"available": True, "contract": contract["tradingsymbol"], "oi": int(oi), "source": OI_SOURCE,
                           "at_ist": datetime.fromtimestamp(at, IST).strftime("%H:%M")}
    if base[0] >= at:
        out["change"] = not_available("one reading so far this session")
        return out
    change = oi - base[1]
    out["change"] = {"since_ist": datetime.fromtimestamp(base[0], IST).strftime("%H:%M"), "oi": int(change),
                     "pct": _n(100.0 * change / base[1]) if base[1] else None}
    if price is not None and base[2]:
        move = price - base[2]
        out["change"]["future_price_pct"] = _n(100.0 * move / base[2])
        out["price_against_leg_with_oi_rising"] = direction * move < 0 and change > 0
    return out


# ---- the facts: pure, from what is held ----

def volume_fact(candles: list[rule.Candle], cfg: dict[str, Any], source: str | None) -> dict[str, Any]:
    """Volume of the last few candles against those before, the study's definition. No volume is "not available", never
    read as light. On an index the volume is its nearest future's, and says so."""
    recent, prior = int(cfg["volume_on_dip"]["recent_bars"]), int(cfg["volume_on_dip"]["prior_bars"])
    if len(candles) < recent + prior:
        return not_available("too few candles")
    now = sum(c.volume for c in candles[-recent:]) / recent
    before = sum(c.volume for c in candles[-recent - prior:-recent]) / prior
    if now <= 0 or before <= 0:
        return not_available("no volume on this name")
    return {"ratio_to_prior": _n(now / before), "falling": now < before, "source": source or "traded"}


def market_fact(candles: list[rule.Candle] | None, s: rule.Settings, direction: int, name: str) -> dict[str, Any]:
    state = rule.line_state(candles or [], s)
    if state is None:
        return not_available(f"{name} candles not held")
    return {"name": name, "trend_same_way": state["trend"] == direction, "line": _n(state["line"]),
            "last_close": _n(state["candle"].close), "above_its_line": state["candle"].close > state["line"]}


def higher_trend(closes: list[float], direction: int, label: str) -> dict[str, Any]:
    """Closed day or week: the last close beyond its EMA20, the EMA20 moving that way (the study's definition)."""
    from shared.contracts import indicators
    line = indicators.ema(closes, 20) if len(closes) >= 21 else []
    if not line or line[-1] is None or line[-2] is None:
        return not_available(f"{label} candles not held")
    same = direction * (closes[-1] - line[-1]) > 0 and direction * (line[-1] - line[-2]) > 0
    return {"same_way": same, "line": _n(line[-1]), "last_close": _n(closes[-1])}


def day_and_week(rows: list[Any], direction: int, today: date) -> dict[str, dict[str, Any]]:
    """market-data's recorded day candles (each [time, o, h, l, c, v]) to the daily and weekly trend, closed bars only."""
    days: list[tuple[date, float]] = []
    for row in rows or []:
        try:
            when = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
            local = when.astimezone(IST).date() if when.tzinfo else when.date()
            days.append((local, float(row[4])))
        except (TypeError, ValueError, IndexError):
            continue
    days = sorted(d for d in days if d[0] < today)
    weeks: dict[tuple[int, int], float] = {}
    this_week = today.isocalendar()[:2]
    for day, close in days:
        key = day.isocalendar()[:2]
        if key != this_week:
            weeks[key] = close
    return {"daily_trend": higher_trend([c for _, c in days], direction, "daily"),
            "weekly_trend": higher_trend([weeks[k] for k in sorted(weeks)], direction, "weekly")}


def _expiry(pos: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(pos.get("expiry"))[:10])
    except ValueError:
        return None


def _option_model(pos: dict[str, Any], spot: float, now: datetime) -> dict[str, float] | None:
    """Years, rate and implied vol of an option leg at this price; None for anything else or an unsolvable price."""
    expiry, strike, ltp = _expiry(pos), _n(pos.get("strike")), _n(pos.get("ltp"))
    index = option_is_index(pos.get("underlying"), pos.get("tradingsymbol"))   # T-3597
    if pos.get("kind") != "OPTION" or expiry is None or not strike or not ltp or not spot or index is None:
        return None
    years = option_facts.years_between(now, expiry, index=index)
    rate = float(option_facts.load_config()["model"]["risk_free_rate"])
    vol = option_facts.implied_vol(ltp, spot, strike, years, rate, str(pos.get("option_type"))) if years > 0 else None
    return None if vol is None else {"years": years, "rate": rate, "vol": vol, "strike": strike, "index": index}


def premium_split(pos: dict[str, Any], spot: float, now: datetime) -> dict[str, Any]:
    """The premium's change since entry split into price, decay and IV by repricing at the entry's IV: the three add up
    to the change. Modelled (Black-Scholes), and labelled so; a leg with no entry spot or IV has no split."""
    model = _option_model(pos, spot, now)
    inputs = (pos.get("levels") or {}).get("inputs") or {}
    entry_spot, entry_iv, avg = _n(inputs.get("spot")), _n(inputs.get("implied_vol"), 4), _n(pos.get("avg_price"))
    opened = _when(pos.get("opened_at"))
    if pos.get("kind") != "OPTION":
        return not_available("not an option")
    if model is None or not entry_spot or not entry_iv or not avg or opened is None:
        return not_available("entry spot or IV not held")
    expiry, strike, side, rate = _expiry(pos), model["strike"], str(pos.get("option_type")), model["rate"]
    then = option_facts.years_between(opened, expiry, index=model["index"])
    at_entry = option_facts.bs_price(entry_spot, strike, then, entry_iv, rate, side)
    moved = option_facts.bs_price(spot, strike, then, entry_iv, rate, side)
    aged = option_facts.bs_price(spot, strike, model["years"], entry_iv, rate, side)
    return {"since_entry": _n(float(pos["ltp"]) - avg), "price": _n(moved - at_entry), "decay": _n(aged - moved),
            "iv": _n(float(pos["ltp"]) - aged), "entry_mismatch": _n(avg - at_entry), "basis": "modelled at the entry IV; " + option_facts.FORWARD_WORDS[option_facts.FORWARD_SPOT],
            "iv_now_pct": _n(model["vol"] * 100, 1), "iv_entry_pct": _n(entry_iv * 100, 1)}


def _when(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo else None


def time_fact(pos: dict[str, Any], now: datetime, schedule=None) -> dict[str, Any]:
    """Time of day, minutes left in the session (shared.session) and days to expiry."""
    local, sched = now.astimezone(IST), schedule or shared.session.load()
    close = sched.close_time(local.date(), "FO")
    left = None if close is None else int((datetime.combine(local.date(), close, IST) - local).total_seconds() // 60)
    expiry = _expiry(pos)
    return {"clock_ist": local.strftime("%H:%M"), "session_minutes_left": left,
            "calendar_days_to_expiry": None if expiry is None else (expiry - local.date()).days,
            "sessions_to_expiry": None if expiry is None else shared.session.trading_sessions_to_expiry(local.date(), expiry, sched)}


def _sign(pos: dict[str, Any]) -> float:
    return 1.0 if str(pos.get("side") or "").upper() == "BUY" else -1.0


def book_fact(open_legs: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """The whole book's open exposure: one dip on NIFTY is one bet across every leg. Delta from each leg's own IV."""
    money, delta, unknown = 0.0, 0.0, 0
    for leg in open_legs:
        qty, ltp = _n(leg.get("quantity")), _n(leg.get("ltp"))
        if not qty or not ltp:
            unknown += 1
            continue
        qty = abs(qty)
        money += ltp * qty
        spot = _n((leg.get("underlying_quote") or {}).get("ltp"))
        got = leg_delta(leg, spot, now) if leg.get("kind") == "OPTION" else 1.0 if leg.get("side") == "BUY" else -1.0
        if got is None or (leg.get("kind") == "OPTION" and not spot):
            unknown += 1
            continue
        delta += got * qty * (spot if leg.get("kind") == "OPTION" else ltp)
    return {"open_legs": len(open_legs), "open_rupees": _n(money), "delta_rupees": _n(delta), "legs_without_delta": unknown}


def leg_delta(leg: dict[str, Any], spot: float | None, now: datetime) -> float | None:
    """Rupee-delta sign included: positive gains as the underlying rises."""
    model = _option_model(leg, spot or 0.0, now)
    if model is None:
        return None
    side = str(leg.get("option_type"))
    return option_facts.bs_delta(spot, model["strike"], model["years"], model["vol"], model["rate"], side) * _sign(leg)


def own_record_fact(conn, pos: dict[str, Any], now: datetime, days: int) -> dict[str, Any]:
    """The owner's own closed legs of this type over the look-back: same kind and way (option type, side), with n."""
    since = (now - timedelta(days=days)).isoformat()
    rows = packed_dicts(conn, "SELECT payload FROM personal_positions WHERE status='CLOSED' AND closed_at >= ?", (since,))   # T-4303: one step
    net, won, n = 0.0, 0, 0
    for row in rows:
        leg = json.loads(row["payload"])
        pnl = _n(leg.get("leg_pnl"))
        if pnl is None or leg.get("kind") != pos.get("kind") or leg.get("side") != pos.get("side") \
                or leg.get("option_type") != pos.get("option_type"):
            continue
        n, won, net = n + 1, won + (pnl > 0), net + pnl
    label = " ".join(str(x) for x in (pos.get("kind"), pos.get("option_type"), "bought" if pos.get("side") == "BUY" else "sold") if x)
    return {"trade_type": label, "days": days, "closed": n, "won": won, "net_rupees": _n(net)}


def build_facts(pos: dict[str, Any], timeframe: str, hit: dict[str, Any], candles: list[rule.Candle], s: rule.Settings,
                cfg: dict[str, Any], now: datetime, *, market: dict[str, Any], own_record: dict[str, Any],
                book: dict[str, Any], other_line: dict[str, Any] | None = None, volume_source: str | None = None,
                sector: dict[str, Any] | None = None, futures_oi: dict[str, Any] | None = None) -> dict[str, Any]:
    """Every fact of a read, by rules. A fact we do not hold is named and marked, so the panel says so and the model cannot
    cite it. ``market``: nifty, daily_trend, weekly_trend (each a fact)."""
    direction, line, atr, candle = hit["direction"], hit["line"], hit["atr"], hit["candle"]
    depth = direction * (line - candle.low) / atr
    closed_back = direction * (candle.close - line) > 0
    return {
        "position": {"name": pos.get("display_name") or pos.get("tradingsymbol"), "underlying": pos.get("underlying"),
                     "gains_when_underlying": "rises" if direction == 1 else "falls"},
        "clock_and_line": {"timeframe": timeframe, "line": _n(line), "atr": _n(atr), "underlying_now": _n(hit["price"]),
                           "distance_atr": _n(hit["distance_atr"]), "other_timeframe": other_line},
        "candle": {"at_ist": candle.at.astimezone(IST).strftime("%H:%M"), "open": _n(candle.open), "high": _n(candle.high),
                   "low": _n(candle.low), "close": _n(candle.close), "closed_back_over_line": closed_back},
        "volume_on_dip": volume_fact(candles, cfg, volume_source),
        "depth_under_line": {"atr": _n(max(depth, 0.0))},
        "nifty": market.get("nifty") or not_available("NIFTY candles not held"),
        "sector": sector or not_available("the sector list was not read for this read"),
        "daily_trend": market.get("daily_trend") or not_available("daily candles not held"),
        "weekly_trend": market.get("weekly_trend") or not_available("weekly candles not held"),
        "futures_oi": futures_oi or not_available("futures open interest was not read for this read"),
        "premium_change": premium_split(pos, hit["price"], now),
        "time_left": time_fact(pos, now),
        "own_record": own_record,
        "book": book,
        "gift": not_available("the market is open, so GIFT is not read"),
        "proves_it_wrong": {"failure_level": _n(hit["failure_level"]),
                            "words": f"A {timeframe} close {'below' if direction == 1 else 'above'} {hit['failure_level']:,.2f}"},
    }


def add_inputs(pos: dict[str, Any], hit: dict[str, Any], book: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    """The figures the add arithmetic needs (ai/ computes it). None when any is missing: no add is offered."""
    qty, lot, avg, ltp = (_n(pos.get(k), 4) for k in ("quantity", "lot_size", "avg_price", "ltp"))
    if not qty or not lot or not avg or not ltp:
        return None
    spot, level = hit["price"], hit["failure_level"]
    sign = _sign(pos)
    if pos.get("kind") == "OPTION":
        model = _option_model(pos, spot, now)
        if model is None:
            return None
        side = str(pos.get("option_type"))
        at_failure = option_facts.bs_price(level, model["strike"], model["years"], model["vol"], model["rate"], side)
        delta = option_facts.bs_delta(spot, model["strike"], model["years"], model["vol"], model["rate"], side)
        per_lot = delta * sign * spot * lot
    else:
        at_failure, per_lot = level, sign * ltp * lot
    return {"quantity": abs(qty), "lot_size": lot, "avg_price": avg, "last_price": ltp,
            "gains_when_price": "rises" if sign > 0 else "falls", "option_type": pos.get("option_type"),
            "strike": _n(pos.get("strike")), "price_at_failure": _n(at_failure), "book_open_rupees": book.get("open_rupees"),
            "book_delta_rupees": book.get("delta_rupees"), "delta_rupees_per_lot": _n(per_lot)}


def _minute_of(at: datetime) -> int:
    local = at.astimezone(IST)
    return local.date().toordinal() * 1440 + local.hour * 60 + local.minute


def _bars(candles: list[rule.Candle]):
    from shared.contracts import pullback_features as pf
    return pf.bars_of([(_minute_of(c.at), c.open, c.high, c.low, c.close, c.volume) for c in candles])


def _day_table(rows: list[Any], today: date):
    """Closed days before ``today`` from market-data's recorded day candles ([time, o, h, l, c, v]); None when too few."""
    from shared.contracts import pullback_features as pf
    days: dict[int, tuple[float, float, float]] = {}
    for row in rows or []:
        try:
            when = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
            local = when.astimezone(IST).date() if when.tzinfo else when.date()
            if local < today:
                days[local.toordinal()] = (float(row[2]), float(row[3]), float(row[4]))
        except (TypeError, ValueError, IndexError):
            continue
    if len(days) < 30:
        return None
    keys = sorted(days)
    import numpy as np
    return pf.day_table(np.array(keys, dtype=np.int64), *(np.array([days[k][j] for k in keys], dtype=np.float64) for j in range(3)))


def model_facts(pos: dict[str, Any], timeframe: str, hit: dict[str, Any], frames: dict[str, list[rule.Candle]], minutes: list[Any],
                day_rows: list[Any], nifty_frames: dict[str, list[rule.Candle]] | None, nifty_day_rows: list[Any], now: datetime,
                minutes_left: int | None) -> dict[str, Any] | None:
    """T-3207: the numbers the numeric model in ai/ reads (shared.contracts.pullback_features, the bench's own definition), from
    what this service holds: closed candles, the forming candle's minutes so far, recorded day candles, NIFTY's. Stocks only (on
    indices the model was no better than time left and distance). None when anything it needs is missing: no number then."""
    from shared.contracts import pullback_features as pf
    if is_index(str(pos.get("underlying"))) or minutes_left is None or not nifty_frames:
        return None
    candles = frames[timeframe]
    today = now.astimezone(IST).date()
    table, nifty_table = _day_table(day_rows, today), _day_table(nifty_day_rows, today)
    if len(candles) < 60 or table is None or nifty_table is None or hit["candle"].at != candles[-1].at:
        return None
    bars = _bars(candles)
    end = candles[-1].at + timedelta(minutes=rule.TIMEFRAME_MINUTES[timeframe])
    forming = [r for r in minutes if end <= r.open_time and r.open_time + timedelta(minutes=1) <= now]
    reach = (min(r.low for r in forming), max(r.high for r in forming)) if forming else None
    todays = [r for r in minutes if r.open_time.astimezone(IST).date() == today]
    market = pf.market_of(_bars(nifty_frames["5m"]), nifty_table)
    values = pf.at_trigger(direction=hit["direction"], line=float(hit["line"]), atr=float(hit["atr"]), price=float(hit["price"]), reach=reach,
                           minutes_left=float(minutes_left), bars=bars, frame=pf.frame_context(bars), k=len(candles) - 1, table=table, market=market,
                           market_bar_open=_minute_of(now) - 5, session_ord=today.toordinal(), session_open=float(todays[0].open) if todays else float("nan"))
    return {"lane": "stock", "features": list(pf.FEATURES), "values": [None if v != v else round(float(v), 6) for v in values]}


def stop_read_words(conn, pos: dict[str, Any], now: datetime) -> tuple[str, dict[str, Any]]:
    """What a stop alert inside the line's band says of the pullback read: today's latest read of the leg (its time, the AI
    read, what proves it wrong, its record), or that one follows. (words, payload extra), labelled AI. Stored rows only:
    never waits on ai/."""
    session = now.astimezone(IST).date().isoformat()
    row = conn.execute("SELECT read_id, at, facts, state, read, ai, record_line FROM personal_pullback_reads "
                       "WHERE position_id=? AND session=? ORDER BY at DESC LIMIT 1", (pos["id"], session)).fetchone()
    if row is None:
        return " Pullback read (AI): it follows in this position's panel.", {"pullback": {"read_id": None, "label": "AI"}}
    at = datetime.fromisoformat(row["at"]).astimezone(IST).strftime("%H:%M")
    stored = json.loads(row["ai"]) if row["ai"] else {}
    verdict = stored.get("verdict") or {}
    if verdict.get("read"):   # T-3623: the verdict is by numbers, labelled with its source
        said = f"{verdict['read']} by the {verdict.get('source')}"
    elif row["read"]:
        confidence = stored.get("confidence")
        said = f"{row['read']} ({confidence})" if confidence else row["read"]
    else:
        said = "coming" if row["state"] == PENDING else "not available"
    wrong = (json.loads(row["facts"]).get("proves_it_wrong") or {}).get("words")
    words = f" Pullback read (AI) {at}: {said}." + (f" Proved wrong by {wrong[0].lower()}{wrong[1:]}." if wrong else "")
    words += f" {row['record_line'] or RECORD_NOT_AVAILABLE}."
    return words, {"pullback": {"read_id": row["read_id"], "read": row["read"], "label": "AI"}}


def first_alert_text(pos: dict[str, Any], timeframe: str, hit: dict[str, Any], limit: float, record_line: str,
                     verdict: dict[str, Any] | None = None) -> str:
    """T-3623: the verdict's words (numeric model or base rate) lead when ai/ sent them; the AI only explains, later."""
    fails = "below" if hit["direction"] == 1 else "above"
    said = f"{verdict['words']}. AI explanation coming" if (verdict or {}).get("words") else "AI read coming"
    return (f"{pos.get('underlying')} at its {timeframe} 20 EMA {hit['line']:,.2f}. Fails {fails} {hit['failure_level']:,.2f}. "
            f"{said}, up to {limit:.0f} s. {record_line}.")


def change_alert_text(pos: dict[str, Any], before: str, after: str, facts: dict[str, Any], record_line: str,
                      source: str | None = None) -> str:
    """``source``: the verdict's (numeric model, base rate; T-3623); None for a read from before the verdict, the AI's."""
    wrong = (facts.get("proves_it_wrong") or {}).get("words")
    who = f"Read by the {source}" if source else "AI read"
    return f"{pos.get('underlying')} {who} changed: {before} to {after}. {wrong}. {record_line}."


class PullbackWatch:
    """The trigger pass of the PersonalTracker. ``tick`` starts it as its own task and returns at once."""

    def __init__(self, tracker: Any) -> None:
        self.tracker = tracker
        self._task: asyncio.Task | None = None
        self._minutes: dict[str, tuple[datetime, dict[str, list[rule.Candle]], str | None]] = {}
        self._rows: dict[str, list[Any]] = {}       # underlying -> the minute rows its candles came from
        self._day_rows: dict[tuple[str, date], list[Any]] = {}
        self._tokens: dict[str, int] = {}   # underlying -> its instrument token, read with its bars
        self._day_facts: dict[tuple[str, int, date], dict[str, dict[str, Any]]] = {}
        self._members: tuple[date, dict[str, Any] | None] | None = None   # T-3204: the day's sector list
        self._futures: tuple[date, dict[str, dict[str, Any]] | None] | None = None   # T-3204: root -> near future
        self._oi: dict[tuple[str, date], list[tuple[float, float, float | None]]] = {}   # (root, day) -> OI samples
        self._oi_sampled_at = 0.0
        self._oi_why: str | None = None   # why the last sample read failed, said by the fact
        self.state: dict[str, Any] = {"last_pass_at": None, "reads_started": 0, "last_error": None}

    def tick(self, now: datetime) -> None:
        """Called once per in-session pass. Never blocks it and never raises into it."""
        cfg = load_config()
        if not cfg.get("enabled") or (self._task is not None and not self._task.done()):
            return
        self._task = asyncio.create_task(self._guarded(now, cfg))

    async def _guarded(self, now: datetime, cfg: dict[str, Any]) -> None:
        try:
            await self.pass_once(now, cfg)
            self.state.update(last_pass_at=now.isoformat(), last_error=None)
        except Exception as exc:   # a read must never touch the tracker: recorded and logged, the next pass tries again
            self.state["last_error"] = type(exc).__name__
            log.warning("pullback_read_pass_failed error=%s", type(exc).__name__, extra={"error_class": type(exc).__name__})

    def in_session(self, now: datetime) -> bool:
        return shared.session.load().in_continuous(now, "FO")

    async def pass_once(self, now: datetime, cfg: dict[str, Any]) -> int:
        self.tracker.initialize()
        async with httpx.AsyncClient(timeout=5.0) as client:
            await self._poll(client, now)
            if not self.in_session(now):
                return 0
            return await self._trigger_pass(client, now, cfg)

    async def _trigger_pass(self, client: httpx.AsyncClient, now: datetime, cfg: dict[str, Any]) -> int:
        with self.tracker.repo.connect() as conn:
            open_legs = list(self.tracker._open_rows(conn).values())
            pending = dict(conn.execute("SELECT position_id, COUNT(*) FROM personal_pullback_reads WHERE state=? "
                                        "GROUP BY position_id", (PENDING,)).fetchall())
        s = rule.settings_of(cfg)
        await self._sample_oi(client, open_legs, now)
        started = 0
        for pos in open_legs:
            direction = rule.gains_when_underlying(pos)
            quote_ = pos.get("underlying_quote") or {}
            price = _n(quote_.get("ltp"))
            if direction is None or price is None or not self.tracker._underlying_fresh(quote_, now):
                continue
            if pending.get(pos["id"]) or sum(pending.values()) >= int(cfg["max_pending_reads"]):
                continue   # the model is busy with this leg, or with enough already; a later candle reads it
            candles = await self._candles(client, str(pos.get("underlying")), now)
            if candles is None:
                continue
            frames, source = candles
            for timeframe in cfg["timeframes"]:
                hit = rule.trigger(price, direction, frames[timeframe], s)
                if hit is None:
                    continue
                read_id = read_id_of(pos["id"], timeframe, hit["candle"].at)
                with self.tracker.repo.connect() as conn:
                    seen = conn.execute("SELECT 1 FROM personal_pullback_reads WHERE read_id=?", (read_id,)).fetchone()
                if seen:
                    continue
                await self._start_read(client, pos, timeframe, hit, frames, source, open_legs, s, cfg, now, read_id)
                pending[pos["id"]] = pending.get(pos["id"], 0) + 1
                started += 1
                break   # one read per position at a time: a dip on both clocks is one state change
        self.state["reads_started"] += started
        return started

    async def _candles(self, client: httpx.AsyncClient, underlying: str, now: datetime):
        """Closed 5 and 15 minute candles of a name from the collector's closed 1-minute bars (no Kite call), read once per
        5-minute candle. None when the collector does not hold the name."""
        from trades.personal_config import _signal_engine_symbol
        mark = bucket_open(now, 5, SESSION_GRID)
        held = self._minutes.get(underlying)
        if held is not None and held[0] == mark:
            return held[1], held[2]
        base = self.tracker.cfg.signal_engine_base
        try:
            symbol = quote(_signal_engine_symbol(underlying), safe="")
            view = (await client.get(f"{base}/indicators/{symbol}")).json()
            token = int(view["instrument_token"])
            body = (await client.get(f"{base}/bars/{token}")).json()
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        parsed = parse_bars_body(body)
        if parsed is None:
            return None
        rows, _covers, through = parsed
        self._tokens[underlying] = token
        self._rows[underlying] = rows
        frames = {tf: rule.closed_candles(rows, minutes, through) for tf, minutes in rule.TIMEFRAME_MINUTES.items()}
        source = "nearest future" if body.get("volume_source") == "INDEX_FUTURE" else "traded"
        self._minutes[underlying] = (mark, frames, source)
        return frames, source

    async def _higher(self, client: httpx.AsyncClient, underlying: str, direction: int, now: datetime) -> dict[str, dict]:
        """Daily and weekly trend from market-data's recorded candles (no Kite call), once a day per name and way."""
        today = now.astimezone(IST).date()
        key = (underlying, direction, today)
        if key not in self._day_facts:
            start = (today - timedelta(days=400)).strftime("%Y-%m-%d 00:00:00")
            end = today.strftime("%Y-%m-%d 00:00:00")
            try:
                got = await client.get(recorded_url(), params={"symbol": underlying, "from": start, "to": end})
                rows = (got.json().get("bars") or {}).get("day") if got.status_code == 200 else []
            except (httpx.HTTPError, ValueError, AttributeError):
                rows = []
            self._day_facts = {k: v for k, v in self._day_facts.items() if k[2] == today}
            self._day_facts[key] = day_and_week(rows or [], direction, today)
            self._day_rows = {k: v for k, v in self._day_rows.items() if k[1] == today}
            self._day_rows[(underlying, today)] = rows or []
        return self._day_facts[key]

    async def _sector(self, client: httpx.AsyncClient, underlying: str, now: datetime) -> dict[str, Any]:
        """T-3204: the stock's sector from the broker's NIFTY 500 member list, read once a day (a failed read is retried
        on the next read, never guessed)."""
        today = now.astimezone(IST).date()
        if self._members is None or self._members[0] != today or self._members[1] is None:
            try:
                got = await client.get(f"{broker_base()}/kite/dashboard/members", params={"symbol": SECTOR_LIST})
                body = got.json() if got.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                body = None
            self._members = (today, body if isinstance(body, dict) else None)
        return sector_fact(underlying, self._members[1])

    async def _near_futures(self, client: httpx.AsyncClient, today: date) -> dict[str, dict[str, Any]] | None:
        """T-3204: root -> near-month future from market-data's held NFO list, once a day (a failed read is retried on
        the next sample, never guessed)."""
        if self._futures is None or self._futures[0] != today or self._futures[1] is None:
            from shared.contracts import market_data_client
            try:
                rows = await market_data_client.instruments(client, "NFO")
                found = near_futures(rows, today)
            except (httpx.HTTPError, ValueError):
                found = None
            self._futures = (today, found)
        return self._futures[1]

    async def _sample_oi(self, client: httpx.AsyncClient, open_legs: list[dict[str, Any]], now: datetime) -> None:
        """T-3204: once a minute, the open interest of the near-month future of every name with an open leg, from the
        collector's stream (leasing the token keeps it subscribed while the leg is open)."""
        if now.timestamp() - self._oi_sampled_at < OI_SAMPLE_SECONDS:
            return
        roots = sorted({fut_root(p.get("underlying")) for p in open_legs if p.get("underlying")})
        if not roots:
            return
        self._oi_sampled_at = now.timestamp()
        today = now.astimezone(IST).date()
        futures = await self._near_futures(client, today)
        if futures is None:
            self._oi_why = "the NFO instrument list could not be read"
            return
        wanted = {futures[r]["token"]: r for r in roots if r in futures}
        if not wanted:
            return
        from shared.observability.service_token import service_headers
        try:
            got = await client.post(f"{self.tracker.cfg.signal_engine_base}/ticks/latest", headers=service_headers(),
                                    params={"tokens": ",".join(str(t) for t in sorted(wanted)), "tier": "D"})
            ticks = (got.json().get("ticks") or {}) if got.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            ticks = None
        if not isinstance(ticks, dict):
            self._oi_why = "the collector's stream could not be read"
            return
        self._oi_why = None
        self._oi = {k: v for k, v in self._oi.items() if k[1] == today}
        for token, root in wanted.items():
            row = ticks.get(str(token)) or {}
            oi, epoch = row.get("oi"), row.get("recv_epoch")
            if not isinstance(oi, (int, float)) or isinstance(oi, bool) or not isinstance(epoch, (int, float)):
                continue
            if datetime.fromtimestamp(epoch, IST).date() != today:
                continue   # a packet of an earlier day is not today's open interest
            kept = self._oi.setdefault((root, today), [])
            if kept and kept[-1][0] >= epoch:
                continue   # no new packet since the last sample
            kept.append((float(epoch), float(oi), _n(row.get("ltp"))))
            del kept[:-OI_SAMPLES_KEPT]

    def _futures_oi(self, underlying: str, direction: int, now: datetime) -> dict[str, Any]:
        root, today = fut_root(underlying), now.astimezone(IST).date()
        futures = self._futures[1] if self._futures is not None and self._futures[0] == today else None
        if futures is None:
            return not_available(self._oi_why or "the NFO instrument list was not read")
        return futures_oi_fact(futures.get(root), self._oi.get((root, today)) or [], now, direction, self._oi_why)

    async def _start_read(self, client, pos, timeframe, hit, frames, source, open_legs, s, cfg, now, read_id) -> None:
        direction = hit["direction"]
        market = dict(await self._higher(client, str(pos.get("underlying")), direction, now))
        nifty = await self._candles(client, "NIFTY", now)
        market["nifty"] = market_fact(nifty[0]["5m"] if nifty else None, s, direction, "NIFTY")
        book = book_fact(open_legs, now)
        other = next((tf for tf in cfg["timeframes"] if tf != timeframe), None)
        other_state = rule.line_state(frames[other], s) if other else None
        other_line = None if other_state is None else {"timeframe": other, "line": _n(other_state["line"]),
                                                       "trend_same_way": other_state["trend"] == direction}
        with self.tracker.repo.connect() as conn:
            own = own_record_fact(conn, pos, now, int(cfg["own_record_days"]))
        sector = await self._sector(client, str(pos.get("underlying")), now)
        facts = build_facts(pos, timeframe, hit, frames[timeframe], s, cfg, now, market=market, own_record=own, book=book,
                            other_line=other_line, volume_source=source, sector=sector,
                            futures_oi=self._futures_oi(str(pos.get("underlying")), direction, now))
        numbers = None
        if cfg.get("model_probability"):
            await self._higher(client, "NIFTY", direction, now)
            today = now.astimezone(IST).date()
            try:
                numbers = model_facts(pos, timeframe, hit, frames, self._rows.get(str(pos.get("underlying"))) or [],
                                      self._day_rows.get((str(pos.get("underlying")), today)) or [], nifty[0] if nifty else None,
                                      self._day_rows.get(("NIFTY", today)) or [], now, facts["time_left"].get("session_minutes_left"))
            except (ValueError, IndexError, KeyError, TypeError, ZeroDivisionError) as exc:   # the read goes on without a number
                log.warning("pullback_model_facts_failed error=%s", type(exc).__name__, extra={"error_class": type(exc).__name__})
        limit = float(cfg["ai_limit_seconds"])
        session = now.astimezone(IST).date().isoformat()
        with self.tracker.repo.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO personal_pullback_reads (read_id, position_id, session, timeframe, candle_at,"
                         " at, facts, state, record_line) VALUES (?,?,?,?,?,?,?,?,?)",
                         (read_id, pos["id"], session, timeframe, hit["candle"].at.isoformat(), now.isoformat(),
                          json.dumps(facts, allow_nan=False), PENDING, RECORD_NOT_AVAILABLE))
        answer = await self._post(client, pos, timeframe, hit, facts, book, cfg, now, read_id, limit, numbers)
        record_line = (answer or {}).get("record_line") or RECORD_NOT_AVAILABLE
        model = {k: (answer or {}).get(k) for k in MODEL_KEYS if (answer or {}).get(k)}
        with self.tracker.repo.connect() as conn:
            if answer is None:
                conn.execute("UPDATE personal_pullback_reads SET state='NOT_AVAILABLE', reason=?, record_line=? WHERE read_id=?",
                             (AI_NOT_AVAILABLE, record_line, read_id))
            else:   # the model's numbers and the verdict come back at once and show before the AI's words
                conn.execute("UPDATE personal_pullback_reads SET record_line=?, ai=?, read=? WHERE read_id=?",
                             (record_line, json.dumps(model) if model else None, (model.get("verdict") or {}).get("read"), read_id))
            first = conn.execute("SELECT COUNT(*) FROM personal_pullback_reads WHERE position_id=? AND session=?",
                                 (pos["id"], session)).fetchone()[0] == 1
            if first:   # the first read of this leg today: one alert, facts first, the answer updates the panel
                self.tracker._emit(conn, pos, PULLBACK_READ, read_id, pos.get("ltp"), now,
                                   first_alert_text(pos, timeframe, hit, limit, record_line, model.get("verdict")),
                                   {"pullback_read": read_id, "label": "AI"})

    async def _post(self, client, pos, timeframe, hit, facts, book, cfg, now, read_id, limit, numbers=None) -> dict[str, Any] | None:
        url, token = _ai()
        if not token:
            return None
        inputs = add_inputs(pos, hit, book, now)
        scoring = {"failure_level": hit["failure_level"], "direction": hit["direction"], "underlying": pos.get("underlying"),
                   "underlying_token": self._tokens.get(str(pos.get("underlying"))),
                   "instrument_token": pos.get("instrument_token"), "price_at_read": _n(pos.get("ltp")),
                   "lot_size": _n(pos.get("lot_size")), "gains_when_price": "rises" if _sign(pos) > 0 else "falls"}
        body = {"read_id": read_id, "position_id": pos["id"], "tradingsymbol": pos.get("tradingsymbol"),
                "underlying": pos.get("underlying"), "timeframe": timeframe, "candle_at": hit["candle"].at.isoformat(),
                "trigger_at": now.isoformat(), "limit_seconds": limit, "scoring": scoring,
                "context": {"facts": facts, "add_cap_lots": int(cfg["add_cap_lots"]) if inputs else 0,
                            "lane": "index" if is_index(str(pos.get("underlying"))) else "stock", "underlying": pos.get("underlying"),
                            "tested_record": str(cfg["tested_record"]), "add_inputs": inputs, **({"model_facts": numbers} if numbers else {})}}
        try:
            response = await client.post(f"{url}/v1/pullback/reads", json=body, headers={"Authorization": f"Bearer {token}"})
            return response.json() if response.status_code == 202 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def _poll(self, client: httpx.AsyncClient, now: datetime) -> int:
        """Bring pending reads up to date from ai/ and raise the one alert a change of read earns."""
        waiting = await asyncio.to_thread(self._waiting)   # T-4204: never a SQLite wait on the event loop
        url, token = _ai()
        done = 0
        for position_id in waiting:
            try:
                got = await client.get(f"{url}/v1/pullback/reads", params={"position_id": position_id},
                                       headers={"Authorization": f"Bearer {token}"})
                rows = got.json()["reads"] if got.status_code == 200 else None
            except (httpx.HTTPError, ValueError, KeyError):
                rows = None
            with self.tracker.repo.connect() as conn:
                if rows is None:
                    done += self._expire_local(conn, position_id, now)
                    continue
                done += self._store_answers(conn, position_id, rows, now)
        return done

    def _waiting(self) -> list[str]:
        with self.tracker.repo.connect() as conn:
            return [r[0] for r in conn.execute("SELECT DISTINCT position_id FROM personal_pullback_reads WHERE state=?",
                                               (PENDING,))]

    def _expire_local(self, conn, position_id: str, now: datetime) -> int:
        """ai/ cannot be asked: past the stated limit the read ends here too, and the facts stand."""
        limit = float(load_config()["ai_limit_seconds"])
        cursor = conn.execute("UPDATE personal_pullback_reads SET state='NOT_AVAILABLE', reason=? WHERE position_id=? AND state=? "
                              "AND at < ?", (AI_NOT_AVAILABLE, position_id, PENDING, (now - timedelta(seconds=limit)).isoformat()))
        return cursor.rowcount

    def _store_answers(self, conn, position_id: str, rows: list[dict], now: datetime) -> int:
        done = 0
        for row in sorted(rows, key=lambda r: str(r.get("trigger_at"))):
            if row.get("state") == PENDING:
                continue
            ai = {k: row.get(k) for k in ("confidence", "why", "add", "provider", "model", "seconds", "answered_at") + MODEL_KEYS}
            ai["ai_read"] = row.get("read")   # T-3623: the AI's own call, shown and scored apart; never the verdict
            read = (row.get("verdict") or {}).get("read") or row.get("read")
            cursor = conn.execute(
                "UPDATE personal_pullback_reads SET state=?, read=?, ai=?, reason=?, record_line=COALESCE(?, record_line) "
                "WHERE read_id=? AND state=?", (row["state"], read, json.dumps(ai), row.get("reason"),
                                                row.get("record_line"), row["read_id"], PENDING))
            if cursor.rowcount and read:
                self._alert_if_changed(conn, position_id, {**row, "read": read}, now)
            done += cursor.rowcount
        return done

    def _alert_if_changed(self, conn, position_id: str, row: dict[str, Any], now: datetime) -> None:
        """Sound only at a change of read: the first answer of the day updates the panel quietly, a later different one
        raises its own kind of alert, which ends the previous kind's (config/alerts.yaml supersedes)."""
        session = now.astimezone(IST).date().isoformat()
        before = conn.execute("SELECT read FROM personal_pullback_reads WHERE position_id=? AND session=? AND read IS NOT NULL "
                              "AND read_id<>? ORDER BY at DESC LIMIT 1", (position_id, session, row["read_id"])).fetchone()
        if before is None or before[0] == row["read"]:
            return
        pos = next((p for p in self.tracker._open_rows(conn).values() if p["id"] == position_id), None)
        if pos is None:
            return
        facts = json.loads(conn.execute("SELECT facts FROM personal_pullback_reads WHERE read_id=?", (row["read_id"],)).fetchone()[0])
        self.tracker._emit(conn, pos, READ_KINDS[row["read"]], row["read_id"], pos.get("ltp"), now,
                           change_alert_text(pos, before[0], row["read"], facts, row.get("record_line") or RECORD_NOT_AVAILABLE,
                                             (row.get("verdict") or {}).get("source")),
                           {"pullback_read": row["read_id"], "label": (row.get("verdict") or {}).get("label") or "AI"})


def panel(conn, position_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """The panel's whole body from what is stored: never waits for ai/ or for any source."""
    rows = conn.execute("SELECT read_id, timeframe, candle_at, at, facts, state, read, ai, reason, record_line "
                        "FROM personal_pullback_reads WHERE position_id=? ORDER BY at DESC LIMIT 12", (position_id,)).fetchall()
    reads = []
    for row in rows:
        ai = json.loads(row["ai"]) if row["ai"] else {}
        reads.append({"read_id": row["read_id"], "timeframe": row["timeframe"], "candle_at": row["candle_at"], "at": row["at"],
                      "state": row["state"], "read": row["read"], "reason": row["reason"], "record_line": row["record_line"],
                      "facts": json.loads(row["facts"]), **{k: v for k, v in ai.items() if k != "read"}})
    return {"title": "Pullback read", "label": "AI", "tested_record": cfg["tested_record"],
            "limit_seconds": cfg["ai_limit_seconds"], "cap_lots": cfg["add_cap_lots"], "cap_label": "UNCALIBRATED",
            "note": "Read of the facts by AI. It places nothing and blocks nothing; you decide.", "reads": reads}


def pullback_router(tracker: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/positions/{position_id}/pullback-read")
    def pullback_panel(position_id: str) -> dict[str, Any]:
        tracker.initialize()
        with tracker.repo.connect() as conn:
            return panel(conn, position_id, load_config())
    return router

