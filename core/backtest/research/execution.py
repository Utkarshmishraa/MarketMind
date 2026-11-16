"""Execution-aware outcome of one long-option alert (MM-MVP-024). SIMULATED.

The 10 Nov matrix judged an alert at the alert's ask and exited exactly at the stop, at T1 the moment a 1-minute bar
touched it, or at the plan-exit bar's close. A trader cannot sell at those prices: a long option is sold at the BID,
a stop order fills at whatever the bid is when it triggers (below the stop when the price gaps through it), and a
resting sell limit at T1 is not filled just because one trade printed at T1. Here:

* **Prices.** A 1-minute bar's prices are traded prices, read as the mid. The bid is mid x (1 - h), h = the measured
  half-spread of the contract's class, time of day and premium band (config/friction_table.json through
  ``option_charges.friction_for``: Kite quotes, labelled there). The ask is the alert's own entry when it was priced
  from a quote's ask (live, or the replay's recorded tape).
* **Bar-priced entry** (review C F-2, 17 Nov 2026): a replay alert priced from a 1-minute bar (``bar_close``, read from
  its quote facts by ``bar_close``) has no ask: its entry is bar close x (1 + h) in EVERY model (h the model's own
  half-spread), never the traded price, so "net base" pays the half-spread on entry and on exit.
* **Entry** = the alert's ask (or the bar-priced entry) + the model's slippage ticks. The stress model also pays a late fill: the worse of that
  and the next minute's open x (1 + h).
* **Stop** (a stop-market sell): triggers when a bar trades at or below the stop; fills at min(stop, that bar's open)
  x (1 - h) minus the slippage ticks. A bar that OPENS below the stop is a gap (``gap``), and its cost beyond the planned
  stop fill is ``gap_cost``.
* **Target** (a resting sell limit at T1): fills at T1 only when the bid traded THROUGH it: bar high x (1 - h) at or
  above T1 + ``through_ticks`` ticks. A touch is not a fill.
* **Both in one bar:** the one resolver (backtest.outcomes.first_in_bar): the recorded trades inside the bar when
  ``ticks_of`` gives them, else config/ideas.yaml ambiguous_bar_rule (stop_first), flagged ``ambiguous``.
* **Time exit** (a market sell): the last held bar's close x (1 - h) minus the slippage ticks. Variants: the plan exit
  (the live flat time), 15 / 30 / 45 / 60 minutes after entry (never past the plan exit) and the session close.
* **Charges**: ``option_charges.round_trip`` (the one formula: brokerage, STT, exchange, SEBI, stamp duty, GST) on the
  date's fee schedule (research.costs.dated), once per round trip. Slippage and the half-spread are in the fills, so
  they are never charged twice. "Net" = exit fill - entry fill - charges: after the spread, slippage and every charge.
* **Missing data** is an outcome of its own, never a guess: no lot size (contract missing), no measured spread for the
  class, no bar after the alert, or charges UNAVAILABLE give ``DATA_UNAVAILABLE`` with the reason. Minutes missing
  inside the hold are counted (``missing_minutes``); a time exit whose last bar is more than ``STALE_MINUTES`` before
  the exit time is flagged ``stale_exit``.

* **Recorded quotes** (optional, ``quotes``): the contract's stored bid / ask / depth (the raw capture day, read with
  backtest.tools.raw_ticks and turned into ``Quote`` snapshots by ``quotes_from_packets``). The entry is a buy limit
  at the alert's ask + the model's slippage ticks, sent at the first recorded quote of the entry minute: it fills only
  against the offers priced at or below that limit, level by level, in whole lots (the fill price is the average of
  the levels taken: the depth walk is the slippage, so no ticks are added and the stress late entry does not apply).
  Offers short of the wanted lots give a ``PARTIAL`` fill (``filled_lots`` < ``wanted_lots``; the figures stay per
  lot); no whole lot at or below the limit gives the outcome ``NO_FILL``. A trade without a recorded quote in its
  entry minute falls back to the friction model and says so (``quote_missing``). Every trade names its entry source
  (``quote_source``); without a recorded quote the fill is ``ASSUMED``, never measured.

Outcome classes, reported apart: TARGET, STOP, TIME_POSITIVE, TIME_NEGATIVE, TIME_FLAT (|net R| below
``NEAR_FLAT_R``) and DATA_UNAVAILABLE. R is the net result over the planned loss of 1 lot at the stop including costs.

Model values (``MODELS``): the half-spread statistic is measured (friction table: median, mean, p90 of the cell); the
slippage ticks and the through-ticks are UNCALIBRATED conventions (no fill records of
these alerts exist to measure them), said on every report.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

TARGET, STOP, TIME_POS, TIME_NEG, TIME_FLAT, UNAVAILABLE, NO_FILL = (
    "TARGET", "STOP", "TIME_POSITIVE", "TIME_NEGATIVE", "TIME_FLAT", "DATA_UNAVAILABLE", "NO_FILL")
CLASSES = (TARGET, STOP, TIME_POS, TIME_NEG, TIME_FLAT, UNAVAILABLE, NO_FILL)
FULL, PARTIAL, ASSUMED = "FULL", "PARTIAL", "ASSUMED"     # the entry fill: recorded full / recorded partial / modelled
SOURCE_RECORDED = "recorded quote (raw capture bid/ask/depth)"
SOURCE_FRICTION = "friction table (measured half-spread; fill assumed)"
QUOTE_WINDOW = timedelta(minutes=1)   # the entry reads a recorded quote of the entry minute only (convention)
NEAR_FLAT_R = 0.1        # convention: a time exit within 0.1 R of zero after costs is near-flat (UNCALIBRATED)
STALE_MINUTES = 5        # a time exit read from a bar more than 5 minutes old is flagged (UNCALIBRATED)
EXIT_VARIANTS = ("plan", "15m", "30m", "45m", "60m", "close")
LABEL = ("SIMULATED: execution-aware replay outcome; bars are traded prices read as the mid; bid/ask from the measured "
         "friction table; slippage ticks UNCALIBRATED")


@dataclass(frozen=True)
class Model:
    name: str
    spread_stat: str          # the friction cell's statistic: "median", "pct" (the mean) or "p90"
    spread_mult: float        # x the measured half-spread (stress: wider than measured)
    slip_ticks: int           # extra slippage per marketable side, in ticks of the contract
    late_entry: bool          # the entry is the worse of the alert's ask and the next minute's open x (1 + h)
    through_ticks: int        # the bid must trade this many ticks through T1 for the limit to fill
    words: str


MODELS = {
    "optimistic": Model("optimistic", "median", 1.0, 0, False, 1,
                        "median measured half-spread, no slippage beyond it, entry at the alert's ask, T1 fills on a "
                        "1-tick trade-through"),
    "base": Model("base", "pct", 1.0, 1, False, 1,
                  "mean measured half-spread, 1 tick slippage per marketable side, T1 fills on a 1-tick trade-through"),
    "stress": Model("stress", "p90", 1.0, 2, True, 2,
                    "p90 measured half-spread, 2 ticks slippage per marketable side, late entry (worse of the ask and "
                    "the next minute's open at the ask), T1 fills on a 2-tick trade-through"),
}


@dataclass(frozen=True)
class Quote:
    """One recorded order-book snapshot: ``bids`` / ``asks`` as ((price, quantity), ...), best first."""
    at: datetime
    bids: tuple
    asks: tuple


def _when(v) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo is not None else None
    if isinstance(v, int) and not isinstance(v, bool):
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=v)
    return None


def _levels(levels, reverse: bool) -> tuple:
    out = []
    for lv in levels if isinstance(levels, list) else []:
        px, qty = (lv or {}).get("price"), (lv or {}).get("quantity")
        if isinstance(px, (int, float)) and isinstance(qty, (int, float)) and px > 0 and qty > 0:
            out.append((float(px), int(qty)))
    return tuple(sorted(out, reverse=reverse))


def quotes_from_packets(packets) -> list[Quote]:
    """Order-book snapshots from stored Kite packets (backtest.tools.raw_ticks.read): every packet with depth and an
    exchange time, in time order. A packet without depth (ltp / quote mode) is not a quote."""
    out = []
    for p in packets:
        if not isinstance(p, dict):
            continue
        depth, at = p.get("depth"), _when(p.get("exchange_timestamp"))
        if isinstance(depth, dict) and at is not None:
            out.append(Quote(at, _levels(depth.get("buy"), True), _levels(depth.get("sell"), False)))
    return sorted(out, key=lambda q: q.at)


def entry_quote(quotes: list, start: datetime) -> Quote | None:
    """The first recorded quote of the entry minute ``[start, start + QUOTE_WINDOW)``."""
    return min((q for q in quotes if start <= q.at < start + QUOTE_WINDOW), key=lambda q: q.at, default=None)


def fill_from_book(levels: tuple, limit: float, lot: float, lots: int, side: str = "BUY") -> tuple[int, float | None, tuple]:
    """(whole lots filled, their average price, the levels left) of a limit order for ``lots`` lots walking one side of
    a recorded book: a BUY takes the offers priced at or below ``limit`` (cheapest first), a SELL the bids at or above it
    (highest first). The one depth walk (single-leg entries here, multi-leg packages in backtest.research.package_fill):
    the levels left are what a later leg on the same contract could still take."""
    buy = side == "BUY"
    book = sorted(levels, reverse=not buy)
    usable = [(px, qty) for px, qty in book if (px <= limit + 1e-9 if buy else px >= limit - 1e-9)]
    filled = min(int(sum(qty for _px, qty in usable) // float(lot)), lots)
    if filled < 1:
        return 0, None, tuple(book)
    left = want = filled * float(lot)
    cost = 0.0
    rest = []
    for px, qty in book:
        take = min(float(qty), left) if (px, qty) in usable and left > 0 else 0.0
        cost, left = cost + take * px, left - take
        if qty - take > 0:
            rest.append((px, int(qty - take)))
    return filled, cost / want, tuple(rest)


def exit_time(variant: str, start: datetime, plan_exit: datetime | None, close: datetime) -> datetime:
    """The exclusive end of the hold (bars opening before it are held). ``start`` = the first minute after the alert."""
    last = plan_exit or close
    if variant == "plan":
        return last
    if variant == "close":
        return close
    minutes = int(variant.rstrip("m"))
    return min(start + timedelta(minutes=minutes), last)


def half_spread(cell: dict | None, model: Model) -> float | None:
    """The model's half-spread as a fraction of the mid, from a friction cell (option_charges.friction_for)."""
    if not cell or cell.get(model.spread_stat) is None:
        return None
    return float(cell[model.spread_stat]) / 100.0 * model.spread_mult


