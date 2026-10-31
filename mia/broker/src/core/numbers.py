"""Safe numeric reads for stored or provider data (T-154).

Stored stories and provider payloads can carry `null`, malformed strings or "NaN"/"Infinity" in numeric
fields. `float(x.get("k", default))` only covers a *missing* key, so a stored null raised TypeError and
took down whole routes (News, Portfolio, Ledger). `finite_or` returns the default for anything that is not a
finite number.
"""
from __future__ import annotations

import math


def finite_or(value, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return float(default)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    return number if math.isfinite(number) else float(default)
