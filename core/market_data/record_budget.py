"""T-3662 (owner 16 Nov 2026: "all index option details must be stored ... no restriction on any index"): the Kite request
budget of the minute chain recorder (snapshots.Recorder), checked against core/config/kite_limits.yaml before a pass.

The recorder builds, every session minute, each recorded index's chain of the two nearest expiries (ATM +-
STRIKES_EACH_SIDE listed strikes, CE and PE) plus the index list, all in shared Kite /quote batches of QUOTE_BATCH names
(Kite allows 500 instruments per call: https://kite.trade/docs/connect/v3/market-quotes/), and half a minute later
rebuilds the chains readers asked for (worst case: every chain again). Kite's quote limit is 1 request a second
(https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-10-23); kite_limiter spaces calls to the 70 % target of
kite_limits.yaml (0.67/s = 40 calls a minute). The previous-session OI of every quoted contract is one daily-candle
/instruments/historical call per contract, once a session day (cached on disk: chain._load_prev_oi).

``plan`` says whether every index fits inside RECORDER_QUOTE_SHARE of the quote target. When it does, every index is
recorded every minute. When it does not, it ROTATES (never drops): the first PINNED indices every minute, the rest in
the fewest groups that fit, one group a minute, so every index is still recorded every ``rotation_minutes`` minutes;
the plan says so (``fits`` False, ``rotation_minutes``) and the recorder logs it. Pure: no Kite call, no clock.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

CHAIN_EXPIRIES = 2          # the recorder stores the two nearest expiries of every index (T-599)
PINNED = 2                  # in a rotation, the first indices of the list (NIFTY, BANKNIFTY) stay every minute
# The share of the quote target the recorder may take a minute; the rest serves the readers' quotes (liquidity checks,
# option quotes, the index strip). ARCHITECT load control, UNCALIBRATED: not a Kite rule.
RECORDER_QUOTE_SHARE = 0.25


def quote_names(symbols: int, expiries: int = CHAIN_EXPIRIES, strikes_each_side: int = 20, index_list: int = 0) -> int:
    """Quote names of one recorder pass: each chain's options (CE + PE of 2 x strikes_each_side + 1 strikes), each
    index's spot, and the index list."""
    return symbols * (expiries * (2 * strikes_each_side + 1) * 2 + 1) + index_list


def quote_calls_per_minute(symbols: int, batch: int, strikes_each_side: int = 20, index_list: int = 0) -> int:
    """Kite /quote calls a minute: the pass and the half-minute refresh (worst case, every chain rebuilt)."""
    if symbols <= 0:
        return 0
    return 2 * math.ceil(quote_names(symbols, strikes_each_side=strikes_each_side, index_list=index_list) / batch)


def prev_oi_calls_per_day(symbols: int, strikes_each_side: int = 20) -> int:
    """/instruments/historical calls a session day for the previous-session OI (one per quoted contract)."""
    return symbols * CHAIN_EXPIRIES * (2 * strikes_each_side + 1) * 2


@dataclass(frozen=True)
class RecordPlan:
    symbols: tuple[str, ...]
    groups: tuple[tuple[str, ...], ...]   # rotation groups after the pinned indices; () when every index fits
    pinned: tuple[str, ...]
    calls_per_minute: int                 # with the plan applied
    allowed_per_minute: float
    full_calls_per_minute: int            # every index every minute
    fits: bool                            # every index every minute inside the allowance
    prev_oi_calls_per_day: int
    historical_minutes: float             # minutes of the historical target the prev-OI reads take each session day

    @property
    def rotation_minutes(self) -> int:
        return max(1, len(self.groups))

    def for_minute(self, minute: datetime) -> tuple[str, ...]:
        """The indices recorded in ``minute``: every one when the full set fits, else the pinned ones and one group."""
        if self.fits or not self.groups:
            return self.symbols
        n = int(minute.timestamp() // 60) % len(self.groups)   # the minute's number since the epoch: one group a minute
        return self.pinned + self.groups[n]

    def summary(self) -> dict:
        return {"symbols": list(self.symbols), "fits": self.fits, "calls_per_minute": self.calls_per_minute,
                "allowed_per_minute": round(self.allowed_per_minute, 1), "full_calls_per_minute": self.full_calls_per_minute,
                "rotation_minutes": 1 if self.fits else self.rotation_minutes,
                "rotation": [list(g) for g in self.groups], "prev_oi_calls_per_day": self.prev_oi_calls_per_day,
                "historical_minutes": round(self.historical_minutes, 1), "share": RECORDER_QUOTE_SHARE}


def plan(symbols: tuple[str, ...], quote_target_per_second: float, historical_target_per_second: float, batch: int,
         strikes_each_side: int = 20, index_list: int = 0, share: float = RECORDER_QUOTE_SHARE) -> RecordPlan:
    """The recorder's plan for ``symbols`` (in list order) inside ``share`` of the quote target (module docstring)."""
    symbols = tuple(symbols)
    allowed = quote_target_per_second * 60.0 * share
    calls = lambda n: quote_calls_per_minute(n, batch, strikes_each_side, index_list)   # noqa: E731
    full = calls(len(symbols))
    hist = prev_oi_calls_per_day(len(symbols), strikes_each_side)
    hist_min = hist / max(historical_target_per_second, 0.01) / 60.0
    if full <= allowed or len(symbols) <= PINNED:
        return RecordPlan(symbols, (), symbols[:PINNED], full, allowed, full, full <= allowed, hist, hist_min)
    pinned, rest = symbols[:PINNED], symbols[PINNED:]
    for k in range(2, len(rest) + 1):
        size = -(-len(rest) // k)          # indices per group (whole groups, the last may be smaller)
        if calls(len(pinned) + size) <= allowed:
            break
    else:
        k, size = len(rest), 1
    groups = tuple(rest[i:i + size] for i in range(0, len(rest), size))
    return RecordPlan(symbols, groups, pinned, calls(len(pinned) + size), allowed, full, False, hist, hist_min)
