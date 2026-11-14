"""The daily bars refresh of the evening scan (IdeasService mixin, moved from ideas/service.py on 8 Nov 2026): the
overlap re-read that catches Kite's corporate-action re-adjustments (T-498 / T-2638) and the morning re-read of the
newest day closes (T-3186)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from shared.contracts.kite_history import close_moved
from ideas import clock as clk
from ideas.candles import KiteHistoryError
from shared.contracts.bar import Bar
from ideas.ideas.simulate import session_close_at

_log = logging.getLogger(__name__)


class DailyRefresh:
    # T-498 (corporate actions): Kite adjusts its historical candles for splits, bonuses, rights, spin-offs and
    # extraordinary dividends, retroactively, so a past date can return different prices later (the Zerodha support
    # citation, retrieved 2026-11-01, is in shared.contracts.kite_history; WHEN Kite applies it is UNVERIFIED; there is
    # no corporate-actions API). Appending only new days would leave our stored pre-event bars unadjusted next to
    # adjusted new ones: a fake jump in every level built on them. So each refresh re-reads the last DAILY_OVERLAP_DAYS
    # of days we already hold; if any overlapping close moved (shared.contracts.kite_history close_moved, the one
    # re-adjust rule) or market_data reports the re-adjustment, the symbol's whole series is refetched and replaced in
    # one transaction.
    # T-2638 (found 1 Nov 2026): the overlap went through market_data's plain read, which serves held completed days
    # without asking Kite, so the check compared the cache with itself. The overlap is now market_data's re-adjust read
    # (``recheck``, T-2636: fresh from Kite) once per symbol and trading session (shared.session.session_of; a weekend,
    # holiday or pre-open morning belongs to the last session; an unverified day = the plain read, nothing recorded).
    DAILY_OVERLAP_DAYS = 10

    DAILY_HISTORY_DAYS = 450

    @staticmethod
    def readjusted(stored: list[Bar], fetched: list[Bar]) -> list[str]:
        """Sessions present in both whose close moved (shared close_moved); [] = consistent."""
        mine = {b.session: b.close for b in stored}
        return [f"{b.session.isoformat()} {mine[b.session]:g}->{b.close:g}" for b in fetched
                if b.session in mine and close_moved(mine[b.session], b.close)]

    @staticmethod
    def close_corrected_only(moved: list[str], last: date) -> bool:
        """T-2053: True when the ONLY overlap session that moved is the newest one we stored. A corporate action makes
        Kite re-adjust every bar before the ex-date, so the whole overlap moves; one moved newest bar is that day's
        close being corrected after we stored it (e.g. a bar stored before the official close was final: 16-23 Oct
        the 15:35 scan stored a provisional close and the next scan refetched ~710 whole series, 1,460 history calls
        in 12 min on 26 Oct). Upserting the overlap fixes that bar; no 450-day refetch."""
        return len(moved) == 1 and moved[0].split(" ", 1)[0] == last.isoformat()

    @staticmethod
    def overlap_readjusted(stored: list[Bar], fetched: list[Bar]) -> bool:
        """T-3186: a bar whose open moved with its close is a re-adjustment (the T-2053 rule, ``candle_readjusted``): the
        evening's day candle is later corrected in close and volume alone."""
        mine = {b.session: b for b in stored}
        return any(close_moved(mine[b.session].close, b.close) and close_moved(mine[b.session].open, b.open)
                   for b in fetched if b.session in mine)

    def closes_reread_due(self, latest: dict | None) -> bool:
        """T-3186: the newest day candles are read once more after the morning login and before the pre-open, because the
        evening's read can hold the pre-auction close. Due while no scan of that session was made from the settled
        instant on (a saved scan is the record, so a restart does not read again)."""
        session = shared.session.day_close_reread_due(self.clock())
        if session is None:
            return False
        if not latest or latest.get("as_of") != session.isoformat():
            return True
        return shared.session.day_close_provisional(session, datetime.fromisoformat(str(latest.get("created_at"))))

    async def _daily_overlap(self, symbol: str, token: int, start: datetime, end: datetime,
                             close_reread: bool = False) -> tuple[list[Bar], bool]:
        """T-2638: (day bars of [start, end], market_data re-adjusted the token). Once per symbol and trading session
        the read is market_data's re-adjust check (fresh from Kite; it drops the token's held days on a moved close);
        otherwise, and on an unverified day (session None, nothing recorded), the plain read. T-3186 ``close_reread``:
        market_data's settled read, which keeps its own once-per-session mark."""
        if close_reread:
            settled_read: list[bool] = []
            bars = await self._history(token, "day", start, end, recheck=settled_read.append, close_reread=True)
            return bars, any(settled_read)
        session = shared.session.session_of(clk.now())
        if session is None or self._daily_rechecked.get(symbol) == session:
            return await self._history(token, "day", start, end), False
        seen: list[bool] = []
        bars = await self._history(token, "day", start, end, recheck=seen.append)
        self._daily_rechecked[symbol] = session   # only after a read that succeeded: a failure re-reads next scan
        return bars, any(seen)

    def _drop_daily_contexts(self, symbol: str) -> None:
        """T-2638: the previous-session contexts held in memory for ``symbol`` were built on the replaced series."""
        for key in [k for k in self._prev if k[0] == symbol]:
            self._prev.pop(key, None)

    async def refresh_daily(self, symbols: list[str], tokens: dict[str, int], target: date,
                            recheck: set[str] | None = None, reread_closes: bool = False) -> None:
        """Daily bars of ``symbols`` through ``target``. ``recheck`` names the symbols whose overlap is read fresh
        once per session (the equities: an index is never re-adjusted); None = every symbol.
        T-3186 ``reread_closes``: the morning pass (``closes_reread_due``). A symbol that already holds ``target`` is read
        again as well, indices too, until the pre-open; the symbols not reached wait for the next evening's overlap read.
        A corrected close replaces that bar alone and drops the contexts built on it, never the series."""
        self.state.update(phase="DAILY_BARS", done=0, total=len(symbols))
        end = session_close_at(target)          # T-360: schedule-driven (official close known)
        readjusted: dict[str, str] = {}
        corrected: dict[str, str] = {}
        not_reached = 0
        for symbol in symbols:
            if reread_closes and shared.session.day_close_reread_due(clk.now()) is None:
                not_reached += 1
                self.state["done"] += 1
                continue
            last = await asyncio.to_thread(self.store.last_daily_session, symbol)   # T-564: off the loop
            if not last or last < target or reread_closes:
                start = shared.session.fetch_start(last - timedelta(days=self.DAILY_OVERLAP_DAYS) if last
                                                   else target - timedelta(days=self.DAILY_HISTORY_DAYS))
                dropped = False
                try:
                    if last and (recheck is None or symbol in recheck or reread_closes):
                        bars, dropped = await self._daily_overlap(symbol, tokens[symbol], start, end, reread_closes)
                    else:
                        bars = await self._history(tokens[symbol], "day", start, end)
                except KiteHistoryError as exc:   # E-008: keep the stored daily bars; retried on the next scan
                    _log.warning("idea_daily_history_failed symbol=%s error=%s", symbol, exc)
                    bars = []
                bars = [b for b in bars if b.session <= target]
                held = await asyncio.to_thread(self.store.daily_bars, symbol) if last else []
                moved = self.readjusted(held, bars)
                if moved and not dropped and (self.close_corrected_only(moved, last) or (
                        reread_closes and not self.overlap_readjusted(held, bars))):
                    corrected[symbol] = moved[-1]   # the upsert below replaces that bar
                    if reread_closes:
                        self._drop_daily_contexts(symbol)
                elif moved or dropped:
                    try:
                        full = await self._history(tokens[symbol], "day", shared.session.fetch_start(
                            target - timedelta(days=self.DAILY_HISTORY_DAYS)), end)
                    except KiteHistoryError as exc:   # keep the old series; the next scan tries again (overlap still moved)
                        _log.warning("idea_daily_readjust_failed symbol=%s error=%s", symbol, exc)
                        full = []
                    full = [b for b in full if b.session <= target]
                    if full:
                        await asyncio.to_thread(self.store.replace_daily_bars, symbol, full)
                        self._drop_daily_contexts(symbol)
                        readjusted[symbol] = "; ".join(moved[:3]) or "market-data re-adjusted"
                        _log.warning("idea_daily_readjusted symbol=%s sessions=%d first_moved=%s market_data=%s",
                                     symbol, len(full), moved[0] if moved else "-", dropped)
                    self.state["done"] += 1
                    continue
                await asyncio.to_thread(self.store.upsert_daily_bars, symbol, bars)
            self.state["done"] += 1
        self.state["daily_readjusted"] = {"session": target.isoformat(), "symbols": readjusted}
        self.state["daily_close_corrected"] = {"session": target.isoformat(), "count": len(corrected),
                                               "sample": dict(sorted(corrected.items())[:5])}
        if reread_closes:
            self.state["daily_close_reread"] = {"session": target.isoformat(), "at": clk.now().isoformat(),
                                                "read": len(symbols) - not_reached, "not_reached": not_reached,
                                                "corrected": len(corrected)}
        if corrected:
            _log.info("idea_daily_close_corrected symbols=%d session=%s", len(corrected),
                      next(iter(corrected.values())).split(" ", 1)[0])
