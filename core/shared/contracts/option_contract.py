"""The option contract type of every service (T-3022: moved here from ideas.ideas.options, so the backtest and the
ideas service share it without importing each other): the Kite instrument master's fields, the F&O exchange, the
session owner's expiry instant and the Kite display name. Pure: shared.session and shared.contracts only."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

import shared.session
from shared.contracts.kite_names import is_index, kite_display_name, option_exchange


@dataclass(frozen=True)
class Contract:
    tradingsymbol: str
    instrument_token: int
    underlying: str
    expiry: date
    strike: float
    option_type: str
    lot_size: int
    tick_size: float | None = None   # T-876: Kite instrument master tick_size (None = unknown: 0.05 fallback)
    exchange: str | None = None      # T-1256: Kite instrument master exchange (NFO / BFO); None = not carried

    @property
    def kite_exchange(self) -> str:
        """The instrument master's exchange when carried, else the underlying's F&O exchange (SENSEX/BANKEX: BFO)."""
        return str(self.exchange).upper() if self.exchange else option_exchange(self.underlying)

    def expiry_at(self) -> datetime:
        """T-3595: the session owner's expiry instant of this contract (shared.session.option_expiry_at), the index or the
        stock option one by its underlying. Raises shared.session.ScheduleError when the schedule does not state it."""
        return shared.session.option_expiry_at(self.expiry, index=is_index(self.underlying))

    @property
    def label(self) -> str:
        """Zerodha Kite display name (e.g. 'NIFTY 6th w OCT 22400 CE'); weekly/monthly from the tradingsymbol."""
        return kite_display_name(self.underlying, self.expiry, self.strike, self.option_type, self.tradingsymbol)
