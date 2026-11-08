"""T-3200: the facts the alert filter reads, known when the alert fires and nothing later. The search (``backtest.tools.alert_noise_search``) and the live pass read this one code.

``SymbolView`` holds one symbol's causal series; every indicator is recursive over the past, and ``read`` takes the last candle closed before the moment and days before the session. A test poisons every later bar and gets the same answer.
Every fact is signed with the idea: above zero is "with" for a call and for a put alike. A fact that cannot be read is NaN, and NaN fails a switch.

``market_regime`` (owner, 7 Nov 2026: "our system should perform similar in uptrend downtrend and sideways market"), declared before any result was read: NIFTY's closed day EMA 9/20 and closed week EMA 9/20 (``backtest.alert_filter.closed_day_week_trend``,
the one rule, days before the session only): both up = up (+1), both down = down (-1), otherwise sideways (0). It is known that morning and it lags: it is the regime as read, not what the day then did.
"""
from __future__ import annotations

import collections
import logging
import math
from bisect import bisect_left, bisect_right
from datetime import date, datetime
from typing import Mapping, Sequence

from ideas.ideas.series import IST, Bar
from shared.contracts import indicators as ind

_log = logging.getLogger(__name__)
REGIME_TREND = {"average": "EMA", "fast": 9, "slow": 20}
REGIME_WORDS = {1.0: "up", 0.0: "sideways", -1.0: "down"}
USUAL_HISTORY_DAYS = 21   # calendar days of closed 15-minute bars the live read asks for: 10 earlier sessions, holidays included (my_strategies warm_days, the slow pass's start)


def market_regime(closes: Sequence[tuple[date, float]], day: date) -> float:
    """+1 up, -1 down, 0 sideways, NaN when too few closed days and weeks are held."""
    from backtest import alert_filter as af   # lazy: the research evaluator, as my_strategies reads it
    answer = af.closed_day_week_trend(closes, day, REGIME_TREND)
    return math.nan if answer is None else float(answer)


FEATURES = ("d_ema", "w_ema", "st_day", "st_candle", "rsi_day", "rsi_candle", "vol_ratio", "close_pos", "reclaim_1", "reclaim_3", "reclaim_day", "stretch_pct", "stretch_atr", "nifty_open", "nifty_d",
            "nifty_w", "strength", "gift", "gap_own", "gap_nifty", "results", "minutes", "premium", "premium_lot", "dte", "half_spread", "depth_lots", "volume_lots", "oi_lots", "cheap", "agree", "is_index", "is_long", "regime", "regime_with", "regime_fewer")


def _sign(x) -> float:
    return math.nan if x is None or x != x else float((x > 0) - (x < 0))


