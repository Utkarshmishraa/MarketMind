"""Pure helpers of the option-chain / quotes service (structure A4, 29 Oct 2026; moved unchanged out of
market_data/chain.py): serve and settle windows, Kite timestamps, engine ticks as quote bodies, the last-session move
and the chain-derived OI / ATM views. No I/O, no cache, no Kite call. ``market_session`` and the labels that read it
(label_chain, label_indices) stay in chain.py: the session answer is the calendar family's listed copy (T-904)."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, time as dtime, timedelta

import shared.session
import stream_quote
from market_data.options import IST

# Technical bound, no trading value (T-1314, chain.py ENGINE_* block): an engine tick older than this is not used.
ENGINE_TICK_MAX_AGE = 10.0
FEED_WS, FEED_REST = "KITE_WEBSOCKET", "KITE_REST"
ATM_BAND_STEPS = 2   # T-1175: the chain rows that matter for LIVE are ATM +-2 strikes: the band active_strikes_from_chain
# serves and config/insight_signals.yaml atm_signals.steps (2) / config/market_context.yaml atm_strikes_each_side (2) use
LAST_SESSION_SOURCE = "KITE_DAILY_CANDLES"   # T-1086: the previous session's move comes from Kite daily candle closes


def serve_window(built: datetime | None, in_session: float, since: datetime | None) -> float:
    """How old (seconds) a cached Kite answer made at wall time ``built`` may be and still answer a reader at once;
    ``since`` is shared.session.quiet_since() of the read (one schedule read per request; the one quiet-market rule
    of market_data and the server). T-1690 / T-1701: an answer made after the close that began the current quiet spell holds the values the exchange shows until the next pre-open, so it is
    served whatever its age (math.inf). In session, pre-open, on an unverified day, or for an answer made before that
    close: ``in_session``. The one rule of the chain, the index list and /quotes (T-1716)."""
    return math.inf if built is not None and since is not None and built >= since else in_session


def quiet_rows(rows: dict, since: datetime | None) -> dict:
    """T-1928: the kept /quotes REST rows ({name: {"wall": ISO IST, "body": {...}}}) still served whatever their age:
    fetched at or after ``since`` (shared.session.quiet_since: the close that began this quiet spell; serve_window's
    rule). None (in session, pre-open, an unverified day) keeps nothing."""
    if since is None or not isinstance(rows, dict):
        return {}
    out = {}
    for name, row in rows.items():
        try:
            wall = datetime.fromisoformat(row["wall"])
        except (KeyError, TypeError, ValueError):
            continue
        if wall.tzinfo is not None and wall >= since and isinstance(row.get("body"), dict):
            out[name] = row
    return out


def build_is_final(built: datetime | None, settled: datetime | None) -> bool:
    """T-1748: a cached Kite answer made at or after ``settled`` (shared.session.settled_since of the read: the bars of
    this quiet spell are final) holds what Kite serves until the next pre-open, so no rebuild may start for it (before:
    every read past the TTL started a background Kite rebuild of values that cannot change). False while prices can
    move, while the close's bars are settling, on an unverified day, or for an answer made before that instant."""
    return built is not None and settled is not None and built >= settled


def completed_days(before: date, days: int) -> tuple[datetime, datetime]:
    """The day-candle window of the ``days`` calendar days before ``before`` (completed days only): midnight to the last
    day's 23:59:59, the edges history_days splits into day pieces (``edges_are_clear``). T-1711 / T-1713: a window
    with other edges is an exact-window read, held in memory only, so every restart asked Kite again."""
    return (datetime.combine(before - timedelta(days=days), dtime(0, 0)),
            datetime.combine(before - timedelta(days=1), dtime(23, 59, 59)))


def kite_time(value) -> datetime | None:
    """Kite sends exchange timestamps as naive IST strings."""
    if not value:
        return None
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(value).replace("Z", "+00:00"))  # candles use +0530
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)
    return None if stamp.timestamp() <= 0 else stamp


