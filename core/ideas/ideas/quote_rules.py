"""The liquidity verdict rules of an option quote (split from ideas.ideas.liquidity, T-4133): OK / THIN / NO_QUOTE from
one chain row against the option_quality limits (live source, age, spread, volume and open interest in lots), the
facts a card shows, and the block, hard-to-exit and thin-only reads of a judged quote. Logic role: pure functions of
the chain row, the contract and the limits the caller passes; no I/O (the quote fetches stay in liquidity)."""
from __future__ import annotations

from datetime import datetime
from shared.contracts.ideas_params import QuoteAgeNotConfigured, quote_max_age_seconds
from shared.contracts.numeric import finite_number as _num
from ideas import clock as clk


_LIVE = {"KITE_LIVE", "NSE_LIVE", "FYERS_LIVE", "KITE_WS_LIVE"}   # KITE_WS_LIVE: the engine's WebSocket (T-808)
OK, THIN, NO_QUOTE = "OK", "THIN", "NO_QUOTE"
STRIKE_LIQUIDITY_DEFAULTS = {"enabled": True, "max_strikes": 3, "min_oi_lots": 500, "max_spread_pct": 1.5,
                             "min_premium_ticks": 100}


def _row_for(chain: dict, contract: dict) -> dict | None:
    """The CE/PE leg of the chain for this contract: by tradingsymbol, else by strike + option type."""
    symbol = contract.get("tradingsymbol")
    strike, side = _num(contract.get("strike")), str(contract.get("option_type") or "").upper()
    for row in chain.get("strikes") or chain.get("chain") or []:
        if not isinstance(row, dict):
            continue
        for s in ("CE", "PE"):
            leg = row.get(s)
            if isinstance(leg, dict) and symbol and leg.get("tradingsymbol") == symbol:
                return leg
        if strike is not None and side in ("CE", "PE") and _num(row.get("strikePrice")) == strike \
                and isinstance(row.get(side), dict) and row[side].get("tradingsymbol") in (None, symbol):
            return row[side]
    return None


def _stamp(value) -> datetime | None:
    """An exchange stamp with its offset, else None (a naive or unreadable stamp is never guessed into a zone)."""
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except (TypeError, ValueError):
        return None
    return at if at is not None and at.tzinfo is not None else None


# T-976: the exit facts every option card shows, in order (key, label, unit). Values and as-of come from the quote block.
FACTS = (("bid", "Best bid", "rupees"), ("ask", "Best ask", "rupees"), ("spread_pct", "Spread", "percent of premium"),
         ("volume_lots", "Day volume", "lots"), ("oi_lots", "Open interest", "lots"),
         ("minutes_since_last_trade", "Since the last trade", "minutes"))


def quote_facts(out: dict) -> list[dict]:
    """T-976 (pure): each exit fact of a quote block with its value and as-of, or UNAVAILABLE with the reason. A fact the
    verdict could not read (stale, not live, no lot size...) is UNAVAILABLE with that reason, never a stale number."""
    usable = out.get("verdict") in (OK, THIN) or out.get("bid") is not None or out.get("ask") is not None
    why = "; ".join(out.get("reasons") or []) or "no live quote"
    special = {"bid": "no best bid in the live quote", "ask": "no best ask in the live quote",
               "spread_pct": "no two-sided bid/ask in the live quote",
               "volume_lots": "volume missing from the live quote or the lot size is unknown",
               "oi_lots": "open interest missing from the live quote or the lot size is unknown",
               "minutes_since_last_trade": out.get("last_trade_reason") or "the quote carries no last-trade time"}
    facts = []
    for key, _label, _unit in FACTS:
        value = out.get(key)
        # compact (60 cards ride every /monitor poll): label and unit are FACTS' (the desk words its own), a reason only
        # when the fact is UNAVAILABLE
        fact = {"key": key, "value": value, "as_of": out.get("as_of"), "state": "OK" if value is not None else "UNAVAILABLE"}
        if key == "minutes_since_last_trade":
            fact["last_trade_at"] = out.get("last_trade_at")
        if value is None:
            fact["reason"] = special[key] if usable else why
        facts.append(fact)
    return facts