class SymbolView:
    """Causal series of one symbol, read at a moment by ``read``. Indicators are recursive over the past only; the read takes the last closed candle before the moment."""

    def __init__(self, bars: list[Bar], daily: list[tuple]) -> None:
        self._weekly: dict[date, float] = {}
        self._regimes: dict[date, float] = {}
        self.bars, self.closes_at = bars, [b.ts.timestamp() for b in bars]
        spans = [(self.closes_at[i + 1] - self.closes_at[i]) if i + 1 < len(bars) else 60.0 for i in range(len(bars))]
        self.bar_end = [t + min(s, 300.0) for t, s in zip(self.closes_at, spans)]
        from backtest.core.data import resample   # the one anchored resampler; lazy, as my_strategies reads the research evaluator
        self.candles = resample(list(bars), 15) if bars else []
        c = self.candles
        self.c_open = [x.ts.timestamp() for x in c]
        self.c_end = [t + 900.0 for t in self.c_open]
        closes = [x.close for x in c]
        hi, lo = [x.high for x in c], [x.low for x in c]
        self.ema20 = ind.ema(closes, 20) if c else []
        self.st = ind.supertrend(hi, lo, closes, 7, 3.0)[1] if c else []
        self.rsi = ind.rsi(closes, 14) if c else []
        self.usual = self._usual(c)
        self.day_rows = daily
        self.days = [d[0] for d in daily]
        dc = [d[4] for d in daily]
        dh, dl = [d[2] for d in daily], [d[3] for d in daily]
        self.d_e9, self.d_e20 = (ind.ema(dc, 9), ind.ema(dc, 20)) if dc else ([], [])
        self.d_st = ind.supertrend(dh, dl, dc, 7, 3.0)[1] if dc else []
        self.d_rsi = ind.rsi(dc, 14) if dc else []
        self.d_atr = ind.atr(dh, dl, dc, 14) if dc else []
        self.d_close = dc
        self.first_of: dict[date, int] = {}
        for i, b in enumerate(bars):
            self.first_of.setdefault(b.session, i)

    @staticmethod
    def _usual(candles: list[Bar]) -> list[float | None]:
        """The same slot's mean volume over the last 10 earlier sessions, at least 5."""
        slots: dict[tuple, list[float]] = collections.defaultdict(list)
        out: list[float | None] = []
        for b in candles:
            key = (b.ts.hour, b.ts.minute)
            past = slots[key]
            out.append(sum(past[-10:]) / len(past[-10:]) if len(past) >= 5 else None)
            past.append(float(b.volume or 0))
        return out

    def weekly_sign(self, day: date) -> float:
        """The closed weeks' EMA 9/20 side; a week counts once a later calendar week has begun."""
        if day in self._weekly:
            return self._weekly[day]
        k = bisect_left(self.days, day)
        week = day.isocalendar()[:2]
        closes: dict[tuple, float] = {}
        for i in range(k):
            w = self.days[i].isocalendar()[:2]
            if w != week:
                closes[w] = self.d_close[i]
        values = list(closes.values())
        answer = math.nan
        if len(values) >= 21:
            fast, slow = ind.ema(values, 9)[-1], ind.ema(values, 20)[-1]
            answer = math.nan if fast is None or slow is None else _sign(fast - slow)
        self._weekly[day] = answer
        return answer

    def regime(self, day: date) -> float:
        """The owner's market regime as known that morning, from this index's closed days and weeks (``market_regime``). NaN when too few are held."""
        if day not in self._regimes:
            self._regimes[day] = market_regime(list(zip(self.days, self.d_close)), day)
        return self._regimes[day]

    def last_price(self, epoch: float) -> float | None:
        k = bisect_right(self.bar_end, epoch) - 1
        return self.bars[k].close if k >= 0 else None

    def session_open(self, day: date) -> float | None:
        i = self.first_of.get(day)
        return None if i is None else self.bars[i].open

    def daily_read(self, day: date) -> int:
        """Index of the last day candle before ``day``; -1 when none within 7 days."""
        k = bisect_left(self.days, day) - 1
        return k if k >= 0 and (day - self.days[k]).days <= 7 else -1

    def read(self, epoch: float, day: date, direction: int) -> dict:
        f = dict.fromkeys(("d_ema", "w_ema", "st_day", "st_candle", "rsi_day", "rsi_candle", "vol_ratio", "close_pos", "reclaim_1", "reclaim_3", "reclaim_day", "stretch_pct", "stretch_atr", "gap_own"), math.nan)
        px = self.last_price(epoch)
        k = bisect_right(self.c_end, epoch) - 1
        if k >= 0:
            bar = self.candles[k]
            f["st_candle"] = direction * self.st[k] if self.st[k] is not None else math.nan
            if self.rsi[k] is not None:
                f["rsi_candle"] = 50 + direction * (self.rsi[k] - 50)
            if bar.session == day:
                if self.usual[k] and bar.volume:
                    f["vol_ratio"] = bar.volume / self.usual[k]
                span = bar.high - bar.low
                if span > 0:
                    f["close_pos"] = (bar.close - bar.low) / span if direction > 0 else (bar.high - bar.close) / span
            if k >= 3 and self.ema20[k - 3] is not None:
                crossed = [direction * (self.candles[j].close - self.ema20[j]) > 0 >= direction * (self.candles[j - 1].close - self.ema20[j - 1]) for j in (k, k - 1, k - 2)]
                f["reclaim_1"], f["reclaim_3"] = float(crossed[0]), float(any(crossed))
        d = self.daily_read(day)
        if d >= 0 and self.d_e20[d] is not None and self.d_e9[d] is not None:
            f["d_ema"] = direction * _sign(self.d_e9[d] - self.d_e20[d])
            f["w_ema"] = direction * self.weekly_sign(day)
            if self.d_st[d] is not None:
                f["st_day"] = direction * float(self.d_st[d])
            if self.d_rsi[d] is not None:
                f["rsi_day"] = 50 + direction * (self.d_rsi[d] - 50)
            if d >= 3 and self.d_e20[d - 3] is not None:
                f["reclaim_day"] = float(any(direction * (self.d_close[j] - self.d_e20[j]) > 0 >= direction * (self.d_close[j - 1] - self.d_e20[j - 1]) for j in (d, d - 1, d - 2)))
            if px:
                f["stretch_pct"] = direction * (px / self.d_e20[d] - 1) * 100
                if self.d_atr[d]:
                    f["stretch_atr"] = direction * (px - self.d_e20[d]) / self.d_atr[d]
            first = self.session_open(day)
            if first:
                f["gap_own"] = direction * (first / self.d_close[d] - 1) * 100
        return f