def _tick_num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def tick_quote(tick) -> dict | None:
    """Pure: one engine watch tick as a Kite /quote-shaped dict, or None when it is not a fresh, complete book (ltp,
    two-sided top of depth, exchange time, at most ENGINE_TICK_MAX_AGE old). Volume / OI / previous close are kept
    when the tick carries them and left out otherwise (never invented)."""
    if not isinstance(tick, dict):
        return None
    ltp, bid, ask, age = (_tick_num(tick.get(k)) for k in ("ltp", "bid", "ask", "age_s"))
    stamp = kite_time(tick.get("exchange_ts"))
    if None in (ltp, bid, ask, age) or stamp is None or ltp <= 0 or age > ENGINE_TICK_MAX_AGE:
        return None
    traded = kite_time(tick.get("last_trade_ts"))
    q = {"last_price": ltp, "timestamp": stamp.astimezone(IST).isoformat(),
         "depth": {"buy": [{"price": bid, "quantity": 1}], "sell": [{"price": ask, "quantity": 1}]}}
    if traded is not None:
        q["last_trade_time"] = traded.astimezone(IST).isoformat()
    for src, key in (("volume", "volume"), ("oi", "oi")):
        if (v := _tick_num(tick.get(src))) is not None:
            q[key] = v
    if (close := _tick_num(tick.get("prev_close"))) is not None and close > 0:
        q["ohlc"] = {"close": close}
    return q


def equity_quote(tick: dict, kind: str, now: datetime) -> dict:
    """T-1148 (pure): one engine watch packet of a stock or index as a Kite /quote body (the fields /quotes readers use:
    last_price, timestamp, last_trade_time, volume, oi, ohlc, net_change, top of depth), plus ``feed`` KITE_WEBSOCKET
    and the ``stream`` block (stream_quote: LIVE, or QUIET labelled "last trade HH:MM"). ``timestamp`` is the packet's own
    exchange time, so a reader's own age rule still sees how old the price is. A field the packet lacks is left out,
    never invented; ``net_change`` is Kite's definition (last price minus the previous close) from the packet's own two."""
    ltp = _tick_num(tick.get("ltp"))
    stamp, traded = kite_time(tick.get("exchange_ts")), kite_time(tick.get("last_trade_ts"))
    q: dict = {"last_price": ltp, "timestamp": stamp.astimezone(IST).isoformat() if stamp else None}
    if traded is not None:
        q["last_trade_time"] = traded.astimezone(IST).isoformat()
    for key in ("volume", "oi"):
        if (v := _tick_num(tick.get(key))) is not None:
            q[key] = int(v) if v == int(v) else v
    ohlc = {k: v for k, src in (("open", "day_open"), ("high", "day_high"), ("low", "day_low"), ("close", "prev_close"))
            if (v := _tick_num(tick.get(src))) is not None and v > 0}
    if ohlc:
        q["ohlc"] = ohlc
    if ltp is not None and ohlc.get("close"):
        q["net_change"] = round(ltp - ohlc["close"], 2)
    bid, ask = _tick_num(tick.get("bid")), _tick_num(tick.get("ask"))
    if bid is not None or ask is not None:
        q["depth"] = {"buy": [{"price": bid}] if bid is not None else [], "sell": [{"price": ask}] if ask is not None else []}
    q["feed"], q["stream"] = FEED_WS, stream_quote.block(kind, tick, now)
    return q


def last_session_boundary(now: datetime) -> date:
    """G3 item 5: the day before which a session counts as COMPLETED for ``last_sessions``: in a quiet spell
    (shared.session.quiet_since) the day after the close that began it, so Friday evening's last session is Friday
    (before: Thursday until midnight); while prices can move, or on an unverified day (fail closed), today IST."""
    since = shared.session.quiet_since(now)
    return since.date() + timedelta(days=1) if since is not None else now.astimezone(IST).date()


def last_session_move(candles: list, today: date) -> tuple[dict | None, str | None]:
    """T-1086: (move, None) for the latest completed session before ``today`` from Kite daily candles
    ([timestamp, open, high, low, close, volume, ...]); (None, reason) when fewer than two completed closes exist.
    Daily candles exist only for sessions that traded, so the two latest are consecutive sessions.
    T-3880 (live 17 Nov 2026: Home said 'Yesterday's high and low not known' for 7 of 9 indexes): the move carried the
    close only. It now carries that session's ``high`` and ``low`` from the SAME daily candle (already read: no extra
    Kite call); None for both when the candle has no believable pair (missing, not positive, or the close outside
    them), never a filled value."""
    closes = []
    for c in candles or []:
        stamp = kite_time(c[0]) if c else None
        close = c[4] if c and len(c) > 4 else None
        if stamp and isinstance(close, (int, float)) and close > 0 and stamp.astimezone(IST).date() < today:
            closes.append((stamp.astimezone(IST).date(), float(close), c))
    closes.sort(key=lambda row: row[:2])
    if len(closes) < 2:
        return None, f"fewer than two completed daily closes before {today.isoformat()} in Kite daily candles"
    (prev_day, prev_close, _), (day, close, candle) = closes[-2], closes[-1]
    change = round(close - prev_close, 2)
    high, low = candle[2], candle[3]
    ranged = (all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (high, low))
              and low <= close <= high)
    return {"date": day.isoformat(), "close": round(close, 2), "change": change,
            "change_pct": round(change / prev_close * 100, 2),
            "high": round(float(high), 2) if ranged else None, "low": round(float(low), 2) if ranged else None,
            "previous_date": prev_day.isoformat(), "previous_close": round(prev_close, 2),
            "source": LAST_SESSION_SOURCE}, None


