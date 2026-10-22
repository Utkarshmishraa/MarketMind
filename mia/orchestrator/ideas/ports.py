"""T-1389 (Test a day 4/8): the bars and quotes ports of the ideas engine.

The engine reads market data at three points: closed bars (``IdeasService._history``: engine 1m bars, else the
insight_data history endpoint, orchestrator.bar_source), the equity / index quote screen (``fetch_zerodha_batch_quotes``
in the slow and fast passes) and option quotes (``liquidity.prefetch_contract_quotes``: engine WebSocket, else one
Insight option-quotes request; the chain read ``liquidity.fetch_chain``). Live nothing is installed here and every one
of those reads runs exactly as before. A Test-a-day sandbox run (replay_lab.sandbox, T-1390) installs a replay
implementation for its own process, reading the recorded day (1-minute bars, the quote tape) on the clock of
orchestrator.clock; it never contacts Kite, Insight or the engine.

Port contract (a replay implementation must keep it; the sandbox tests prove it):
* nothing after the clock: no bar that closes after ``clock.now()``, no quote received (or stamped) after it, never a
  forming bar (a recorded bar is the FINAL bar, so a forming copy would leak the rest of its minute);
* a contract or symbol with nothing recorded is a DATA_GAP (``DataGap`` for bars, a ``(None, "DATA_GAP: ...")``
  answer for a quote), never a made-up or carried-forward price, so every gate fails closed exactly as it does live
  when a quote is missing.

One installed pair per process (like the clock); ``use(...)`` installs it for a block and always restores the
previous one. Decision support only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, Protocol

from orchestrator.candles import Candle, KiteHistoryError

DATA_GAP = "DATA_GAP"


class DataGap(KiteHistoryError):
    """No recorded data answers this read. A KiteHistoryError on purpose: the engine already treats a failed history
    read as 'keep the cached bars, skip this symbol this pass' (audit E-008), which is the honest behaviour for a gap."""

    def __init__(self, detail: str) -> None:
        super().__init__(f"{DATA_GAP}: {detail}")
        self.detail = detail


class BarsPort(Protocol):
    label: str

    async def candles(self, token: int, interval: str, start: datetime, end: datetime) -> list[Candle]:
        """CLOSED candles of ``token`` opening in [start, end] ("1m" | "5m" | "15m" | "day"); raises DataGap."""


class QuotesPort(Protocol):
    label: str

    async def option_quotes(self, symbols: list[str], contracts: dict[str, dict]) -> dict:
        """{tradingsymbol: (quote body | None, reason | None)} in the liquidity / option-quotes shape."""

    async def batch_quotes(self, names: list[str]) -> list[dict]:
        """Rows like fetch_zerodha_batch_quotes ({"symbol", "last_price"}) for Kite names ("NSE:INFY"); a name with
        nothing recorded is left out (the screen then treats it as unquoted, as live)."""


_installed: dict = {"bars": None, "quotes": None}


def bars() -> BarsPort | None:
    """The installed bars port; None = the live bar path."""
    return _installed["bars"]


def quotes() -> QuotesPort | None:
    """The installed quotes port; None = the live quote paths."""
    return _installed["quotes"]


def install(bars: BarsPort | None = None, quotes: QuotesPort | None = None) -> tuple:
    """Install both ports (None = live for that one); returns the (bars, quotes) pair it replaced."""
    previous = (_installed["bars"], _installed["quotes"])
    _installed.update(bars=bars, quotes=quotes)
    return previous


@contextmanager
def use(bars: BarsPort | None = None, quotes: QuotesPort | None = None) -> Iterator[None]:
    previous = install(bars, quotes)
    try:
        yield
    finally:
        install(*previous)