def features_of(ev: dict, view: SymbolView, nifty: SymbolView, gift: dict, results: dict, minute_of_day: float) -> dict:
    """One event's features at ``ev['at']`` (epoch), reading nothing after it."""
    epoch, direction = ev["at"], ev["direction"]
    day = date.fromisoformat(ev["session"])
    f = view.read(epoch, day, direction)
    n = nifty.read(epoch, day, direction)
    f["nifty_d"], f["nifty_w"], f["gap_nifty"] = n["d_ema"], n["w_ema"], n["gap_own"]
    f["nifty_open"], f["strength"] = math.nan, math.nan
    opened, now = nifty.session_open(day), nifty.last_price(epoch)
    if opened and now and nifty.bars[bisect_right(nifty.bar_end, epoch) - 1].session == day:
        move = (now / opened - 1) * 100
        f["nifty_open"] = direction * move
        own_open, own_now = view.session_open(day), view.last_price(epoch)
        if own_open and own_now and not ev["is_index"]:
            f["strength"] = direction * ((own_now / own_open - 1) * 100 - move)
    implied = gift.get(ev["session"])
    f["gift"] = direction * implied if implied is not None else math.nan
    known = (results or {}).get(ev["symbol"])
    if ev["is_index"]:
        f["results"] = 0.0
    elif results is None:   # the live pass reads this fact itself (results_fact): never a silent "no results"
        f["results"] = math.nan
    else:   # results today or tomorrow, as public when the alert fires; a stock with no stored date reads 0: the store is thin, the report says how thin
        f["results"] = float(any(0 <= (d - day).days <= 1 and str(k)[:19] <= datetime.fromtimestamp(epoch, IST).isoformat()[:19] for d, k in known or []))
    f["minutes"] = minute_of_day
    regime = nifty.regime(day)
    f["regime"], f["regime_with"] = regime, direction * regime
    f["regime_fewer"] = math.nan if regime != regime else float(direction * regime > 0 or (regime == 0 and f["vol_ratio"] >= 2.0))
    return f


