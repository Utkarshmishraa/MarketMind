"""Corporate-action normalization for historical market data."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import pandas as pd


@dataclass(frozen=True)
class CorporateAction:
    date: date
    kind: str
    value: float


def extract_corporate_actions(history: pd.DataFrame) -> tuple[CorporateAction, ...]:
    """Return validated dividend and split events embedded in a history frame.

    Yahoo reports bonus issues through ``Stock Splits`` because both events
    change the share count and require the same historical-price rebasing.
    """
    if history.empty:
        return ()

    actions: list[CorporateAction] = []
    columns = (("Dividends", "dividend"), ("Stock Splits", "split"))
    for column, kind in columns:
        if column not in history.columns:
            continue
        for timestamp, raw_value in history[column].items():
            if pd.isna(raw_value):
                continue
            value = float(raw_value)
            if value == 0:
                continue
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"Invalid {kind} value {raw_value!r} on {timestamp}")
            actions.append(
                CorporateAction(
                    date=pd.Timestamp(timestamp).date(),
                    kind=kind,
                    value=value,
                )
            )

    return tuple(sorted(actions, key=lambda action: (action.date, action.kind)))