def bar_close(quote_facts: dict | None) -> float | None:
    """The 1-minute bar close a replay alert was priced from, from its quote facts (check.judge facts); None for an
    alert priced from a quote's ask. Before review C F-1 a bar-priced quote's ask WAS the bar close (``judged_on`` "bars");
    after it, the close is kept in its ``estimated`` sources (``judged_on`` check.BARS_ESTIMATED; read by shape here so
    this module stays outside the lane's import closure)."""
    q = quote_facts or {}
    if q.get("judged_on") == "bars":
        value = q.get("ask")
    elif isinstance(q.get("estimated"), dict):
        value = q["estimated"].get("bar_close")
    else:
        value = None
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def row_bar_close(row: dict) -> float | None:
    """A lane-matrix row's bar close (its ``bar_close`` column; a row written before the column with ``judged_on``
    "bars" falls back to its entry, the bar close plus the lane's slippage). None: a quote-priced row."""
    value = row.get("bar_close")
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return float(row["entry"]) if row.get("judged_on") == "bars" and row.get("entry") is not None else None


def _down(price: float, h: float, ticks: float) -> float:
    return max(price * (1.0 - h) - ticks, 0.0)


def simulate(*, ask: float, stop: float, target: float | None, bars: list, start: datetime, exit_at: datetime,
             lot: float | None, model: Model, cell: dict | None, tick: float, costs: dict | None,
             symbol: str | None = None, quotes: list | None = None, lots: int = 1,
             bar_close: float | None = None, ticks_of=None) -> dict:
    """The execution-aware outcome of one alert (module docstring). ``bars``: the contract's 1-minute candles
    (open_time aware, open/high/low/close), any order. ``quotes``: the contract's recorded ``Quote`` snapshots, or
    None (no recorded source: the friction model). ``lots``: the lots wanted (the figures stay per lot). ``bar_close``:
    the 1-minute bar close a replay alert was priced from (None: priced from an ask); its entry pays the half-spread.
    ``ticks_of(bar)``: the recorded trades inside a bar as (time, price) pairs, or None (resolves a bar touching both)."""
    from backtest.outcomes import first_in_bar
    from option_charges import round_trip
    base = {"model": model.name, "result": UNAVAILABLE, "reason": None, "entry_fill": None, "exit_fill": None,
            "exit_at": None, "net": None, "r": None, "loss_per_lot": None, "reward_r": None, "charges": None,
            "gap": False, "gap_cost": None, "ambiguous": False, "missing_minutes": None, "stale_exit": False,
            "half_spread": None, "lot": lot, "stop_fill_plan": None, "quote_source": SOURCE_FRICTION,
            "quote_missing": quotes is not None, "fill": ASSUMED, "wanted_lots": lots, "filled_lots": None,
            "entry_basis": "bar close + half-spread" if bar_close is not None else "ask"}
    if not lot:
        return {**base, "reason": "contract missing: no lot size"}
    h = half_spread(cell, model)
    if h is None:
        return {**base, "reason": "no measured spread for this contract's class"}
    held = sorted((b for b in bars if start <= b.open_time < exit_at), key=lambda b: b.open_time)
    if not held:
        return {**base, "reason": "no bar of the contract after the alert", "half_spread": h}
    slip = model.slip_ticks * tick
    ask = float(bar_close) * (1.0 + h) if bar_close is not None else ask   # F-2: a bar close is a traded price, not an ask
    entry = ask + slip
    q = entry_quote(quotes, start) if quotes is not None else None
    if q is not None:
        filled, avg, _rest = fill_from_book(q.asks, ask + slip, lot, lots)
        base = {**base, "quote_source": SOURCE_RECORDED, "quote_missing": False, "filled_lots": filled,
                "fill": NO_FILL if filled == 0 else PARTIAL if filled < lots else FULL}
        if filled == 0:
            best = f"{q.asks[0][1]} at {q.asks[0][0]:g}" if q.asks else "no offer"
            return {**base, "result": NO_FILL, "half_spread": round(h, 6),
                    "reason": f"recorded offers (best {best}) could not fill one lot of {lot:g} at the limit "
                              f"{ask + slip:g}"}
        entry = avg
    elif model.late_entry:
        entry = max(entry, held[0].open * (1.0 + h) + slip)
    stop_plan = _down(stop, h, slip)
    plan_charges = round_trip(entry, stop_plan, lot, costs, None, symbol)
    if plan_charges is None:
        return {**base, "reason": "charges UNAVAILABLE for this date or contract", "half_spread": h}
    loss = (entry - stop_plan) * lot + plan_charges
    out = {**base, "entry_fill": round(entry, 4), "half_spread": round(h, 6), "loss_per_lot": round(loss, 2),
           "stop_fill_plan": round(stop_plan, 4)}
    if target is not None:
        t_charges = round_trip(entry, float(target), lot, costs, None, symbol)
        if t_charges is not None and loss > 0:
            out["reward_r"] = round(((float(target) - entry) * lot - t_charges) / loss, 4)
    result, fill, at, seen = None, None, None, 0
    through = None if target is None else float(target) + model.through_ticks * tick   # the bid must trade through
    for b in held:
        seen += 1
        hit_stop, hit_t1 = b.low <= stop, through is not None and b.high * (1.0 - h) >= through
        if hit_stop and hit_t1:   # the one rule (outcomes.first_in_bar): the trades inside the bar, else the config
            first, out["ambiguous"] = first_in_bar(b, stop, through / (1.0 - h), ticks_of(b) if ticks_of else None)
            hit_t1 = first == "t1"
        if hit_stop and not hit_t1:
            gap = b.open < stop
            fill, result, at = _down(min(stop, b.open), h, slip), STOP, b.open_time
            out["gap"] = gap
            break
        if hit_t1:
            fill, result, at = float(target), TARGET, b.open_time
            break
    if result is None:
        last = held[-1]
        fill, at = _down(last.close, h, slip), last.open_time
        out["stale_exit"] = (exit_at - timedelta(minutes=1) - last.open_time) > timedelta(minutes=STALE_MINUTES)
    expected = int((at - start).total_seconds() // 60) + 1
    out["missing_minutes"] = max(expected - seen, 0)
    charges = round_trip(entry, fill, lot, costs, None, symbol)
    if charges is None:
        return {**out, "reason": "charges UNAVAILABLE for this date or contract"}
    net = (fill - entry) * lot - charges
    r = net / loss if loss > 0 else None
    if result is None:
        result = TIME_FLAT if r is not None and abs(r) < NEAR_FLAT_R else TIME_POS if net > 0 else TIME_NEG
    if result == STOP and out["gap"]:
        out["gap_cost"] = round((stop_plan - fill) * lot, 2)
    return {**out, "result": result, "exit_fill": round(fill, 4), "exit_at": at.isoformat(), "net": round(net, 2),
            "r": None if r is None else round(r, 4), "charges": charges}


def net_for(trade: dict, lots: int, costs: dict | None, symbol: str | None = None) -> float | None:
    """The net of ``lots`` lots of one simulated trade (charges recomputed on the larger quantity: brokerage is per
    order, so it does not scale with lots)."""
    from option_charges import round_trip
    if trade.get("exit_fill") is None or not trade.get("lot") or lots <= 0:
        return None
    qty = float(trade["lot"]) * lots
    charges = round_trip(trade["entry_fill"], trade["exit_fill"], qty, costs, None, symbol)
    return None if charges is None else round((trade["exit_fill"] - trade["entry_fill"]) * qty - charges, 2)


def loss_for(trade: dict, lots: int, costs: dict | None, symbol: str | None = None) -> float | None:
    """The planned loss of ``lots`` lots at the stop, costs and the model's stop slippage included."""
    from option_charges import round_trip
    if trade.get("entry_fill") is None or trade.get("loss_per_lot") is None or lots <= 0:
        return None
    qty = float(trade["lot"]) * lots
    charges = round_trip(trade["entry_fill"], trade["stop_fill_plan"], qty, costs, None, symbol)
    return None if charges is None else round((trade["entry_fill"] - trade["stop_fill_plan"]) * qty + charges, 2)


def classify_counts(trades: list[dict]) -> dict:
    """Outcome classes counted apart, plus the data problems behind the unavailable ones."""
    out = {c: sum(1 for t in trades if t["result"] == c) for c in CLASSES}
    out["alerts"] = len(trades)
    out["judged"] = len(trades) - out[UNAVAILABLE]
    reasons: dict[str, int] = {}
    for t in trades:
        if t["result"] == UNAVAILABLE:
            reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
    out["unavailable_reasons"] = reasons
    out["partial_fills"] = sum(1 for t in trades if t.get("fill") == PARTIAL)
    out["recorded_entries"] = sum(1 for t in trades if t.get("quote_source") == SOURCE_RECORDED)
    out["quote_missing"] = sum(1 for t in trades if t.get("quote_missing"))
    out["missing_minutes"] = sum(t.get("missing_minutes") or 0 for t in trades)
    out["stale_exits"] = sum(1 for t in trades if t.get("stale_exit"))
    out["gaps"] = sum(1 for t in trades if t.get("gap"))
    out["ambiguous"] = sum(1 for t in trades if t.get("ambiguous"))
    return out