def earlier_bars(five: list[Bar], fifteen: list[Bar], day: date) -> list[Bar]:
    """The closed sessions behind today's minutes: whichever held series reaches more of them. The 5-minute series covers 7 calendar days, 5 sessions in a full week and 4 after a holiday, too few for the usual volume (``SymbolView._usual``: the last 10 earlier
    sessions, at least 5); the 15-minute series the slow pass keeps covers ``USUAL_HISTORY_DAYS``, and the same 15-minute candles read from it, so live reads the research's usual. A tie keeps the 5-minute series."""
    short, long_ = [b for b in five if b.session < day], [b for b in fifteen if b.session < day]
    return long_ if len({b.session for b in long_}) > len({b.session for b in short}) else short


def market_facts(symbol: str, spot: str, direction: int, at: datetime, bars_of, daily_of, memo: dict | None = None) -> dict:
    """The bar and day facts of a live idea through the one reading above. ``bars_of(name)``: the bars held, closed days before today then today's minutes; ``daily_of(name)``: (session, open, high, low, close) of day candles."""
    memo = {} if memo is None else memo

    def view_of(name: str) -> SymbolView:
        key = (name, at.replace(second=0, microsecond=0))
        if key not in memo:
            memo.clear() if len(memo) > 64 else None
            memo[key] = SymbolView(bars_of(name), daily_of(name))
        return memo[key]

    day = at.astimezone(IST).date()
    from shared.contracts.kite_names import INDEX_SPOT_NAMES, index_root
    ev = {"at": at.timestamp(), "direction": direction, "session": day.isoformat(), "symbol": symbol, "is_index": index_root(symbol) is not None}
    out = features_of(ev, view_of(spot), view_of(INDEX_SPOT_NAMES["NIFTY"]), {}, None, 0.0)
    out.pop("minutes")    # the idea's own fact (contract_facts); gift and results come from their own reads below
    return out


# ── GIFT NIFTY and results, live ────────────────────────────────────────────────────────────
GIFT_READ_SLOTS = ("morning", "preopen")   # the night read is too far from the open: its holdout coverage fails (local-data/reviews/2026-11-07-gift-holdout)
_gift_held: dict[str, float] = {}


def hold_gift(estimate: Mapping | None) -> None:
    """Market-data's one estimate, as ``market_client.fetch_kite_indices`` receives it: keeps today's morning or pre-open read, read before the open. Nothing later replaces it: after the open the gap is history."""
    import shared.session
    if not isinstance(estimate, Mapping) or estimate.get("status") != "OK" or estimate.get("read_slot") not in GIFT_READ_SLOTS or not isinstance(estimate.get("implied_gap_pct"), (int, float)):
        return
    try:
        target = date.fromisoformat(str(estimate["target_session"]))
        read_at = datetime.fromisoformat(str(estimate["gift_at"]))
        opens = shared.session.session_open_at(target)
    except (KeyError, TypeError, ValueError):
        return
    if opens is not None and read_at < opens:
        _gift_held.clear()
        _gift_held[target.isoformat()] = float(estimate["implied_gap_pct"])


def gift_fact(direction: int, at: datetime) -> float:
    """The morning read's implied gap in %, signed with the idea: its side and its size. NaN when none is held for this session (market-data had none, or this service started after the open)."""
    implied = _gift_held.get(at.astimezone(IST).date().isoformat())
    return math.nan if implied is None else direction * implied


_events_read: dict = {}
EVENTS_READ_SECONDS = 300.0


