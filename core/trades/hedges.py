"""T-3356 (board review 12 Nov 2026, trader-workflow-sebi F1): protective hedges are one position, not two trades.

The owner holds a long future with a long put on the same underlying (NIFTY JAN FUT + NIFTY JAN 25000 PE; BANKNIFTY the
same). Judged leg by leg, each put said "Exit — at or through the stop", its stop events flapped, and a pair that was
+₹48k net showed as a red -₹23.6k row. A protective put (or call) is insurance on the other leg: its own premium stop is
not an exit signal.

A protective hedge here: on ONE underlying (at_open.underlying_name: NIFTY, BANKNIFTY, a stock), base legs that are a
long future or stock with long puts, or a short future or stock with long calls, the options' quantity covering the
base quantity (sum of option quantity >= sum of base quantity, in underlying units). Partly covered legs stay apart
(each judged alone, as before). Pure functions: no I/O, no clock. Read-only: nothing here places, modifies or cancels an
order.

The group's figures:
  * pnl: the sum of the legs' own open P&L (the same figures each row shows; gross);
  * stop: the base leg's stop in force (the pair's stop; with several base legs the nearest one, the first to fire);
  * at_stop: the pair's P&L if the base contract trades at the farthest base stop: the base legs to their stops, each
    option at its intrinsic value there (time value left out, and a future above spot makes a put's intrinsic at the
    future's price smaller), so the real figure is no worse than this;
  * floor: the most the pair can lose held to the option's expiry (the P&L at the strikes; the option covers the base,
    so the payoff is lowest at a strike), gross of charges.
Owner 12 Nov 2026 (one combined look at a hedge): also the break-even of the pair at expiry (the base's average price
moved by the premium paid per base unit), the level the protection covers (the put's strike, the call's), the premium
paid and what the protection is worth now, and the base contract's price now.
T-3525 (owner 14 Nov 2026, multi-leg strategies Phase 0): each group is also a strategy (``strategy``: the shared
strategy contract, family PROTECTIVE_HEDGE, SUGGESTED until the owner confirms it; trades.strategies serves it as a
suggestion). The monitoring above is unchanged: roles, verdicts and figures are the same.
"""
from __future__ import annotations

import re

from shared.contracts import strategy_legs
from shared.contracts.kite_names import short_contract
from trades.at_open import underlying_name
from trades.personal_rules import _fmt_price, _fmt_rupees
from shared.contracts.numeric import parse_number

BASE, PROTECTION = "BASE", "PROTECTION"
HEDGE_LEG = "HEDGE_LEG"   # the protection leg's verdict reason (view_parts.VERDICT_WORDS: "protection")
BASE_KINDS = ("FUTURE", "EQUITY")
AT_STOP_BASIS = ("the base legs at their stops, each option at its intrinsic value there (time value left out), "
                 "gross of charges; the real figure is no worse than this")
FLOOR_BASIS = "held to the option's expiry, the lowest P&L of the pair (at a strike), gross of charges"
# the rule verdict's own advice words (personal_rules._verdict: " · advice: move it to cost 59,636.60")
_ADVICE = re.compile(r" · advice: move it to [^·]*?(?= · |$)")


def _side(leg: dict) -> int:
    qty = parse_number(leg.get("quantity"))
    if str(leg.get("side") or "").upper() == "SELL" or (qty is not None and qty < 0):
        return -1
    return 1


def _qty(leg: dict) -> float:
    return abs(parse_number(leg.get("quantity")) or 0.0)


def _is_open(leg: dict) -> bool:
    return str(leg.get("status") or "OPEN").upper() == "OPEN" and _qty(leg) > 0


def _protects(leg: dict, direction: int) -> bool:
    """A bought put protects a long base, a bought call a short one."""
    if str(leg.get("kind") or "").upper() != "OPTION" or _side(leg) != 1 or parse_number(leg.get("strike")) is None:
        return False
    return str(leg.get("option_type") or "").upper() == ("PE" if direction == 1 else "CE")


def find(legs) -> list[dict]:
    """The protective hedges among open legs: [{underlying, direction, base: [legs], protection: [legs]}], fully
    covered only. Legs with no id or no underlying are left out (judged alone)."""
    by_root: dict[str, list[dict]] = {}
    for leg in legs or []:
        if isinstance(leg, dict) and leg.get("id") and _is_open(leg) and (root := underlying_name(leg)):
            by_root.setdefault(root, []).append(leg)
    found = []
    for root, rows in sorted(by_root.items()):
        for direction in (1, -1):
            base = [r for r in rows if str(r.get("kind") or "").upper() in BASE_KINDS and _side(r) == direction]
            cover = [r for r in rows if _protects(r, direction)]
            if base and cover and sum(_qty(r) for r in cover) >= sum(_qty(r) for r in base):
                found.append({"underlying": root, "direction": direction, "base": base, "protection": cover})
    return found


def roles(legs) -> dict[str, str]:
    """{leg id: BASE | PROTECTION} for every leg of a protective hedge (the monitor's one question per leg)."""
    return {str(leg["id"]): role for h in find(legs)
            for role, part in ((BASE, h["base"]), (PROTECTION, h["protection"])) for leg in part}


