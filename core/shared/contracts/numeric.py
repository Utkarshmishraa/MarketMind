"""Small numeric parsers shared by every service (T-2145; cleanup 17 Nov 2026: one home for the copies that
were in ideas, trades, broker, backtest and collector)."""

from __future__ import annotations

import math
import os
from typing import Any


def finite_number(value: Any) -> float | None:
    """Return finite numeric inputs as floats; reject booleans, strings and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def to_float(value: Any) -> float | None:
    """A finite float parsed from a number or a numeric string, else None (NaN and +-inf are None)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def parse_number(value: Any) -> float | None:
    """``to_float``, except that a bool is never a number (True is not 1)."""
    return None if isinstance(value, bool) else to_float(value)


def int_or_none(value: Any) -> int | None:
    """A whole number parsed like ``parse_number``, else None (2.5 is None, never 2)."""
    number = parse_number(value)
    return int(number) if number is not None and number == int(number) else None


def nice_step(value: float) -> float:
    """The round step (1, 2, 2.5, 5 or 10 times a power of ten) nearest above ``value``; 1.0 for a non-positive one."""
    if value <= 0:
        return 1.0
    exponent = 10 ** math.floor(math.log10(value))
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * exponent * 1.25:
            return m * exponent
    return 10 * exponent


def env_float(name: str, default: float) -> float:
    """A positive float from the environment variable ``name``; ``default`` when unset, unreadable or not positive."""
    try:
        value = float(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default