def results_fact(symbol: str, at: datetime) -> float:
    """1 when the event calendar (``event_check``, the one reader of the market_events store) holds results of this stock today or tomorrow, 0 when every source was read, fresh and has none, NaN when that cannot be said. An index has no results."""
    from datetime import timedelta
    from ideas.ideas import event_check
    from shared.contracts.kite_names import index_root
    if index_root(symbol) is not None:
        return 0.0
    try:
        if not _events_read or at.timestamp() - _events_read["at"] > EVENTS_READ_SECONDS or at.timestamp() < _events_read["at"]:
            _events_read.update(at=at.timestamp(), inputs=event_check.shared_inputs())
        got = _events_read["inputs"]
        day = at.astimezone(IST).date()
        answer = event_check.evaluate(symbol, day, day + timedelta(days=1), now=at, sources=got["sources"], calendar=got["calendar"], universe=got["universe"], holidays=got["holidays"], schedule=got["schedule"])
    except Exception:   # stated as not known on the Why no alert list, never as "no results"
        _log.warning("alert_filter_results_unread symbol=%s", symbol, exc_info=True)
        return math.nan
    if any(e.get("kind") == "RESULTS" for e in answer.get("events") or []):
        return 1.0
    coverage = next((c for c in answer.get("coverage") or [] if c.get("kind") == "RESULTS"), None)
    return 0.0 if coverage is not None and coverage.get("state") == "OK" else math.nan


# ── a live idea's facts ─────────────────────────────────────────────────────────────────────
def held_quote(tradingsymbol: str | None) -> dict | None:
    """The quote body the ideas service holds for this contract, no read (the stream and the batch keep it fresh)."""
    from ideas.ideas import liquidity
    entry = liquidity.CACHE.get(liquidity._live_key(str(tradingsymbol or "").upper()))
    return entry[1] if entry and isinstance(entry[1], dict) else None