# T-3980 / T-3981 (live 17 and 19 Nov 2026, BANKEX: 'Live' and STRONG BEARISH per strike on 330-930 open puts, walls and
# straddle stated as facts, while the chain was KITE_STALE with no open interest near the price). The words a read says
# in place of a direction, and the one rule for 'untraded near the price'.
NOT_LIVE, NO_TRADES, TRADED = "NOT_LIVE", "NO_TRADES", "TRADED"


def traded_pair(ce_oi, ce_volume, pe_oi, pe_volume) -> bool:
    """A strike whose call AND put both have open positions and traded today (Kite's day volume): the least a build-up
    or a lean can be read from. No size threshold (none is measured here): zero or missing is the only test."""
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
               for v in (ce_oi, ce_volume, pe_oi, pe_volume))


def near_price_trades(legs, atm, step, closed: bool = False) -> dict:
    """Whether the chain traded near the price: every strike of ATM +-ATM_BAND_STEPS (the band label_chain judges
    freshness on) is a ``traded_pair``. ``legs``: (strike, call OI, call day volume, put OI, put day volume) per strike.
    Fail closed, as the freshness rule: one idle strike in the band, or no band at all, is NO_TRADES, with the strikes
    named. T-4019 (live 10 Dec 2026, before the open: "No NIFTY 50 options traded near the price on Wed 9 Dec"):
    out of session (``closed``) a chain with no day volume on ANY leg has had Kite's day counters reset, so volume says
    nothing there and the strikes are judged on open positions alone."""
    legs = list(legs)
    if closed and not any(isinstance(v, (int, float)) and v > 0 for row in legs for v in (row[2], row[4])):
        legs = [(k, ce_oi, ce_oi, pe_oi, pe_oi) for k, ce_oi, _, pe_oi, _ in legs]
    band = sorted((row for row in legs if step and atm is not None
                   and abs(round((row[0] - atm) / step)) <= ATM_BAND_STEPS), key=lambda row: row[0])
    idle = [k for k, *sides in band if not traded_pair(*sides)]
    if not band:
        state, reason = NO_TRADES, f"no strike within {ATM_BAND_STEPS} strikes of the price in this chain"
    elif idle:
        state, reason = NO_TRADES, (f"{len(idle)} of {len(band)} strikes within {ATM_BAND_STEPS} strikes of the price have "
                                    f"a call or put with no trades today or no open positions "
                                    f"({', '.join(f'{k:g}' for k in idle)})")
    else:
        state, reason = TRADED, None
    return {"state": state, "band_steps": ATM_BAND_STEPS, "band_rows": len(band), "idle_strikes": idle, "reason": reason}


def no_direction(source: str | None, near: dict, stale_reason: str | None = None) -> dict | None:
    """{"word", "reason"} when a read may not say a direction (fail closed), else None: NOT_LIVE for a chain that is
    KITE_STALE (in session: its quotes near the price are old or its rebuild failed), NO_TRADES for a chain that did
    not trade near the price. A closed market's last chain keeps its words (it is labelled closed) unless untraded."""
    if source == "KITE_STALE":
        return {"word": NOT_LIVE, "reason": f"Not live: {stale_reason or 'the quotes near the price are old'}"}
    if near.get("state") == NO_TRADES:
        return {"word": NO_TRADES, "reason": f"No trades near the price: {near.get('reason')}"}
    return None


