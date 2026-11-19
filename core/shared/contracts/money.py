"""T-2823: the ONE server money formatter (every service's plain text: reasons, card lines, alert texts, briefs).

Rupees are written with the rupee sign and Indian digit grouping, the same as the web client's ``numberText(v, '₹')``
(core/web/lib/ui-core/fact-format.ts): a minus sign (U+2212) for a loss, whole rupees from ₹100 up, paise kept below
₹100. A price (a premium, an entry, a stop) keeps its paise at any size. Display only: nothing here changes a value.
"""
from __future__ import annotations

import math
from typing import Any

SIGN = "₹"
MINUS = "−"
UNKNOWN = "unknown"


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def group(whole: int) -> str:
    """Indian digit grouping of a non-negative whole number: 13290000 -> '1,32,90,000'."""
    n = str(abs(int(whole)))
    if len(n) <= 3:
        return n
    head, parts = n[:-3], [n[-3:]]
    while len(head) > 2:
        head, parts = head[:-2], [head[-2:], *parts]
    return ",".join([head, *parts] if head else parts)


def _digits(a: float, paise: bool, trim: bool = True) -> str:
    """``a`` (>= 0) grouped; ``paise`` keeps two decimals when there are any (``trim``: trailing zero dropped, like the
    web client's amounts), else whole rupees."""
    if not paise:
        return group(round(a))
    cents = round(a * 100)
    whole, frac = divmod(cents, 100)
    if not frac:
        return group(whole)
    return group(whole) + (f".{frac:02d}".rstrip("0") if trim else f".{frac:02d}")


def rupees(value: Any, *, signed: bool = False, unknown: str = UNKNOWN) -> str:
    """An amount: '₹1,32,900', '−₹634', '₹5.5'; ``signed`` adds '+' to a gain. Not a number: ``unknown``."""
    v = _number(value)
    if v is None:
        return unknown
    sign = MINUS if v < 0 and round(abs(v), 2) else "+" if signed and v > 0 else ""
    return f"{sign}{SIGN}{_digits(abs(v), abs(v) < 100)}"


def rupee_price(value: Any, *, unknown: str = UNKNOWN) -> str:
    """A price with its paise at any size: '₹125.35', '₹1,250', '₹24,350.50'. Not a number: ``unknown``."""
    v = _number(value)
    if v is None:
        return unknown
    return f"{MINUS if v < 0 else ''}{SIGN}{_digits(abs(v), True, trim=False)}"


def rupee_crore(value: Any, *, unknown: str = UNKNOWN) -> str:
    """An amount in crore (T-2976: the option-chain flow lines): 12_000_000 -> '₹1.20 Cr', two decimals of a crore,
    Indian grouping of the whole crores. ``value`` is in rupees. Not a number: ``unknown``."""
    v = _number(value)
    if v is None:
        return unknown
    cr = abs(v) / 1e7
    whole, frac = divmod(round(cr * 100), 100)
    return f"{MINUS if v < 0 and round(cr, 2) else ''}{SIGN}{group(whole)}.{frac:02d} Cr"