def quote_age_s(raw: Mapping | None, now: datetime) -> float | None:
    """How far the quote's own exchange time is from ``now``, in seconds, either way (a stamp after ``now`` is as far off as one before it). None: no quote, an unreadable stamp, or a stamp without its zone (never guessed)."""
    if not isinstance(raw, Mapping):
        return None
    try:
        stamp = datetime.fromisoformat(str(raw.get("timestamp")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None or now.tzinfo is None:
        return None
    return abs((now - stamp).total_seconds())


def decision_quote(held: Mapping | None, read: tuple | None, now: datetime, max_age_s: float) -> tuple[Mapping | None, str | None]:
    """T-3260: the quote the alert filter decides on, and why there is none. The held quote while it is within ``max_age_s`` of ``now``; else the pre-save read's quote (``entry_quotes``); else (None, the read's reason)."""
    age = quote_age_s(held, now)
    if age is not None and age <= max_age_s:
        return held, None
    quote, why = read if isinstance(read, tuple) and len(read) == 2 else (None, None)
    if isinstance(quote, Mapping):
        got = quote_age_s(quote, now)
        if got is not None and got <= max_age_s:
            return quote, None
        return quote, f"the quote read is {got:.0f} s from the alert (limit {max_age_s:.0f} s)" if got is not None else "the quote read has no exchange time"
    if why:
        return None, f"quote read failed: {why}"
    if held is not None:
        return held, f"the held quote is {age:.0f} s from the alert (limit {max_age_s:.0f} s)" if age is not None else "the held quote has no exchange time"
    return None, "no quote held and none read"


async def entry_quotes(ideas, known_events, now: datetime, max_age_s: float) -> dict[str, tuple[dict | None, str | None]]:
    """T-3260 (Muhurat 8 Nov: both live ideas held 'liquidity_unknown' while market-data quoted them fine): an INTRADAY option's contract is chosen by rule with no quote read, so at the save the in-memory cache
    held no live quote for it. Before the store's save, for every option idea that may sound and has a NEW entry event (not in ``known_events``) whose held quote is missing or more than ``max_age_s`` from ``now``,
    ONE waiting read of those contracts (``liquidity.prefetch_contract_quotes``: the engine stream, then one market-data option-quotes batch, its own <= 3 s timeout and backoff; it also refreshes the cache).
    Returns {tradingsymbol: (quote, None) or (None, why)} for the store to hand the filter. Never raises: a failed read is (None, its reason) and the filter fails closed on it."""
    from ideas.ideas import liquidity
    from ideas.ideas.level_check import ENTRY_TYPES
    wanted: dict[str, dict] = {}
    for idea in ideas or []:
        contract = getattr(idea, "contract", None) or {}
        symbol = str(contract.get("tradingsymbol") or "").upper()
        if getattr(idea, "kind", None) != "OPTION" or not getattr(idea, "notify", False) or not symbol or symbol in wanted:
            continue
        if not any(e.type in ENTRY_TYPES and e.event_id not in known_events for e in idea.events):
            continue
        age = quote_age_s(held_quote(symbol), now)
        if age is None or age > max_age_s:
            wanted[symbol] = {**contract, "tradingsymbol": symbol}
    if not wanted:
        return {}
    try:
        answers = await liquidity.prefetch_contract_quotes(list(wanted.values())) or {}
    except Exception as exc:  # noqa: BLE001 - a failed read is the reason the filter states, never a crash of the pass
        _log.warning("alert_filter_quote_read_failed contracts=%d error=%s", len(wanted), type(exc).__name__)
        return {s: (None, type(exc).__name__) for s in wanted}
    out: dict[str, tuple[dict | None, str | None]] = {}
    for symbol in wanted:
        answer = answers.get(symbol)
        if not (isinstance(answer, tuple) and len(answer) == 2):
            answer = await liquidity.fetch_contract_quote(symbol)   # this read's own answer: the backoff or pending reason
        quote, why = answer
        out[symbol] = (quote, None) if isinstance(quote, dict) else (None, str(why or "no quote came back"))
    return out


def contract_facts(idea, at: datetime) -> dict:
    """What the idea itself says: who, side, contract, premium, days to expiry, minutes since the session's open, the measured spread class."""
    import shared.session
    from option_charges import friction_for
    from shared.contracts.kite_names import index_root
    contract = idea.contract or {}
    side = contract.get("option_type")
    lot = contract.get("lot_size") or 0
    day = at.astimezone(IST).date()
    premium = float(idea.entry or 0.0)
    out = {"symbol": idea.symbol, "side": side, "tradingsymbol": contract.get("tradingsymbol"), "family": idea.family, "premium": premium, "premium_lot": premium * lot if lot else math.nan,
           "is_index": float(index_root(idea.symbol) is not None), "is_long": float(side == "CE"), "lot": lot,
           "minutes": (at - shared.session.fetch_start(day)).total_seconds() / 60}
    expiry = contract.get("expiry")
    out["dte"] = (date.fromisoformat(str(expiry)[:10]) - day).days if expiry else math.nan
    cell = friction_for(idea.symbol, premium, at) if premium else None
    out["cheap"] = float(cell["pct"] <= 0.5) if cell else math.nan
    return out


def quote_facts(raw: Mapping | None, lot: float, now: datetime, max_age_s: float) -> dict:
    """Spread, depth, volume and open interest from one held quote body; a quote too old, one-sided or crossed reads unknown."""
    out = {"half_spread": math.nan, "depth_lots": math.nan, "volume_lots": math.nan, "oi_lots": math.nan}
    if not raw or not lot:
        return out
    age = quote_age_s(raw, now)   # T-3260: no zone, unreadable, or too far from the alert either way: unknown (a naive stamp used to raise inside the save)
    if age is None or age > max_age_s:
        return out
    leg = raw.get("leg") or {}
    bid, ask = leg.get("bidprice") or 0, leg.get("askPrice") or 0
    if bid > 0 and ask > bid:
        out["half_spread"] = (ask - bid) / (ask + bid) * 100
    if leg.get("totalTradedVolume") is not None:
        out["volume_lots"] = float(leg["totalTradedVolume"]) / lot
    if leg.get("openInterest") is not None:
        out["oi_lots"] = float(leg["openInterest"]) / lot
    depth = raw.get("depth") or {}
    if depth.get("buy") and depth.get("sell"):
        out["depth_lots"] = min(sum(x[1] for x in depth["buy"]), sum(x[1] for x in depth["sell"])) / lot
    return out
