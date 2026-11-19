"""The numeric evidence for one channel idea (AI-labelled numbers, no language model, no order).

1. the contract: the post's underlying / strike / side / month mapped through Kite's instrument list (market-data);
2. is the entry still takeable at the latest quote (never a price that was not read: a stale quote is labelled stale);
3. which of OUR rule families fired on the same underlying within the window of the post, with that family's measured record;
4. after the day: what OUR recorded 1-minute bars say happened after their entry (best, worst, stop first or target first,
   the result at their exit);
5. the setup bucket and the channel's measured record for it (base_rates), beside our family's measured rate.

Every figure carries its basis. Nothing here is a gate, a prediction promise or an order.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from aiad.channel_watch import base_rates
from aiad.channel_watch.contracts import IST
from aiad.channel_watch.parser import Trade
from aiad.channel_watch.readers import ReadFailed, Readers, parse_time
from aiad.channel_watch.window import Clock, minutes_since_open
from aiad.intelligence.round3_metrics import wilson

INDEX_NAMES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}
LABEL = "AI"
UNCALIBRATED = "UNCALIBRATED"


def _float_env(name: str, default: float, low: float, high: float) -> float:
    try:
        return max(low, min(high, float(os.environ.get(name, str(default)))))
    except ValueError:
        return default


def takeable_slack_pct() -> float:
    """How far above their entry the option may be and still count as takeable, in percent (AIAD_CHANNEL_TAKEABLE_SLACK_PCT)."""
    return _float_env("AIAD_CHANNEL_TAKEABLE_SLACK_PCT", 3.0, 0.0, 50.0)


def quote_max_age_seconds() -> float:
    """The oldest quote that is read as live (AIAD_CHANNEL_QUOTE_MAX_AGE_SECONDS); older is labelled stale."""
    return _float_env("AIAD_CHANNEL_QUOTE_MAX_AGE_SECONDS", 60.0, 5.0, 900.0)


def family_window_minutes() -> float:
    """Minutes either side of the post that an idea of ours counts as 'on the same underlying' (AIAD_CHANNEL_FAMILY_WINDOW_MINUTES)."""
    return _float_env("AIAD_CHANNEL_FAMILY_WINDOW_MINUTES", 15.0, 1.0, 120.0)


# ---- 1. the contract -------------------------------------------------------------------------------------------------

def map_contract(trade: Trade, instruments: list[dict[str, Any]]) -> dict[str, Any]:
    """The Kite contract of the post: matched on underlying name, strike and CE / PE, the month and day when the post
    named them, else the nearest expiry from the post's day (said so). Never a guess between two different strikes."""
    c = trade.contract
    if c.side == "FUT":
        return {"state": "UNMAPPED", "reason": "a future: the option evidence does not apply"}
    day = trade.idea_time.astimezone(IST).date()
    rows = []
    for r in instruments:
        if str(r.get("name") or "").upper() != c.underlying or str(r.get("instrument_type") or "") != c.side:
            continue
        try:
            strike, expiry = float(r.get("strike")), date.fromisoformat(str(r.get("expiry"))[:10])
        except (TypeError, ValueError):
            continue
        if strike == c.strike and expiry >= day:
            rows.append((expiry, r))
    if c.month:
        rows = [(e, r) for e, r in rows if e.strftime("%b").upper() == c.month]
    if c.expiry_day:
        rows = [(e, r) for e, r in rows if e.day == c.expiry_day]
    if not rows:
        return {"state": "UNMAPPED", "reason": f"{c.underlying} {c.strike:g} {c.side} is not in Kite's instrument list for the posted expiry"}
    rows.sort(key=lambda er: er[0])
    expiry, row = rows[0]
    basis = ("the posted month and day" if c.expiry_day else
             "the first expiry of the posted month (the post names no day)" if c.month and len(rows) > 1 else
             "the posted month" if c.month else "the nearest expiry: the post names no month")
    return {"state": "OK", "tradingsymbol": row.get("tradingsymbol"), "token": row.get("instrument_token"),
            "lot_size": row.get("lot_size"), "expiry": expiry.isoformat(), "is_index": c.underlying in INDEX_NAMES, "basis": basis}


