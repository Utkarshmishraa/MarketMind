"""T-3776 slice (roadmap Phase 2, design V-22): the Same-bet label. Positions and open alerts that are really ONE bet are named
so, in plain words: "Same bet as your BANKNIFTY call".

Two legs are the same bet when they lean the same way (``direction``: long CE, short PE, a long future or share = +1; long
PE, short CE, a short future = -1) AND they are on the same underlying, or the correlation of the two underlyings
(``rho_of``, the one shared rule shared.contracts.correlation) is at or above ``min_rho``. A label only (D-006): nothing here
caps, blocks, sizes or orders. Where no correlation is available (a unit with no stored bars) only the same underlying
counts, and the label never claims more than it knows.

Pure: the caller passes the items and the correlation reader; no I/O, no clock.
  item  {key, name (as the page names it, e.g. "BANKNIFTY call"), underlying, direction (+1 / -1 / None), source:
         "position" | "alert"}
"""
from __future__ import annotations

from typing import Any, Callable

LABEL = "Same bet: a label from your positions and open alerts; it never blocks or sizes anything"


def direction(kind: str | None, option_type: str | None, side: str | None) -> int | None:
    """+1 when the leg gains as its underlying rises, -1 when it gains as it falls, None when it cannot be told."""
    k, o, s = str(kind or "").upper(), str(option_type or "").upper(), str(side or "").upper()
    sign = 1 if s == "BUY" else -1 if s == "SELL" else None
    if sign is None:
        return None
    if k == "OPTION":
        return sign if o == "CE" else -sign if o == "PE" else None
    return sign if k in ("FUTURE", "FUTURES", "EQUITY") else None


def bet_name(underlying: str | None, kind: str | None, option_type: str | None) -> str:
    """How a leg is named in the label: the underlying as the page names it and what it is: 'Bank NIFTY call', 'NIFTY put',
    'TCS future', 'TCS shares'."""
    from shared.contracts.kite_names import INDEX_LABELS
    root = str(underlying or "").upper()
    k, o = str(kind or "").upper(), str(option_type or "").upper()
    what = "call" if k == "OPTION" and o == "CE" else "put" if k == "OPTION" and o == "PE" else \
        "future" if k in ("FUTURE", "FUTURES") else "shares" if k == "EQUITY" else "position"
    return f"{INDEX_LABELS.get(root, root)} {what}".strip()


def _same(a: dict, b: dict, rho_of: Callable[[str, str], float | None] | None, min_rho: float) -> bool:
    if a.get("direction") is None or a.get("direction") != b.get("direction"):
        return False
    ua, ub = str(a.get("underlying") or "").upper(), str(b.get("underlying") or "").upper()
    if not ua or not ub:
        return False
    if ua == ub:
        return True
    rho = rho_of(ua, ub) if rho_of else None
    return rho is not None and rho >= min_rho


def words(others: list[dict]) -> str:
    """'Same bet as your BANKNIFTY call', 'Same bet as the NIFTY call alert', '... and 2 more'."""
    if not others:
        return ""
    first = others[0]
    named = f"your {first['name']}" if first.get("source") == "position" else f"the {first['name']} alert"
    return f"Same bet as {named}" + (f" and {len(others) - 1} more" if len(others) > 1 else "")


def same_bets(items: list[dict], rho_of: Callable[[str, str], float | None] | None = None,
              min_rho: float = 0.8) -> dict[str, dict[str, Any]]:
    """{item key: {"same_bet_as": [keys of the others], "label": words}} for every item that shares a bet with at least one
    other (positions listed before alerts in the words). Items with no partner are left out."""
    out: dict[str, dict[str, Any]] = {}
    for a in items:
        others = [b for b in items if b is not a and b.get("key") != a.get("key") and _same(a, b, rho_of, min_rho)]
        if others:
            others.sort(key=lambda b: (b.get("source") != "position", str(b.get("name"))))
            out[str(a["key"])] = {"same_bet_as": [str(b["key"]) for b in others], "label": words(others)}
    return out
