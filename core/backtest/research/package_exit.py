"""T-3553 slice 2: the EXIT of a filled multi-leg package over recorded order books. SIMULATED, paper, decision support
only: MarketMind never places, modifies or cancels an order, and nothing here builds one.

The exit rule is the package's own (``exits``: the research template's, config/multileg_research.yaml, checked at each
session close: ``target_pct`` of ``target_of`` MAX_PROFIT or DEBIT, ``stop_pct`` of the max loss, ``time_stop_sessions``;
all None = held to expiry), as backtest.core.multileg checks a research unit; owner 16 Nov 2026: with
``stop_credit_multiple`` N a credit structure stops when buying it back costs N x the credit received, capped by its max
loss (shared.contracts.multileg_exits.stop_loss, the one formula the Strategy idea card also states):

* at each session close from the entry day (the contract's own close, shared.session ``contract_close_time``), the
  package is LIQUIDATED on that close's recorded books with the entry's rules: the first synchronised snapshot of every
  leg within ``sync.max_skew_ms`` in the ``sync.window_seconds`` before the close (package_fill.synchronise), each leg
  flipped (a bought leg sold into the bids, a sold leg bought from the offers) walking the depth left
  (package_fill.fill_package). A close whose books do not synchronise is INCOMPLETE_LEG_DATA (never interpolated); a
  close the liquidation cannot fill in full is held to the next close (said in ``notes``); the record ending first
  leaves the package OPEN;
* on the expiry day the package settles at its payoff (strategy_math.value_at_expiry) at the settlement value of the
  dated rule in force (shared.contracts.fo_settlement.index_final_settlement: INDEX_CLOSE for an index option; a stock
  option settles by delivery, valued here at intrinsic), from ``settle`` (``settlement_value``: the index's official
  closing value from its stored day candle, else the last recorded value labelled STAND_IN); a value the record cannot
  give is INCOMPLETE_LEG_DATA;
* a liquidation that would lose more than the payoff's max loss is held to expiry instead (``held_past_bound``);
* net = gross - charges (option_charges.round_trip per leg on the dated schedule, the STT at the sale's date; the
  settlement is charged as a sale at intrinsic, the research's UNVALIDATED exercise approximation).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable

from backtest.research import package_fill as pf
from shared.contracts import fo_settlement
from shared.contracts.kite_names import INDEX_EXCHANGE, index_spot_name, option_is_index

TARGET, STOP, TIME, EXPIRY, OPEN = "TARGET", "STOP", "TIME", "EXPIRY", "OPEN"
FLIP = {"BUY": "SELL", "SELL": "BUY"}
SETTLE_NOTE = ("the settlement is charged as a sale at intrinsic value (UNVALIDATED approximation of exercise charges, "
               "as the multi-leg research)")


def settlement_of(underlying: str, day: date, exchange: str) -> dict:
    """What an option on ``underlying`` expiring ``day`` settles at: {index, rule (the dated rule in force, an index's
    fo_settlement.index_final_settlement; a stock option settles by delivery), spot (the underlying's recorded
    instrument id, "NSE:NIFTY 50")}."""
    index = bool(option_is_index(underlying))
    rule = fo_settlement.index_final_settlement(day, exchange) if index else "DELIVERY (valued at intrinsic)"
    venue = INDEX_EXCHANGE.get(str(underlying).upper(), "NSE") if index else "NSE"
    return {"index": index, "rule": rule, "spot": f"{venue}:{index_spot_name(underlying) if index else underlying}"}


def settlement_value(how: dict, day_close: float | None, stand_in: tuple[float, str] | None) -> tuple[float, str] | None:
    """(value, basis words) an expiring option of ``how`` (``settlement_of``) settles at: the index's official closing
    value of the expiry session (``day_close``, its stored day candle) where the dated rule in force is INDEX_CLOSE;
    else ``stand_in`` ((value, what it is)), labelled STAND_IN with the reason (the backtest.core.multileg words). None
    when neither is recorded (the exit is then INCOMPLETE_LEG_DATA)."""
    from backtest.core.multileg import CLOSE, STAND_IN_WHY
    rule = how["rule"]
    if how["index"] and rule == fo_settlement.INDEX_CLOSE and day_close is not None:
        return float(day_close), (f"{CLOSE}: the {how['spot']} closing value of the expiry session (stored day candle), "
                                  "the final settlement price (settings registry rules.fo_index_final_settlement)")
    if stand_in is None:
        return None
    if not how["index"]:
        why = "a stock option settles by delivery, valued at intrinsic on the underlying's recorded value"
    else:
        why = STAND_IN_WHY["UNKNOWN" if rule == fo_settlement.UNKNOWN else
                           "NO_DAY_CLOSE" if rule == fo_settlement.INDEX_CLOSE else "OTHER_BASIS"]
    return float(stand_in[0]), f"STAND_IN: {stand_in[1]}, not the official closing value ({why}; dated rule {rule})"


def _sm_legs(rows: list[dict], legs: list[pf.PackageLeg], info: dict, units: int):
    from shared.contracts import strategy_math as sm
    out = []
    for leg, row in zip(legs, rows):
        meta = info[leg.key]
        out.append(sm.Leg(meta["type"], leg.side, float(row["avg_price"]), int(leg.lot_size), float(leg.ratio * units),
                          float(meta["strike"]), date.fromisoformat(meta["expiry"])))
    return out


def _charges(legs, entry_rows, exit_prices, entry_day: date, exit_day: date, costs, info: dict, keys) -> float | None:
    from option_charges import round_trip, schedule_for_trade
    total = 0.0
    for leg, row, x, key in zip(legs, entry_rows, exit_prices, keys):
        buy, sell = (row["avg_price"], x) if leg.side == "BUY" else (x, row["avg_price"])
        sched, _ = schedule_for_trade(costs, entry_day, exit_day if leg.side == "BUY" else entry_day)
        part = round_trip(buy, sell, leg.quantity, sched, key.split(":", 1)[0], info[key].get("underlying"))
        if part is None:
            return None
        total += part
    return round(total, 2)


def exit_package(entry: dict, legs: list[pf.PackageLeg], leg_info: list[dict], exits: dict | None, *, entry_day: date,
                 entry_at: datetime, closes: list[tuple[date, datetime]], books_at: Callable, settle: Callable,
                 costs: dict | None, cfg: dict, skip_unsynced: bool = False) -> dict:
    """The exit of one entered package (module docstring). ``entry``: package_fill.fill_package's answer (FILLED or
    PARTIALLY_FILLED with ``units_filled`` >= 1); ``closes``: (session, close instant) from the entry day on, the expiry
    day last at most; ``books_at(session, start, end)`` -> {key: [Quote]} or None when the record holds no capture that
    day; ``settle(session)`` -> (value, basis words) or None. ``skip_unsynced`` (the quote-tape record,
    backtest.multileg_quotes: the tape holds what the app read, not every packet): a close whose books do not synchronise
    is noted and skipped (no exit there) instead of ending the package INCOMPLETE_LEG_DATA; never interpolated."""
    from shared.contracts import strategy_math as sm
    units = int(entry["units_filled"])
    info = {i["key"]: i for i in leg_info}
    order = pf.ordered(legs, cfg)
    rows = entry["legs"]                      # fill order, one row per leg of ``order``
    sm_legs = _sm_legs(rows, order, info, units)
    pay = sm.payoff(sm_legs)
    max_profit, max_loss = pay.get("max_profit"), pay.get("max_loss")
    exits = exits or {}
    debit = max(float(pay.get("net_premium") or 0.0), 0.0)
    base_of = max_profit if exits.get("target_of") == "MAX_PROFIT" else debit
    target = (float(exits["target_pct"]) / 100 * base_of
              if exits.get("target_pct") is not None and isinstance(base_of, (int, float)) and base_of > 0 else None)
    # owner 16 Nov 2026: a credit structure with ``stop_credit_multiple`` stops when closing costs that many times the
    # credit (capped by the max loss); else ``stop_pct`` of the max loss (shared.contracts.multileg_exits, the one formula)
    from shared.contracts.multileg_exits import stop_loss
    stop = stop_loss(exits, pay.get("net_premium"), max_loss)
    time_stop = exits.get("time_stop_sessions")
    expiry = min(date.fromisoformat(info[leg.key]["expiry"]) for leg in order)
    head = {"rule": "HOLD_TO_EXPIRY" if target is None and stop is None and time_stop is None else "TEMPLATE_EXITS",
            "units": units, "max_profit": max_profit if isinstance(max_profit, str) else round(max_profit, 2),
            "max_loss": max_loss if isinstance(max_loss, str) else round(max_loss, 2), "expiry": expiry.isoformat()}
    window = timedelta(seconds=float(cfg["sync"]["window_seconds"]))
    skew = timedelta(milliseconds=float(cfg["sync"]["max_skew_ms"]))
    flipped = [pf.PackageLeg(leg.key, FLIP[leg.side], leg.ratio, leg.lot_size, leg.tick) for leg in order]
    notes, held_past_bound = [], 0
    for i, (day, close) in enumerate(closes):
        if day == expiry:
            got = settle(day)
            if got is None:
                return {**head, "outcome": pf.INCOMPLETE, "reason": f"no settlement value recorded for {day}"}
            spot, basis = got
            gross = sm.value_at_expiry(sm_legs, float(spot))
            prices = [max(float(spot) - float(info[leg.key]["strike"]), 0.0) if info[leg.key]["type"] == "CE"
                      else max(float(info[leg.key]["strike"]) - float(spot), 0.0) for leg in order]
            return _closed(head, EXPIRY, day, close, i, gross, sm_legs, rows, prices, entry_day, costs, info, order,
                           notes, held_past_bound, settlement={"value": round(float(spot), 2), "basis": basis,
                                                                "note": SETTLE_NOTE})
        start = max(close - window, entry_at)
        if start >= close:
            continue
        books = books_at(day, start - skew, close)
        if books is None:
            return {**head, "outcome": OPEN, "reason": f"the record holds no order books after {closes[i - 1][0] if i else entry_day}",
                    "notes": notes, "held_past_bound": held_past_bound}
        snap = pf.synchronise(flipped, books, start, {**cfg, "sync": {**cfg["sync"],
                                                                      "window_seconds": (close - start).total_seconds()}})
        if snap.get("state") == pf.INCOMPLETE:
            if skip_unsynced:
                notes.append(f"{day} close: not checked, {snap['reason']}")
                continue
            return {**head, "outcome": pf.INCOMPLETE, "reason": f"{day} close: {snap['reason']}", "notes": notes}
        out = pf.fill_package(flipped, snap, units, cfg)
        if out["state"] != pf.FILLED:
            notes.append(f"{day} close: the liquidation was {out['state'].replace('_', ' ').lower()}; held")
            continue
        gross = -(float(entry["net_per_unit"]) + float(out["net_per_unit"])) * units
        reason = (TARGET if target is not None and gross >= target else STOP if stop is not None and gross <= -stop
                  else TIME if time_stop is not None and i + 1 >= int(time_stop) else None)
        if reason is None:
            continue
        if isinstance(max_loss, (int, float)) and gross < -max_loss:
            held_past_bound += 1   # liquidating would lose more than the payoff can: held to expiry (cash settled)
            continue
        by_key = {(r["key"], r["side"]): r["avg_price"] for r in out["legs"]}
        prices = [by_key[(leg.key, FLIP[leg.side])] for leg in order]
        return _closed(head, reason, day, snap["at"], i, gross, sm_legs, rows, prices, entry_day, costs, info, order,
                       notes, held_past_bound, skew_ms=snap["skew_ms"])
    return {**head, "outcome": OPEN, "reason": "no exit rule met by the last recorded close", "notes": notes,
            "held_past_bound": held_past_bound}


def _closed(head, outcome, day, at, i, gross, sm_legs, rows, prices, entry_day, costs, info, order, notes,
            held_past_bound, **extra) -> dict:
    charges = _charges(sm_legs, rows, prices, entry_day, day, costs, info, [leg.key for leg in order])
    out = {**head, "outcome": outcome, "exit_day": day.isoformat(), "exit_at": at.isoformat(), "sessions_held": i + 1,
           "gross": round(gross, 2), "charges": charges, "net": None if charges is None else round(gross - charges, 2),
           "exit_prices": {leg.key: round(p, 4) for leg, p in zip(order, prices)}, "notes": notes,
           "held_past_bound": held_past_bound, **extra}
    if charges is None:
        out["net_reason"] = "CHARGES_UNAVAILABLE: the dated fee schedule could not price a leg"
    return out