# ---- 2. takeable now ---------------------------------------------------------------------------------------------------

def _pct(value: float, base: float) -> float:
    return round((value / base - 1) * 100, 2)


def takeable(trade: Trade, quote: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Is their entry still takeable at the latest quote? Compares the price we would pay (the ask when quoted, else the
    last trade) with their entry, stop and first target. A stale quote is shown with its age and never called takeable."""
    base = {"entry": trade.entry, "stop": trade.stop, "first_target": (trade.targets or [None])[0], "label": LABEL}
    if not trade.priced:
        return {**base, "verdict": "TRIGGER", "words": "Their entry is a trigger level on the underlying, not a price you can compare with a quote."}
    if quote is None:
        return {**base, "verdict": "NO_QUOTE", "words": "No quote was read for this contract; nothing is claimed about its price."}
    leg = quote.get("leg") or {}
    ask, last = leg.get("askPrice"), leg.get("lastPrice")
    price, how = (ask, "ask") if isinstance(ask, (int, float)) and ask > 0 else (last, "last trade")
    if not isinstance(price, (int, float)) or price <= 0:
        return {**base, "verdict": "NO_QUOTE", "words": "The quote carries no price; nothing is claimed."}
    stamp = parse_time(quote.get("timestamp") or leg.get("timestamp"))
    age = round((now - stamp).total_seconds(), 1) if stamp else None
    out = {**base, "price": price, "price_basis": how, "quote_time": stamp.isoformat(timespec="seconds") if stamp else None,
           "age_seconds": age, "above_entry_pct": _pct(price, trade.entry)}
    if age is None or age > quote_max_age_seconds():
        return {**out, "verdict": "STALE",
                "words": f"The last {how} read was {price:g} at {stamp.strftime('%H:%M:%S') if stamp else 'an unknown time'}"
                         f" ({'age unknown' if age is None else f'{age:.0f} s old'}): not live, so not called takeable."}
    if trade.stop is not None and price <= trade.stop:
        return {**out, "verdict": "STOP_PASSED", "words": f"The {how} {price:g} is already at or under their stop {trade.stop:g}."}
    first = (trade.targets or [None])[0]
    if first is not None and price >= first:
        return {**out, "verdict": "TARGET_PASSED", "words": f"The {how} {price:g} is already at or above their first target {first:g}."}
    slack = takeable_slack_pct()
    pct = out["above_entry_pct"]
    if pct <= slack:
        return {**out, "verdict": "TAKEABLE",
                "words": f"The {how} {price:g} is {pct:+.1f}% against their entry {trade.entry:g} (within {slack:g}%): still takeable."}
    return {**out, "verdict": "ABOVE_ENTRY",
            "words": f"The {how} {price:g} is {pct:+.1f}% above their entry {trade.entry:g} (over the {slack:g}% allowed): the entry has moved."}


# ---- bars --------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Bar:
    """One candle: start time (IST), open, high, low, close."""
    at: datetime
    o: float
    h: float
    l: float
    c: float


def bars_from_candles(candles: list[Any]) -> list[Bar]:
    """Candles as Kite serves them ([time, open, high, low, close, ...]) or as dicts, oldest first; rows that do not parse are dropped."""
    out: list[Bar] = []
    for row in candles or []:
        try:
            if isinstance(row, dict):
                at = parse_time(row.get("time") or row.get("timestamp") or row.get("date"))
                o, h, l, c = (float(row[k]) for k in ("open", "high", "low", "close"))
            else:
                at = parse_time(row[0])
                o, h, l, c = (float(x) for x in row[1:5])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if at is not None:
            out.append(Bar(at, o, h, l, c))
    return sorted(out, key=lambda b: b.at)


def exp_average(values: list[float], length: int) -> float | None:
    """The exponential average of ``values`` (seeded with the first ``length`` values' mean); None when too few."""
    if len(values) < length:
        return None
    k = 2 / (length + 1)
    avg = sum(values[:length]) / length
    for v in values[length:]:
        avg = v * k + avg * (1 - k)
    return avg


def trend_up(bars5: list[Bar], at: datetime, clock: Clock) -> bool | None:
    """The 15-minute trend at ``at``: EMA 9 above EMA 20 of the closes of the last CLOSED 15-minute bars (grouped from the
    5-minute bars on the day's own grid, from the cash open). None when fewer than 20 closed bars or a day has no session."""
    closes: list[float] = []
    groups: dict[tuple[date, int], list[Bar]] = {}
    for b in bars5:
        opened = clock.session_open(b.at.date(), any_day=True)
        if opened is None:
            continue
        groups.setdefault((b.at.date(), int((b.at - opened).total_seconds() // 900)), []).append(b)
    for (_day, _slot), g in sorted(groups.items()):
        g.sort(key=lambda b: b.at)
        if len(g) == 3 and g[-1].at + timedelta(minutes=5) <= at:
            closes.append(g[-1].c)
    fast, slow = exp_average(closes, 9), exp_average(closes, 20)
    return None if fast is None or slow is None else fast > slow


# ---- 3. our families -------------------------------------------------------------------------------------------------

def our_record(families: dict[str, Any] | None, family: str, side: str) -> dict[str, Any] | None:
    """OUR family's measured record (the backtest families view): trades, first-target-before-stop rate with its Wilson 95 %
    interval, certification. Modelled prices on the development sessions: a different measure from the channel's."""
    for row in ((families or {}).get("families") or {}).get("rows") or []:
        if row.get("family") == family and (row.get("side") in (side, None, "")):
            n, rate = int(row.get("trades") or 0), row.get("t1_rate")
            if not n or rate is None:
                return None
            return {"family": family, "side": row.get("side"), "trades": n, "t1_rate": rate, "ci95": wilson(round(rate * n), n),
                    "certification": row.get("certification"), "from": row.get("from_session"), "to": row.get("to_session"),
                    "measure": "first target before the stop, modelled option prices, development sessions", "label": UNCALIBRATED,
                    "small_sample": n < base_rates.min_sample()}
    return None


def families_near(ideas: list[dict[str, Any]], trade: Trade, families: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Ideas of OUR rules on the post's underlying within the window of the post (either side), with each family's record."""
    window = family_window_minutes()
    out = []
    for i in ideas:
        if str(i.get("symbol") or "").upper() != trade.contract.underlying:
            continue
        at = parse_time(i.get("entry_at"))
        if at is None:
            continue
        minutes = round((at - trade.idea_time).total_seconds() / 60, 1)
        if abs(minutes) > window:
            continue
        side = ((i.get("contract") or {}).get("option_type")) or None
        out.append({"family": i.get("family"), "idea_id": i.get("idea_id"), "side": side, "at": at.isoformat(timespec="seconds"),
                    "minutes_from_post": minutes, "same_side": side == trade.contract.side if side else None,
                    "record": our_record(families, str(i.get("family")), side or trade.contract.side)})
    return sorted(out, key=lambda f: abs(f["minutes_from_post"]))


# ---- 4. after the day --------------------------------------------------------------------------------------------------

def after_day(trade: Trade, bars: list[Bar]) -> dict[str, Any]:
    """What our recorded 1-minute bars say happened after their entry. Bar level: a bar that holds both the stop and the
    first target is called ``same_bar`` (the order inside a minute is not recorded)."""
    src = "our recorded 1-minute option candles (market-data's history read)"
    if not trade.priced:
        return {"state": "NOT_JUDGED", "reason": "their entry is a trigger on the underlying, not a premium", "source": src}
    start = trade.idea_time.replace(second=0, microsecond=0)
    day_bars = [b for b in bars if b.at >= start and b.at.date() == start.date()]
    if not day_bars:
        return {"state": "NO_BARS", "reason": "we hold no 1-minute candles of this contract after the post", "source": src}
    end = trade.close_time if trade.close_time and trade.close_time.date() == start.date() else None
    window = [b for b in day_bars if end is None or b.at <= end.replace(second=0, microsecond=0)] or day_bars[:1]
    entry = float(trade.entry)
    best = max(window, key=lambda b: b.h)
    worst = min(window, key=lambda b: b.l)
    first_target = (trade.targets or [None])[0]
    first = "neither"
    for b in day_bars:
        stop_in = trade.stop is not None and b.l <= trade.stop
        target_in = first_target is not None and b.h >= first_target
        if stop_in and target_in:
            first = "same_bar"
        elif stop_in:
            first = "stop_first"
        elif target_in:
            first = "target_first"
        if first != "neither":
            break
    result: dict[str, Any] = {"state": "OK", "source": src, "label": LABEL, "bars": len(day_bars),
                              "open_vs_entry_pct": _pct(day_bars[0].o, entry), "entry_traded": any(b.l <= entry <= b.h for b in day_bars),
                              "best": {"price": best.h, "at": best.at.isoformat(timespec="minutes"), "pct": _pct(best.h, entry)},
                              "worst": {"price": worst.l, "at": worst.at.isoformat(timespec="minutes"), "pct": _pct(worst.l, entry)},
                              "first_event": first, "through": "their exit" if end else "the end of the day"}
    if end is not None:
        at_exit = next((b for b in day_bars if b.at == end.replace(second=0, microsecond=0)), None)
        if at_exit is not None:
            result["at_their_exit"] = {"close": at_exit.c, "pct": _pct(at_exit.c, entry),
                                       "their_price_in_bar": (at_exit.l <= trade.close_price <= at_exit.h) if trade.close_price is not None else None}
    return result


# ---- assembly --------------------------------------------------------------------------------------------------------

class EvidenceBuilder:
    """Builds the evidence of one trade from the readers. ``replay``: the quote is the recorded bar at the post minute
    (a past day), never a live quote, and the card says so."""

    def __init__(self, readers: Readers, clock: Clock, table: dict[str, Any] | None, now: datetime) -> None:
        self.readers, self.clock, self.table, self.now = readers, clock, table, now
        self._instruments: list[dict[str, Any]] | None = None
        self._families: dict[str, Any] | None = None

    def _instrument_list(self) -> list[dict[str, Any]]:
        if self._instruments is None:
            self._instruments = self.readers.instruments()
        return self._instruments

    def at_idea(self, trade: Trade, *, replay: bool = False) -> dict[str, Any]:
        """Everything known at the post: contract, takeable, families, bucket and the channel's measured record."""
        day = trade.idea_time.astimezone(IST).date()
        ev: dict[str, Any] = {"label": LABEL, "built_at": self.now.isoformat(timespec="seconds"), "mode": "replay" if replay else "live",
                              "notes": []}
        try:
            mapping = map_contract(trade, self._instrument_list())
        except ReadFailed as exc:
            mapping = {"state": "UNMAPPED", "reason": f"instrument list not read: {exc}"}
        ev["contract"] = mapping
        quote, quote_note = None, None
        if mapping["state"] == "OK":
            try:
                if replay:
                    quote = self._quote_from_bars(trade, mapping)
                else:
                    quote = self.readers.option_quote(str(mapping["tradingsymbol"]))
            except ReadFailed as exc:
                quote_note = f"quote not read: {exc}"
        ev["takeable"] = takeable(trade, quote, self.now)
        if quote_note:
            ev["notes"].append(quote_note)
        if replay:
            ev["notes"].append("replay: the price is our recorded 1-minute candle at the post minute, not a live quote")
        try:
            families = self._families if self._families is not None else self.readers.family_record()
            self._families = families
        except ReadFailed as exc:
            families = None
            ev["notes"].append(f"our families' record not read: {exc}")
        try:
            ev["our_families"] = families_near(self.readers.ideas_of(day), trade, families)
        except ReadFailed as exc:
            ev["our_families"] = None
            ev["notes"].append(f"our ideas not read: {exc}")
        trend = "unknown"
        if mapping["state"] == "OK" or trade.contract.side in ("CE", "PE"):
            try:
                start = self.clock.session_open(day, any_day=True)
                for _ in range(3):
                    start = self.clock.session_open(self.clock.previous_day(start.date()), any_day=True) or start
                bars5 = bars_from_candles(self.readers.underlying_bars(trade.contract.underlying, start, trade.idea_time))
                trend = base_rates.trend_flag(trend_up(bars5, trade.idea_time, self.clock), trade.contract.side)
            except (ReadFailed, ValueError, AttributeError) as exc:
                ev["notes"].append(f"underlying trend not read: {exc}")
        expiry = date.fromisoformat(mapping["expiry"]) if mapping.get("expiry") else None
        b = base_rates.bucket(is_index=trade.contract.underlying in INDEX_NAMES, side=trade.contract.side,
                              minutes=minutes_since_open(self.clock, trade.idea_time), sessions=self.clock.sessions_to(day, expiry) if expiry else None,
                              entry=trade.entry if trade.priced else None, stop=trade.stop, first_target=(trade.targets or [None])[0], trend=trend)
        ev["bucket"] = b
        ev["channel_record"] = base_rates.lookup(self.table, b)
        ev["win_chance"] = win_chance(ev["channel_record"], ev["our_families"])
        return ev

    def _quote_from_bars(self, trade: Trade, mapping: dict[str, Any]) -> dict[str, Any] | None:
        start = trade.idea_time.replace(second=0, microsecond=0)
        bars = bars_from_candles(self.readers.option_minutes(int(mapping["token"]), start, start + timedelta(minutes=5)))
        bar = next((b for b in bars if b.at >= start), None)
        if bar is None:
            return None
        return {"timestamp": bar.at.isoformat(), "leg": {"lastPrice": bar.o, "askPrice": None, "timestamp": bar.at.isoformat()}}

    def after(self, trade: Trade, contract: dict[str, Any]) -> dict[str, Any]:
        """The after-day check of one trade from our recorded bars."""
        if contract.get("state") != "OK":
            return {"state": "NOT_JUDGED", "reason": contract.get("reason") or "no contract", "label": LABEL}
        day = trade.idea_time.astimezone(IST).date()
        opened = self.clock.session_open(day, any_day=True)
        end = opened + timedelta(hours=7) if opened else trade.idea_time + timedelta(hours=7)
        try:
            bars = bars_from_candles(self.readers.option_minutes(int(contract["token"]), trade.idea_time.replace(second=0, microsecond=0), end))
        except ReadFailed as exc:
            return {"state": "NO_BARS", "reason": f"candles not read: {exc}", "label": LABEL}
        return after_day(trade, bars)


def win_chance(channel: dict[str, Any], families: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The two measured figures side by side (never merged, never a promise): the channel's record for the bucket, and the
    record of each of our families that fired near the post."""
    shown = (channel or {}).get("shown") or {}
    ours = [f["record"] for f in families or [] if f.get("record")]
    return {"label": UNCALIBRATED, "decision_support_only": True,
            "channel": ({"bucket_level": shown.get("level"), "ended_up": shown.get("ended_up"), "booked_up": shown.get("booked_up"),
                         "small_sample": channel.get("small_sample")} if shown else None),
            "ours": ours,
            "words": "Measured on past ideas, not a forecast: the channel's own posts and our families' modelled trades are different "
                     "measures and are not added together."}