def _judge(chain: dict | None, contract: dict | None, limits: dict, now: datetime | None = None) -> dict:
    contract = contract or {}
    out = {"verdict": NO_QUOTE, "reasons": [], "source": None, "as_of": None, "spread_pct": None, "bid": None,
           "ask": None, "ltp": None, "volume_units": None, "oi_units": None, "volume_lots": None, "oi_lots": None,
           "last_trade_at": None, "minutes_since_last_trade": None, "last_trade_reason": None,
           "lot_size": None, "limits": {"max_spread_pct": _num(limits.get("max_bid_ask_spread_percent")),
                                        "min_volume_lots": _num(limits.get("min_option_volume")),
                                        "min_oi_lots": _num(limits.get("min_option_oi"))}}

    def no(reason: str) -> dict:
        out["reasons"].append(reason)
        return out
    if not contract.get("tradingsymbol"):
        return no("the idea has no contract to quote")
    if not isinstance(chain, dict):
        return no("live option quote unavailable (Insight chain not reachable)")
    out["source"] = chain.get("source")
    if chain.get("source") not in _LIVE:
        return no(f"option chain is not a live feed (source {chain.get('source')})")
    leg = _row_for(chain, contract)
    if leg is None:
        return no("contract not found in the live option chain")
    # T-3490 (review 13 Nov): the age is the contract's OWN quote stamp (its leg's Kite "timestamp", "the exchange
    # timestamp of the quote packet", https://kite.trade/docs/connect/v3/market-quotes/, retrieved 13 Nov 2026), never
    # the chain's, which is the newest of all its legs: a far strike quoted minutes ago inside a fresh chain is stale.
    # A leg with no valid stamp of its own is NO_QUOTE (fails closed).
    now = now or clk.now()
    leg_at = _stamp(leg.get("timestamp"))
    if leg_at is None:
        return no("the contract's own quote has no valid timestamp")
    out["as_of"] = leg_at.isoformat()
    age = (now - leg_at).total_seconds()
    try:
        limit = quote_max_age_seconds()
    except QuoteAgeNotConfigured as exc:   # T-2500: fails closed, never a silent 60 s
        return no(f"live option quote unavailable ({exc})")
    if age > limit:
        return no(f"the contract's own quote is stale ({age:.0f}s old)")
    if age < -5:   # T-3535: the gate's one rule (risk_gate._quote, I-008; option_lane.check): a future stamp is not fresh
        return no(f"the contract's own quote is stamped {-age:.0f}s in the future")
    bid, ask, ltp = _num(leg.get("bidprice")), _num(leg.get("askPrice")), _num(leg.get("lastPrice"))
    units_v, units_oi = _num(leg.get("totalTradedVolume")), _num(leg.get("openInterest"))
    lot = _num(contract.get("lot_size")) or _num(chain.get("lot_size"))
    out.update(bid=bid, ask=ask, ltp=ltp, volume_units=units_v, oi_units=units_oi, lot_size=int(lot) if lot else None)
    traded, quoted = _stamp(leg.get("lastTradeTime")), leg_at
    if traded is not None and quoted is not None:   # T-976: measured at the quote's own time (its as-of)
        out["last_trade_at"] = traded.isoformat()
        out["minutes_since_last_trade"] = round(max(0.0, (quoted - traded).total_seconds()) / 60, 1)
    else:
        out["last_trade_reason"] = (f"the quote (source {chain.get('source')}) carries no last-trade time"
                                    if leg.get("lastTradeTime") in (None, "") else "the last-trade time is not readable")
    if not lot or lot <= 0:
        return no("lot size unknown, so volume and open interest cannot be converted to lots")
    out["volume_lots"] = None if units_v is None else round(units_v / lot, 2)
    out["oi_lots"] = None if units_oi is None else round(units_oi / lot, 2)
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return no("no two-sided bid/ask in the live quote")
    out["spread_pct"] = round((ask - bid) / ((ask + bid) / 2) * 100, 2)
    if units_v is None or units_oi is None:
        return no("volume or open interest missing from the live quote")
    lim, thin = out["limits"], []
    # T375-F5: a missing or unreadable limit (None, NaN, inf, string...) must not silently switch its check off.
    # The quote cannot be judged, so it fails closed (NO_QUOTE), matching the gate's UNAVAILABLE for the same config.
    unreadable = [key for key, name in (("max_bid_ask_spread_percent", "max_spread_pct"),
                                        ("min_option_volume", "min_volume_lots"), ("min_option_oi", "min_oi_lots"))
                  if lim[name] is None]
    if unreadable:
        return no("risk.yaml option_quality limit missing or not a number: " + ", ".join(unreadable))
    if lim["max_spread_pct"] is not None and out["spread_pct"] > lim["max_spread_pct"]:
        thin.append(f"spread {out['spread_pct']:g}% above maximum {lim['max_spread_pct']:g}%")
    if lim["min_volume_lots"] is not None and out["volume_lots"] < lim["min_volume_lots"]:
        thin.append(f"volume {out['volume_lots']:,.0f} lots below minimum {lim['min_volume_lots']:,.0f}")
    if lim["min_oi_lots"] is not None and out["oi_lots"] < lim["min_oi_lots"]:
        thin.append(f"open interest {out['oi_lots']:,.0f} lots below minimum {lim['min_oi_lots']:,.0f}")
    out["verdict"], out["reasons"] = (THIN, thin) if thin else (OK, [])
    return out