def oi_analytics_from_chain(chain: dict) -> dict:
    """OI analytics derived only from one option chain, so every value shares that chain's provider (T-150).
    T-3999 / T-3981: the read carries the chain's own ``freshness`` block (label_chain: the one freshness answer of
    the chain, its positions and its confluence) and ``near_price`` (near_price_trades). ``no_direction`` (a stale
    chain, or one untraded near the price) withholds every directional word: the writer-pressure side, each strike's
    net bias (every strike when not live, the idle strikes when untraded) and the straddle's state. The figures
    themselves stay, for the page to show marked."""
    stats = chain["_analytics"]
    near = near_price_trades([(r["strikePrice"], r["CE"].get("openInterest"), r["CE"].get("totalTradedVolume"),
                               r["PE"].get("openInterest"), r["PE"].get("totalTradedVolume"))
                              for r in chain.get("strikes") or []], chain.get("atm_strike"), chain.get("strike_step"),
                             closed=chain.get("source") == "KITE_CLOSED")
    freshness = chain.get("freshness")
    silent = no_direction(chain.get("source"), near, (freshness or {}).get("reason"))
    pressure, straddle, comparison = stats["pressure"], stats["straddle"], stats["strike_comparison"]
    if silent:
        every = silent["word"] == NOT_LIVE
        idle = set(near["idle_strikes"])
        pressure = {**pressure, "dominant_side": None} if pressure else pressure
        comparison = [{**row, "net_bias": None} if every or row["strike"] in idle else row for row in comparison]
        if straddle and (every or straddle.get("atm_strike") in idle):
            straddle = {**straddle, "status": None}
    return {"symbol": chain["symbol"], "spot_price": chain["spot_price"], "atm_strike": chain["atm_strike"],
            "pcr": stats["pcr"], "pcr_atm_5": stats["pcr_atm_5"], "max_pain": stats["max_pain"],
            "walls": stats["walls"], "pressure": pressure, "straddle": straddle,
            "timeline": [], "strike_comparison": comparison, "expiry": chain["expiry"],
            "source": chain["source"], "provider": chain.get("provider", "KITE"), "timestamp": chain["timestamp"],
            "freshness": freshness, "near_price": near, "no_direction": silent,
            "oi_change_status": chain["oi_change_status"]}


def active_strikes_from_chain(chain: dict) -> dict:
    """ATM±2 contracts derived only from one option chain (T-150: no mixing of providers)."""
    step, atm = chain["strike_step"], chain["atm_strike"]
    contracts, matrix = [], []
    for row in chain["strikes"]:
        offset = round((row["strikePrice"] - atm) / step)
        if abs(offset) > ATM_BAND_STEPS:
            continue
        tag = "ATM" if offset == 0 else f"ATM{offset:+d}"
        entry = {"strike": row["strikePrice"], "tag": tag, "label": f"{int(row['strikePrice'])} [{tag}]"}
        for side in ("CE", "PE"):
            s = row[side]
            contracts.append({"strike": row["strikePrice"], "strike_tag": tag, "option_type": side,
                              "label": f"{int(row['strikePrice'])} {side} [{tag}]", "ltp": s["lastPrice"],
                              "oi": s["openInterest"], "oi_chg": s["changeinOpenInterest"], "pChange": s["pChange"],
                              "buildup": s["buildup"], "bid": s["bidprice"], "ask": s["askPrice"],
                              "iv": s["impliedVolatility"], "tradingsymbol": s["tradingsymbol"]})
            entry[side.lower()] = {"ltp": s["lastPrice"], "oi": s["openInterest"], "oi_chg": s["changeinOpenInterest"],
                                   "pChange": s["pChange"], "volume": s["totalTradedVolume"], "buildup": s["buildup"]}
        ce, pe = row["CE"]["openInterest"], row["PE"]["openInterest"]
        entry["oi_difference"] = pe - ce if ce is not None and pe is not None else None
        entry["strike_pcr"] = round(pe / ce, 2) if ce and pe is not None else None
        matrix.append(entry)
    return {"success": True, "symbol": chain["symbol"], "spot_price": chain["spot_price"], "atm_strike": atm,
            "strike_step": step, "expiry": chain["expiry"], "active_contracts": contracts,
            "atm_2_matrix": {"symbol": chain["symbol"], "spot": chain["spot_price"], "atm": atm, "step": step,
                             "strikes": matrix},
            "source": chain["source"], "provider": chain.get("provider", "KITE"), "timestamp": chain["timestamp"]}