def _stop_of(item: dict) -> float | None:
    """The leg's stop in force as its row shows it: the verdict's stop, else the open risk's, else the rule stop."""
    for value in ((item.get("verdict") or {}).get("stop"), (item.get("risk_now") or {}).get("stop"),
                  (item.get("levels") or {}).get("current_stop"), (item.get("levels") or {}).get("stop")):
        if parse_number(value) is not None:
            return parse_number(value)
    return None


def _pnl_at(leg: dict, price: float) -> float | None:
    """The leg's gross P&L if the underlying contract trades at ``price`` (an option at its intrinsic value)."""
    avg, qty = parse_number(leg.get("avg_price")), _qty(leg)
    if avg is None:
        return None
    if str(leg.get("kind") or "").upper() == "OPTION":
        strike = parse_number(leg.get("strike"))
        value = max(strike - price, 0.0) if str(leg.get("option_type")).upper() == "PE" else max(price - strike, 0.0)
        return _side(leg) * qty * (value - avg)
    return _side(leg) * qty * (price - avg)


def _total(legs: list[dict], price: float) -> float | None:
    parts = [_pnl_at(leg, price) for leg in legs]
    return None if None in parts else round(sum(parts), 2)


def _name(leg: dict) -> str:
    return short_contract(str(leg.get("name") or leg.get("display_name") or leg.get("tradingsymbol") or "leg"))   # T-4309: one style


def _combined(base: list[dict], cover: list[dict], d: int) -> dict:
    """Owner 12 Nov 2026: the pair's own figures: break-even at expiry, the level covered, the premium paid and worth now."""
    q = sum(_qty(b) for b in base)
    avgs = [parse_number(b.get("avg_price")) for b in base]
    paid = [parse_number(c.get("avg_price")) for c in cover]
    ltps = [parse_number(c.get("ltp")) for c in cover]
    strikes = [parse_number(c.get("strike")) for c in cover]
    premium = None if None in paid else round(sum(_qty(c) * p for c, p in zip(cover, paid)), 2)
    breakeven = None
    if q and None not in avgs and premium is not None:
        avg = sum(_qty(b) * a for b, a in zip(base, avgs)) / q
        breakeven = round(avg + d * premium / q, 2)
    # owner 12 Nov 2026 16:10 ("price ... must be calculated together"): the pair's own price per base unit, entry and
    # now: the future's price plus the put's (minus the call's for a short), so (now - entry) x quantity is the net P&L
    ltp_b = [parse_number(b.get("ltp")) for b in base]
    worth = None if None in ltps else sum(_qty(c) * v for c, v in zip(cover, ltps))
    pair_now = None
    if q and None not in ltp_b and worth is not None:
        pair_now = round(sum(_qty(b) * v for b, v in zip(base, ltp_b)) / q + d * worth / q, 2)
    return {"pair_entry": breakeven, "pair_now": pair_now, "breakeven": breakeven, "covered_at": (max(strikes) if d == 1 else min(strikes)) if None not in strikes else None,
            "covered_side": "below" if d == 1 else "above", "premium_paid": premium,
            "protection_now": None if None in ltps else round(sum(_qty(c) * v for c, v in zip(cover, ltps)), 2),
            "base_now": parse_number(base[0].get("ltp")), "base_qty": q}


def strategy_of(hedge: dict, group_id: str) -> dict:
    """The pair as a strategy (shared.contracts.strategy_legs): its base and protection legs with their own side, a
    SUGGESTED protective hedge on one underlying. A long base is bullish, a short one bearish."""
    legs = [strategy_legs.leg({**leg, "underlying": hedge["underlying"]}, ref_kind="PERSONAL_LEG", leg_ref=str(leg["id"]),
                              role=role, side="BUY" if _side(leg) == 1 else "SELL")
            for role, part in ((BASE, hedge["base"]), (PROTECTION, hedge["protection"])) for leg in part]
    return strategy_legs.strategy(strategy_id=group_id, source="PERSONAL", legs=legs, origin=strategy_legs.SUGGESTED,
                                  family=strategy_legs.PROTECTIVE_HEDGE, underlying=hedge["underlying"],
                                  direction="BULLISH" if hedge["direction"] == 1 else "BEARISH")


