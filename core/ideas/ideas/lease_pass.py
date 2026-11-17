"""The fast pass's stream leases (IdeasService mixin, moved from ideas/service.py on 8 Nov 2026): the option contracts
of open ideas, positions and Desk cards, the morning scan's new stocks and the paper trials' picks go on the engine's
stream (ideas/ideas/stream_leases.py holds the leases)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date

from ideas import bar_source
from ideas.ideas import ports
from ideas.ideas.idea_rows import ENTRY_PENDING_STATUSES
from ideas.ideas.picks_rows import OPEN_STATUSES
from ideas.ideas.stream_leases import enabled as stream_leases_enabled
from ideas.ideas.stream_leases import lease_targets, pick_lease_max, scan_stock_targets

_log = logging.getLogger(__name__)


class LeasePass:
    async def _renew_stream_leases(self, today: date, params: dict) -> None:
        """T-1552 / T-1553: lease the option contracts of open positions and active / waiting option ideas into the
        engine's stream (bars + tick tape). Not in a sandbox run (its bars are recorded), not with the engine's bars
        switched off (ORCHESTRATOR_ENGINE_BARS=false: an engine incident, unit tests); never fails the pass."""
        # T-2892: what _lease_read follows between passes (the read leases share the pick switch and max)
        self._read_lease_max = pick_lease_max(params) if stream_leases_enabled(params) else 0
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            # T-1148: every open status (picks_rows.OPEN_STATUSES), so a carried idea past its first target stays leased
            active = [row for status in OPEN_STATUSES
                      for row in await asyncio.to_thread(self.store.ideas, status, 5000, None, False, 0, "none")]
            waiting = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
            links = await asyncio.to_thread(self.store.links, ("ENTERED",))
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_lease_targets_failed error=%s", type(exc).__name__)
            return
        try:   # T-1314 / T-2112: the option cards the Desk shows today (pending and held queue rows), newest first
            from ideas.ideas.monitor_cards import held_floor
            from ideas.inbox import HELD_BACKTEST
            cards = await asyncio.to_thread(self.store.inbox.select, statuses=["PENDING_APPROVAL", HELD_BACKTEST],
                                            categories=["OPTION_IDEA"], oldest_first=False, limit=5000,
                                            not_before=held_floor(today))
        except Exception as exc:  # noqa: BLE001 - the ideas' own leases still go out
            _log.warning("stream_lease_cards_failed error=%s", type(exc).__name__)
            cards = []
        targets = lease_targets(active, waiting, links, ENTRY_PENDING_STATUSES, desk_cards=cards)
        if targets["D"] or targets["C"]:
            await self.stream_leases.renew(self.manager.client, targets)

    def _evening_list(self, today: date) -> set[str]:
        """T-3195: the stream-only stocks the collector took at start, read once a day. A missing or stale list only means more
        names asked for once: the engine answers UNIVERSE and they are not asked for again."""
        memo = getattr(self, "_evening_list_memo", None)
        if memo is None or memo[0] != today:
            from shared.contracts import evening_stream_list
            memo = (today, {n.upper() for n in evening_stream_list.names_for(evening_stream_list.data_dir(), today)[0]})
            self._evening_list_memo = memo
        return memo[1]

    async def _lease_scan_stocks(self, today: date, params: dict, tokens: dict[str, int], contracts: dict, scan: dict) -> None:
        """T-3195: a stock the settled morning scan added goes on the stream today, through a lease (StreamLeases.lease_stocks).
        Same conditions as the option leases; never fails the pass."""
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            on_stream = await asyncio.to_thread(self._evening_list, today)
            wanted = scan_stock_targets(scan.get("watchlist"), tokens, on_stream | {s.upper() for s in contracts})   # F&O: always on
            await self.stream_leases.lease_stocks(self.manager.client, wanted, today)
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_stock_lease_failed error=%s", type(exc).__name__)
        self.engine_bars.leased_stocks = set(self.stream_leases.stock_tokens)

    async def _lease_picks(self, picks: dict[int, str], params: dict) -> None:
        """T-2430: the paper trials' picked contracts go on the stream (StreamLeases.lease_picks) before the pass reads
        their 1-minute bars, only with ideas.option_bars_lease_picks on (default off: no pick lease) and at most
        ideas.option_bars_pick_lease_max held, while ideas.option_bars_source is measure or stream (kite_history:
        nothing leased), with leasing on, a live engine and outside a sandbox run. Never fails the pass."""
        limit = pick_lease_max(params)
        if (not picks or limit <= 0 or getattr(self, "option_bars", bar_source.KITE_HISTORY) == bar_source.KITE_HISTORY
                or not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        await self.stream_leases.lease_picks(self.manager.client, picks, limit)

    async def _lease_read(self, token: int) -> bool:
        """T-2892: the lease an option read takes first (bar_source.read_candles ``lease``) when no pass target holds its
        contract: the signal router's premium, the option lane's open-alert cap, idea bar views, the watch chart. Same
        conditions as the pick leases (ideas.option_bars_lease and option_bars_lease_picks on, at most
        option_bars_pick_lease_max, a live engine, outside a sandbox run). Never raises."""
        limit = getattr(self, "_read_lease_max", 0)
        if (limit <= 0 or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return False
        symbol = (getattr(self, "token_names", None) or {}).get(int(token))
        if not symbol:
            return False
        return await self.stream_leases.lease_read(self.manager.client, int(token), symbol, limit)
