"""Small numeric parsers shared by every service (decisions, trades); T-2145 moved them here from orchestrator."""

from __future__ import annotations

import math
from typing import Any


def finite_number(value: Any) -> float | None:
    """Return finite numeric inputs as floats; reject booleans, strings and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)