def group_of(hedge: dict) -> dict:
    """One protective hedge as the page shows it: its legs, combined P&L, the pair's stop and its worst cases."""
    base, cover, d = hedge["base"], hedge["protection"], hedge["direction"]
    legs = [*base, *cover]
    pnls = [parse_number(leg.get("pnl")) for leg in legs]
    pnl = None if None in pnls else round(sum(pnls), 2)
    stops = [_stop_of(leg) for leg in base]
    known = [s for s in stops if s is not None]
    stop = (max(known) if d == 1 else min(known)) if known and len(known) == len(stops) else None
    farthest = (min(known) if d == 1 else max(known)) if stop is not None else None
    at_stop = _total(legs, farthest) if farthest is not None else None
    lows = [v for v in (_total(legs, parse_number(c.get("strike"))) for c in cover) if v is not None]
    floor = min(lows) if lows and len(lows) == len(cover) else None
    kind = "put" if d == 1 else "call"
    title = f"protective {kind}"   # the market's name (owner 17 Nov 2026): a bought put on a long base, a bought call on a short one
    what = f"{'long' if d == 1 else 'short'} {' + '.join(_name(b) for b in base)} protected by {' + '.join(_name(c) for c in cover)}"
    group_id = f"hedge:{hedge['underlying']}:{'LONG' if d == 1 else 'SHORT'}"
    return {"id": group_id, "underlying": hedge["underlying"], "strategy": strategy_of(hedge, group_id),
            "direction": "LONG" if d == 1 else "SHORT", "label": f"{hedge['underlying']} {title}", "what": what,
            "like": f"behaves like a bought {'call' if d == 1 else 'put'}: the loss is limited, the gain is not",
            "legs": [str(leg["id"]) for leg in legs], "base_ids": [str(b["id"]) for b in base],
            "protection_ids": [str(c["id"]) for c in cover],
            "pnl": pnl, "pnl_basis": "the legs' open P&L added (the same figures as each row), gross",
            "pnl_reason": None if pnl is not None else "a leg has no price yet, so no combined P&L",
            "stop": stop, "stop_of": f"{_name(base[0])} stop" if stop is not None else None,
            "at_stop": at_stop, "at_stop_price": farthest, "at_stop_basis": AT_STOP_BASIS,
            "floor": floor, "floor_basis": FLOOR_BASIS, **_combined(base, cover, d),
            "headline": (f"{title.capitalize()}: net {_fmt_rupees(pnl)}"
                         + (f" · pair stop {_fmt_price(stop)} ({_name(base[0])})" if stop is not None else "")
                         + (f" · at the stop about {_fmt_rupees(at_stop)}" if at_stop is not None else "")
                         + (f" · most it can lose {_fmt_rupees(floor)} (held to the {kind}'s expiry)" if floor is not None else ""))}


def protection_verdict(item: dict, group: dict, base_by_id: dict) -> dict:
    """The protection leg's verdict: never EXIT on its own premium stop (the pair's stop decides). The leg's own rule
    verdict is kept by name (``leg_verdict``) for its trade file."""
    ltp, qty, strike = parse_number(item.get("ltp")), _qty(item), parse_number(item.get("strike"))
    worth = f"worth {_fmt_rupees(ltp * qty, signed=False)} now" if ltp is not None else "its price is not read yet"
    side = "below" if str(item.get("option_type")).upper() == "PE" else "above"
    base = base_by_id.get(group["base_ids"][0]) or {}
    pair = (f" · the pair's stop is {_fmt_price(group['stop'])} on {_name(base)}" if group.get("stop") is not None
            else " · the pair's stop is the protected leg's")
    return {"action": "HOLD", "tone": None, "stop": group.get("stop"), "advised_stop": None, "reason": HEDGE_LEG,
            "group": group["id"], "leg_verdict": item.get("verdict"),
            "headline": f"Protection for {_name(base)}: {worth}, covers {side} {_fmt_price(strike)}{pair}"}


def base_verdict(verdict: dict, group: dict) -> dict:
    """The protected leg's verdict inside its pair. T-3940 (live 17 Nov, BANKNIFTY JAN FUT with its 60000 put: "Next:
    Trail stop to 59,636.60"): a stop the rules would trail to on the covered side of the protection (below the put's
    strike for a long, above the call's for a short) is not offered: the option already covers the pair there, so that
    stop would only sell the future inside its own protection. The stop in force and the rest of the verdict stay."""
    advised, covered = parse_number(verdict.get("advised_stop")), parse_number(group.get("covered_at"))
    d = 1 if group.get("direction") == "LONG" else -1
    if advised is None or covered is None or d * (advised - covered) >= 0:
        return verdict
    note = (f" · no trail {group.get('covered_side') or ('below' if d == 1 else 'above')} {_fmt_price(covered)}: "
            f"the {'put' if d == 1 else 'call'} already covers there")
    return {**verdict, "advised_stop": None,
            "headline": _ADVICE.sub(note, str(verdict.get("headline") or ""), count=1)}


def annotate(items: list[dict]) -> list[dict]:
    """Marks every leg of a protective hedge (``hedge``: group id and role) and gives each protection leg the pair's
    verdict (protection_verdict); a protected leg keeps its own, without a trail inside the protection (base_verdict).
    Returns the groups (group_of), [] when there is none. Mutates the items."""
    by_id = {str(i.get("id")): i for i in items if isinstance(i, dict)}
    groups = []
    for hedge in find(items):
        group = group_of(hedge)
        groups.append(group)
        for leg_id in group["legs"]:
            item = by_id[leg_id]
            role = PROTECTION if leg_id in group["protection_ids"] else BASE
            item["hedge"] = {"group": group["id"], "role": role, "label": group["label"]}
            if role == PROTECTION and item.get("verdict") is not None:
                item["verdict"] = protection_verdict(item, group, by_id)
            elif role == BASE and item.get("verdict") is not None:
                item["verdict"] = base_verdict(item["verdict"], group)
    return groups