def block_reason(quote: dict | None) -> str | None:
    """Why APPROVE is blocked (None when OK). Shown to the user; never silent."""
    if not quote or quote.get("verdict") == OK:
        return None
    return f"Liquidity {quote.get('verdict')}: " + "; ".join(quote.get("reasons") or ["no live quote"])


def hard_to_exit(quote: dict | None) -> dict | None:
    """T-976 warning line, kept by the owner decision of 22 Oct 2026 (docs/DECISIONS.md): an option entry whose live
    quote is THIN by the existing option_quality limits shows a plain 'hard to exit: <reasons>' line. The card stays an
    entry (it alerts and is approvable with a written override reason); this line only says why exits may not fill at
    the last price.
    NO_QUOTE gets no line: it stays never approvable (block_reason). No new number: the limits are risk.yaml
    option_quality (UNVALIDATED, calibration T-496)."""
    if not isinstance(quote, dict) or quote.get("verdict") != THIN:
        return None
    reasons = [r for r in quote.get("reasons") or [] if r]
    return {"code": "LIQUIDITY_THIN", "verdict": THIN, "reasons": reasons, "as_of": quote.get("as_of"),
            "line": "hard to exit: " + ("; ".join(reasons) or "the live quote is thin")}


# T-1334 (owner 22 Oct 13:45: "hard to exit card should now flow into the main alerts"): the gate checks a THIN quote
# fails. A card blocked ONLY by these is an entry alert labelled hard to exit; any other failed check keeps it blocked.
THIN_CHECKS = frozenset({"bid_ask_spread", "option_volume", "option_oi"})


def thin_only(item: dict | None) -> bool:
    """T-1334: True only when an entry card's sole problem is thin liquidity: its live quote is THIN, the risk gate
    BLOCKs on nothing but the spread / volume / OI checks (no other FAIL, no UNAVAILABLE check, no hard failure), no
    blocked_by code, and the Desk's one take-or-watch rule (desk_action.verdict, T-2138: never the retired approval
    OVERRIDE state) holds it for that thin quote and for nothing it checks first (test data, paper only, already
    approved, backtest, status, window). NO_QUOTE, INVALID_LEVELS, quote_vs_levels, premium_chase, fo_ban... all
    return False."""
    if not isinstance(item, dict) or not isinstance(item.get("hard_to_exit"), dict):
        return False
    quote, gate = item.get("liquidity"), item.get("risk_gate")
    if not (isinstance(quote, dict) and quote.get("verdict") == THIN and isinstance(gate, dict)
            and gate.get("verdict") == "BLOCK"):
        return False
    if item.get("blocked_by") or gate.get("hard_failures") or gate.get("unavailable"):
        return False
    checks = [c for c in gate.get("checks") or [] if isinstance(c, dict) and not c.get("non_blocking")]
    failed = {c.get("name") for c in checks if c.get("status") == "FAIL"}
    if not failed or not failed <= THIN_CHECKS or any(c.get("status") == "UNAVAILABLE" for c in checks):
        return False
    from ideas.ideas import desk_action
    out = desk_action.verdict(item, "items")
    return out.get("desk_action") == desk_action.WATCH and out.get("watch_reason") == desk_action.liquidity_check(item)[1]
