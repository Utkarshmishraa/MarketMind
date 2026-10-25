"""Ordering and the top-ideas view of the live passes: prior-day level distance, equity trigger shortfall,
segments and top_view (T-1499: moved from ideas/service.py unchanged)."""
from __future__ import annotations

from datetime import date

from orchestrator import clock as clk
from orchestrator.ideas import cash_short
from orchestrator.ideas.series import IST


def bias_level_distance(side: str | None, prev, price: float | None) -> float | None:
    """T-1312: ATR between ``price`` and the prior-day level an intraday option signal of ``side`` must close beyond
    (CE: above the prior-day high, PE: below the prior-day low; options.find_intraday_signal), 0 = at / beyond it.
    None when unknown (no side, price or ATR). An ordering aid only: the signal itself is decided on closed bars."""
    if side not in ("CE", "PE") or price is None or prev is None or not prev.atr or prev.atr <= 0:
        return None
    gap = (prev.high - price) if side == "CE" else (price - prev.low)
    return max(0.0, gap / prev.atr)


def equity_shortfall(levels: dict[str, list[tuple]], prices: dict[str, float],
                     opened: dict[str, set[tuple[str, str]]] | None = None) -> dict[str, float]:
    """T-568: {symbol: how far (in ATR) the price is short of its nearest open setup trigger (BUY: below it, SELL:
    above it)}; <= 0 = at / beyond it. Rows are (side, trigger, ATR[, family]); a row whose (side, family) is in
    ``opened`` (already opened today) can make no new entry and is ignored. Symbols without a price or without an open
    row (ATR > 0) are left out. Pure; the slow pass marks a symbol triggered at <= tuning.hot_atr."""
    out: dict[str, float] = {}
    for symbol, rows in levels.items():
        price = prices.get(symbol)
        if price is None:
            continue
        done = (opened or {}).get(symbol, ())
        for side, trigger, atr, *family in rows or ():
            if (family and (side, family[0]) in done) or not atr or atr <= 0:
                continue
            short = ((trigger - price) if side == "BUY" else (price - trigger)) / atr
            out[symbol] = min(out.get(symbol, short), short)
    return out


def idea_segment(idea: dict) -> str:
    """Cash-equity ideas are STOCK; every option idea (stock or index option) is F&O."""
    return "FNO" if idea.get("kind") == "OPTION" else "STOCK"


def top_view(scan: dict | None, live_ideas: list[dict], top_n: int, today: date | None = None,
             allow_sell: bool | None = None) -> dict:
    """Today's triggered live ideas plus approaching setups; triggered first, then by score.

    `stocks` (Buy / Sell) holds cash-equity ideas and approaching scan setups; `fno` (Calls / Puts) holds
    triggered option ideas. `buy` / `sell` keep the older merged lists for existing consumers.
    T-514: a stock SELL row is an intraday cash short: it carries `intraday_only`, its `square_off_at`, and
    `carried_cash_short` / `flag` CARRIED_CASH_SHORT when it is still ACTIVE on a later session than it opened
    (``today``, IST; default the wall clock).
    """
    today = today or clk.now(IST).date()
    if not scan:
        return {"buy": [], "sell": [], "stocks": {"buy": [], "sell": []}, "fno": {"calls": [], "puts": []},
                "as_of": None}
    # T-049: F&O ideas are always long positions (buy CE or buy PE).
    # CE = bullish direction (shown as BUY); PE = bearish direction (shown as SELL).
    # Neither is an option-selling trade. The labels BUY/SELL describe market direction, not position type.
    _LIVE_OR_EXIT = {"ACTIVE", "TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "STOP_HIT", "TIME_EXIT", "CLOSED"}
    triggered: dict[str, list[dict]] = {"BUY": [], "SELL": []}
    for idea in live_ideas:
        # T-031: include ideas from a prior session that have a lifecycle event today
        if idea["opened_session"] != scan["as_of"] and idea["status"] not in _LIVE_OR_EXIT:
            continue
        # T-049: F&O enforcement — only long CE (bullish) or long PE (bearish) ever enter this list
        if idea["kind"] == "OPTION":
            option_type = (idea.get("contract") or {}).get("option_type", "")
            if option_type not in {"CE", "PE"}:
                continue  # not a recognised long option type; skip
        last = idea["events"][-1] if idea.get("events") else None
        side = "BUY" if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "CE" else idea["side"]
        if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "PE":
            side = "SELL"
        status_label = "TRIGGERED" if idea["status"] == "ACTIVE" else (last or {}).get("type")
        triggered[side].append({"symbol": idea["symbol"], "side": side, "family": idea["family"],
                                "status": status_label,
                                "score": idea.get("score"), "entry": idea["entry"], "stop": idea["stop"],
                                "targets": idea["targets"], "contract_to_watch": idea.get("contract"),
                                "horizon": idea["horizon"], "idea_id": idea["idea_id"], "reasons": idea["reasons"],
                                "entry_at": idea["entry_at"], "segment": idea_segment(idea),
                                "long_option": idea["kind"] == "OPTION"})
        if cash_short.is_cash_short(idea["kind"], idea["side"]):   # T-514
            row = triggered[side][-1]
            first = (idea.get("events") or [{}])[0]
            row.update(intraday_only=True, square_off_at=(first.get("detail") or {}).get("square_off_at"))
            if cash_short.carried(idea, today):
                row.update(carried_cash_short=True, flag=cash_short.CARRIED_FLAG,
                           warning="Cash short still open after its session: a cash short is not carried overnight "
                                   "(delivery is due at settlement). Square off; a bearish carry needs another route.")
    out: dict = {"as_of": scan["as_of"], "stocks": {}, "fno": {}}
    for side in ("BUY", "SELL"):
        scanned = [dict(row, segment="STOCK") for row in scan[side.lower()]]
        symbols = {t["symbol"] for t in triggered[side]}
        out[side.lower()] = (triggered[side] + [r for r in scanned if r["symbol"] not in symbols])[:top_n]
        stocks = [t for t in triggered[side] if t["segment"] == "STOCK"]
        held = {t["symbol"] for t in stocks}
        out["stocks"][side.lower()] = (stocks + [r for r in scanned if r["symbol"] not in held])[:top_n]
        out["fno"]["calls" if side == "BUY" else "puts"] = [t for t in triggered[side] if t["segment"] == "FNO"][:top_n]
    if not (cash_short.sell_offered() if allow_sell is None else allow_sell):
        # T-871: the Equity section is BUY only: no cash-stock SELL row (scan or triggered); bought PE rows stay
        out["stocks"]["sell"] = []
        out["sell"] = [t for t in out["sell"] if t.get("segment") == "FNO"]
    return out
