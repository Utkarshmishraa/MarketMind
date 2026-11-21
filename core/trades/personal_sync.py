"""The tracker's positions pass: the Kite reads (positions, GTTs, holdings, the day's and the stored fills) and sync_once.

Moved out of personal_trades.py unchanged (owner 9 Nov 2026, Trades rebuild: no module over ~1,000 lines); PersonalTracker
(trades.personal_trades) is the one class that mixes it in. Read-only towards the broker: nothing here places,
modifies or cancels an order."""
from __future__ import annotations

import asyncio
import copy
import httpx
import json
import shared.session
from datetime import date, datetime, time, timedelta, timezone
from shared.contracts.kite_session import KITE_LOGIN_TAG, PRIMARY_ACCOUNT, UNAVAILABLE_HEADER, account_of_key, key_order
from shared.contracts.session_date import IST
from shared.observability.packed_read import packed_dicts
from shared.observability.service_token import service_headers
from trades import account_reads, delivery, fills_basis, holdings_sale_repair, trade_advice
from trades.personal_config import (
    _local,
    _monotonic,
    _signal_engine_symbol,
    broker_gtt_for,
    carry_still_open,
    collector_resting,
    log,
    market_open,
    POLL_FLOOR_SECONDS,
    position_key,
    positions_signature,
    session_day,
    tracker_schedule,
)
from trades.fills_basis import tag_account
from trades.personal_rules import _iso, _parse, stop_side_problem
from shared.contracts import market_data_client
from shared.contracts.kite_names import index_root
from shared.contracts.numeric import parse_number
from urllib.parse import quote


NO_GTTS = {"status": "UNAVAILABLE", "items": [], "as_of": None}   # an account whose GTTs were not read


class SyncMixin:
    # ── upstream HTTP (local core services only) ──
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self.cfg.http_timeout, transport=self.transport)

    async def _fetch_positions(self, client: httpx.AsyncClient, account: str | None = None) -> dict:
        """One account's positions (GET /kite/positions, the broker's read on that account's own key; the primary's
        without ``?account=``). A failed read raises with ``why``: the plain reason the Trades page shows."""
        _local(self.cfg.server_base)
        params = {"account": account} if account and account != PRIMARY_ACCOUNT else None
        response = await client.get(self.cfg.server_base + "/kite/positions", params=params)
        if response.status_code != 200:
            try:
                detail = response.json().get("detail")
            except (ValueError, AttributeError):
                detail = None
            message = f"MarketMind server positions HTTP {response.status_code}: {detail or 'unavailable'}"
            login = str(response.headers.get(UNAVAILABLE_HEADER) or "").strip().lower() == KITE_LOGIN_TAG
            exc = account_reads.PeerNotReady(message) if response.status_code == 503 and not login \
                else RuntimeError(message)
            exc.why = "not logged in to Kite" if login else f"HTTP {response.status_code}"
            raise exc
        body = response.json()
        if body.get("status") != "AVAILABLE" or not isinstance(body.get("open"), list) \
                or not isinstance(body.get("net"), list):
            exc = RuntimeError("MarketMind server positions body incomplete")
            exc.why = "its answer was incomplete"
            raise exc
        return body

    async def _read_books(self, client: httpx.AsyncClient, now: datetime) -> tuple[dict | None, Exception | None]:
        """T-3844 (17 Nov 2026: with Account A's read failing, the main book B was never read): every registered
        account's positions, each its own read, the book's first (kite_session.key_order). One account's failure leaves
        only THAT account out (``accounts_read``; its stored legs wait, ``_apply``) and the Trades page says it
        (``kite_accounts``); the others are read and applied. (body, None), or (None, the failure) when no account
        was read (the primary's failure, as before T-3844).

        T-3313: every row is stamped with its Zerodha login's one-way mark (``kite_user``) and a further account's rows
        with its ``account_id`` (trades.position_key keeps them apart: the same contract in two accounts is two legs,
        never one mixed leg). The body's own fields (as_of, the book session) are the first read account's."""
        reads, problems, errors = {}, {}, {}
        for account in key_order():
            try:
                reads[account] = await self._fetch_positions(client, account)
            except Exception as exc:  # noqa: BLE001 - this account is not read this pass; the others are
                problems[account], errors[account] = _why(exc), exc
        read = list(reads)
        if len(read) + len(problems) > 1:   # the Trades page says which account was not read this pass
            self.state["kite_accounts"] = {"read": read, "failed": problems, "at": _iso(now)}
        if not read:
            return None, errors.get(PRIMARY_ACCOUNT) or next(iter(errors.values()))
        body = {k: v for k, v in reads[read[0]].items() if k not in ("open", "net", "day")}
        body.update(open=[], net=[], day=[])
        marks = {}
        for account in read:
            marks[account] = reads[account].get("user_mark")
            for name in ("open", "net", "day"):
                for row in reads[account].get(name) or []:
                    if isinstance(row, dict):
                        if account != PRIMARY_ACCOUNT:
                            row["account_id"] = account
                        if marks[account]:
                            row["kite_user"] = marks[account]
                        body[name].append(row)
        body["accounts_read"], body["user_marks"] = read, marks
        return body, None

    async def _underlying(self, client: httpx.AsyncClient, symbol: str | None, now: datetime) -> dict:
        """The underlying's live price: the data collector first, where it answers; T-4014 (live 17 Nov 2026: MIDCPNIFTY
        legs "no underlying price" while the index strip showed NIFTY MID SELECT live; the collector answered HTTP 404,
        "not in its universe"): an index the collector cannot answer is read from market-data's own index list (the
        read the index strip uses; no Kite call here), labelled MARKET_DATA with its own price time and age. A stock
        keeps the collector's answer. Neither: one reason naming both."""
        got = await SyncMixin._collector_underlying(self, client, symbol, now)   # the mixin's own, on any host object
        if got.get("ltp") is not None or not symbol or got.get("reason") == "collector resting":
            return got
        root = index_root(symbol)
        if root is None:
            return got
        spot = await SyncMixin._market_data_index(self, client, root, now)
        if spot.get("ltp") is not None:
            return spot
        return {**got, "reason": f"{got.get('reason')}; {spot.get('reason')}"}

    async def _market_data_index(self, client: httpx.AsyncClient, root: str, now: datetime) -> dict:
        """T-4014: one index's live value from market-data's index list (GET /api/market/indices: ``last`` and its own
        ``timestamp``). The list is read once per pass (``now``) for every leg of that pass; an old or
        missing value is a reason, never a price."""
        def unavailable(reason: str) -> dict:
            return {"ltp": None, "as_of": None, "source": None, "reason": reason, "atr": {}}

        base = market_data_client.base_url()
        kept = getattr(self, "_md_indices", None)
        if kept is not None and kept[0] == now:
            body = kept[1]
        else:
            try:
                _local(base)
                response = await client.get(f"{base}/api/market/indices")
            except (httpx.HTTPError, ValueError) as exc:
                return unavailable(f"market-data index list request failed ({type(exc).__name__})")
            if response.status_code != 200:
                return unavailable(f"market-data index list returned HTTP {response.status_code}")
            try:
                body = response.json()
            except ValueError:
                return unavailable("market-data index list returned invalid JSON")
            if not isinstance(body, dict):
                return unavailable("market-data index list is not an object")
            self._md_indices = (now, body)
        row = next((r for r in body.get("indices") or [] if isinstance(r, dict)
                    and str(r.get("symbol") or "").upper() == root), None)
        if row is None:
            return unavailable(f"market-data index list has no {root}")
        stamp = row.get("timestamp")
        try:
            as_of = _parse(stamp) if isinstance(stamp, str) else None
        except ValueError:
            as_of = None
        if as_of is None:
            return unavailable(f"market-data {root} value has no time")
        age = abs((now - as_of).total_seconds())
        if age > self.cfg.quote_max_age_seconds:
            return unavailable(f"market-data {root} value is stale ({age:.1f}s old)")
        ltp = parse_number(row.get("last"))
        if ltp is None or ltp <= 0:
            return unavailable(f"market-data {root} value is missing or not positive")
        return {"ltp": ltp, "as_of": as_of.isoformat(), "source": "MARKET_DATA", "reason": None, "token": None,
                "price_at": as_of.isoformat(), "age_seconds": round(age, 1), "atr": {}, "close": {}, "bar_at": {}}

    async def _collector_underlying(self, client: httpx.AsyncClient, symbol: str | None, now: datetime) -> dict:
        """Underlying LTP and ATR(14) per timeframe from the signal engine (loopback).

        Unknown or stale quotes carry a reason and no price/as-of/source, so callers cannot mistake an old spot for
        a current one.
        """
        def unavailable(reason: str) -> dict:
            return {"ltp": None, "as_of": None, "source": None, "reason": reason, "atr": {}}

        if not symbol:
            return unavailable("underlying symbol is unavailable")
        # T-3520: the collector rests for the night (shared.collector_state): no request, no failure, a plain reason
        if collector_resting(now, self.cfg, reader="trades.personal_sync"):
            return unavailable("collector resting")
        try:
            _local(self.cfg.signal_engine_base)
            signal_symbol = _signal_engine_symbol(symbol)
            response = await client.get(f"{self.cfg.signal_engine_base}/indicators/{quote(signal_symbol, safe='')}")
        except (httpx.HTTPError, ValueError) as exc:
            return unavailable(f"data collector request failed ({type(exc).__name__})")
        if response.status_code != 200:
            try:
                error = (response.json() or {}).get("error")
            except (ValueError, AttributeError):
                error = None
            why = {"UNKNOWN_SYMBOL": f": {signal_symbol} is not in its universe",
                   "INVALID_SYMBOL": f": it refused the name {signal_symbol}"}.get(error, "")
            return unavailable(f"data collector returned HTTP {response.status_code}{why}")
        try:
            body = response.json()
        except ValueError:
            return unavailable("data collector returned invalid JSON")
        if not isinstance(body, dict):
            return unavailable("data collector response is not an object")
        # T-1319: the price's own tick time when the engine sends it (`as_of` is the response time, so a frozen feed
        # looked fresh: live 22 Oct, NIFTY 22,750.90 after its ticks stopped at 11:21 -> false STOP_HIT on two PEs)
        price_block = body.get("price") if isinstance(body.get("price"), dict) else {}
        stamp = price_block["ltp_at"] if "ltp_at" in price_block else body.get("as_of")
        as_of = _parse(stamp) if isinstance(stamp, str) else None
        if as_of is None:
            return unavailable("data collector quote timestamp is unavailable")
        age = abs((now - as_of).total_seconds())
        if age > self.cfg.quote_max_age_seconds:
            return unavailable(f"data collector quote is stale ({age:.1f}s old)")
        ltp = parse_number((body.get("price") or {}).get("ltp"))
        if ltp is None or ltp <= 0:
            return unavailable("data collector underlying LTP is missing or not positive")
        tfs = body.get("tf") if isinstance(body.get("tf"), dict) else {}
        return {"ltp": ltp, "as_of": body.get("as_of"), "source": "SIGNAL_ENGINE", "reason": None,
                "age_seconds": round(age, 1),
                "token": body.get("instrument_token"),   # T-3194: the underlying's closed bars (the at-the-line fact)
                "price_at": as_of.isoformat(),   # T-2844: the price's own time, re-checked whenever the quote is used
                "atr": {tf: parse_number((v or {}).get("atr14")) for tf, v in tfs.items() if isinstance(v, dict)},
                # T-2005: the last CLOSED bar's close per timeframe (the engine's indicators are closed-bar values)
                "close": {tf: parse_number((v or {}).get("close")) for tf, v in tfs.items() if isinstance(v, dict)},
                # T-2663: that bar's open time when the engine sends it (absent from older engines)
                "bar_at": {tf: v.get("bar_at") for tf, v in tfs.items() if isinstance(v, dict) and v.get("bar_at")}}

    async def _levels(self, client: httpx.AsyncClient, pos: dict, trail_state: dict | None = None,
                      plan_check: bool = False) -> dict:
        _local(self.cfg.orchestrator_base)
        request = {"kind": pos.get("kind"), "tradingsymbol": pos["tradingsymbol"], "underlying": pos.get("underlying"),
                   "side": pos.get("side"), "entry_price": pos.get("anchor_entry"),   # T-2031: this leg's own
                   "quantity": pos.get("quantity"), "lot_size": pos.get("lot_size"), "opened_at": pos.get("opened_at"), "expiry": pos.get("expiry"),
                   "strike": pos.get("strike"), "option_type": pos.get("option_type"),
                   "instrument_token": pos.get("instrument_token"),
                   "position_id": pos.get("id")}   # AT-1: the Orchestrator returns the approved plan for a linked trade
        if trail_state:
            request["trail_state"] = trail_state
        if plan_check:   # T-1338: only "is this leg linked to an idea plan now?" (NO_PLAN when not)
            request["plan_check"] = True
        try:
            response = await client.post(self.cfg.orchestrator_base + "/api/ideas/levels", json=request,
                                         headers=service_headers())   # T-1190
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "UNAVAILABLE", "reasons": [f"ideas service levels unreachable ({type(exc).__name__})"]}
        if not isinstance(body, dict):
            return {"status": "UNAVAILABLE", "reasons": ["invalid levels body"]}
        problem = stop_side_problem(pos.get("side"), request["entry_price"], body.get("stop"))             if body.get("status") == "AVAILABLE" else None
        if problem:   # T-2031: a stop on the wrong side of this leg's entry is never stored, shown or alerted
            return {"status": "UNAVAILABLE", "reasons": [problem],
                    "rejected": {"stop": body.get("stop"), "entry_price": request["entry_price"],
                                 "method": body.get("method")}}
        return body

    # ── one poll ──
    async def _fetch_gtts(self, client, account: str = PRIMARY_ACCOUNT) -> dict:
        """One account's broker GTT snapshot (T-3846: ``?account=`` for a further account, read on its own key)."""
        _local(self.cfg.server_base)
        params = {"account": account} if account != PRIMARY_ACCOUNT else None
        try:
            response = await client.get(self.cfg.server_base + "/kite/gtts", params=params)
            response.raise_for_status()
            body = response.json()
            if isinstance(body, dict) and body.get("status") == "AVAILABLE" and isinstance(body.get("items"), list):
                return body
        except (httpx.HTTPError, ValueError):
            pass
        return dict(NO_GTTS)

    async def sync_once(self, now: datetime | None = None, price_alerts: bool | None = None,
                        reads: frozenset[str] | None = None) -> dict:
        """One REST pass. ``reads`` (T-1556): the account reads due (account_reads.AccountReadSchedule); positions are
        always read; GTTs / fills not due are the last good snapshot. None = every read (today's design)."""
        import time as _time
        reads = account_reads.ALL_READS if reads is None else reads
        self.initialize()
        now = now or datetime.now(timezone.utc)
        if self._started_at is None:
            self._started_at = now   # T-408: the first poll of this process starts the warm-up
        if price_alerts is None:
            price_alerts = market_open(now, self.cfg)[0]
        # Live prices (8 Oct 2026): the Kite positions read, the fills and the budget are fetched OUTSIDE the lock, so
        # a stop/target check on a live tick never waits behind this REST round trip; only the state change is locked.
        # A read that finishes after a newer one was applied is dropped (never applies an older snapshot last).
        self._fetch_seq = seq = getattr(self, "_fetch_seq", 0) + 1
        body = error = fills = None
        async with self._client() as client:
            self._last_positions_read = _time.monotonic()
            body, error = await self._read_books(client, now)   # T-3844: each account on its own read
            self.reads.note_read(account_reads.POSITIONS, error is None)
            # T-3600: the broker is starting (refused, or a not-ready 503 before this process's first good read)
            earlier = getattr(self, "_not_ready_answers", 0)   # not-ready 503s so far (bounds the start-up lane)
            self._not_ready_answers = earlier + isinstance(error, account_reads.PeerNotReady)
            self._last_read_refused = account_reads.peer_starting(error, not self._had_ok, earlier)
            self._note_kite_read(body, error, now)
            if error is None:
                sig = positions_signature(body)
                if self._positions_sig is not None and sig != self._positions_sig and reads != account_reads.ALL_READS:
                    # a fill no order update announced (a missed postback): read everything now and for a burst
                    reads = account_reads.ALL_READS
                    self.reads.note_event(True, "positions changed without an order update")
                self._positions_sig = sig
                read_now = frozenset(body.get("accounts_read") or ())
                # T-3846: each read account's own GTTs, matched to that account's legs only (an A trigger on a
                # contract B also holds is never shown as B's broker stop); last good snapshots kept per account
                kept = dict(self._last_gtts or {})
                if account_reads.GTTS in reads or set(read_now) - set(kept):
                    snapshots = {a: await self._fetch_gtts(client, a) for a in read_now}
                    good = {a: s for a, s in snapshots.items() if s.get("status") == "AVAILABLE"}
                    self.reads.note_read(account_reads.GTTS, len(good) == len(snapshots))
                    self._last_gtts = {**kept, **good}
                else:
                    snapshots = kept
                for row in body.get("open", []):
                    snapshot = snapshots.get(row.get("account_id") or PRIMARY_ACCOUNT) or NO_GTTS
                    row["broker_gtt"] = broker_gtt_for(row, snapshot)
                body["holding_carries"] = await self._holding_carries(client, body)   # T-2389
                # T-2809: the broker session, not the calendar day (T-3485: read on a worker thread)
                journal_day = await asyncio.to_thread(self._journal_day, body, now)
                if account_reads.FILLS in reads or self._last_fills is None or journal_day != self._last_fills_day \
                        or read_now != getattr(self, "_last_fills_read", read_now):   # T-3844: an account came back
                    fills, with_fills = await self._read_fills(client, body, journal_day, now)
                    self.reads.note_read(account_reads.FILLS, fills is not None)
                    self._last_fills, self._last_fills_day = fills, journal_day
                    self._last_fills_accounts, self._last_fills_read = with_fills, read_now
                else:
                    fills = copy.deepcopy(self._last_fills)   # the stored copy never changes with a pass
                _drop_accounts_without_fills(body, getattr(self, "_last_fills_accounts", set(read_now)))
        async with self._lock:
            if seq < getattr(self, "_applied_seq", 0):
                return dict(self.state)
            self._applied_seq = seq
            async with self._client() as client:
                await self._repair_stored_sales(client, now)   # T-2389: a stored, closed CNC "short" (any read)
                if error is not None:  # fail-safe: nothing closes; only the WATCH_LOST fact below
                    exc = error
                    self.state.update(last_sync_at=_iso(now), last_sync_status="DEGRADED", last_error=str(exc)[:300])
                    # T-1467 (live 23 Oct 12:25-12:31 IST: 21 warnings in six minutes while the Docker host stalled):
                    # the first failure warns with what happens next; repeats are counted; the next good read logs
                    # personal_positions_unavailable_recovered with the count and the outage length
                    next_try = (max(self.cfg.poll_seconds, POLL_FLOOR_SECONDS) if price_alerts
                                else self._offhours_wait(now, failures=self._offhours_failures + 1,
                                                         refused=self._refused_failures + 1
                                                         if self._last_read_refused else 0))
                    self._read_incident.failed("", type(exc).__name__, next_try_s=f"{next_try:g}",
                                               kept="last_good_positions")
                    self._missing.clear()   # T-408: missing-position reads are counted afresh after a failed read
                    if self._watch_lost_due(now):
                        await asyncio.to_thread(self._watch_lost, now, exc)   # T-3485
                    await self.deliver_pending()
                    self.changed("sync")
                    return dict(self.state)
                self._had_ok, self._outage = True, None
                self._read_incident.recovered("")
                self.state["watch_lost_suppressed"] = None
                quote_at = _parse(body.get("as_of"))
                self._quote_at = quote_at
                summary = await self._apply(client, body, now, price_alerts, fills, quote_at)
            self.state.update(last_sync_at=_iso(now), last_sync_status="OK", last_error=None,
                              last_ok_sync_at=_iso(now), **summary)   # T-261: age of the last successful read
            if not price_alerts:
                self._keep_day_net(now)   # T-2113: the read after the close keeps the session's closing day net
            await self.deliver_pending()
            self.changed("sync")
            return dict(self.state)

    def _note_kite_read(self, body: dict | None, error: Exception | None, now: datetime) -> None:
        """Owner 8 Nov 2026: the last Kite positions read as the check against Kite compares it (the last good rows,
        when they were read, and the latest failure). Kept in memory only, never stored or logged."""
        if error is None and body is not None:
            # T-3584: + which accounts this read covers (an account not read has no Kite m2m, never 0)
            self.kite_read = {"body": {k: body.get(k) for k in ("net", "as_of", "book_current", "book_session",
                                                                "accounts_read")},
                              "at": _iso(now), "error": None}
        else:
            self.kite_read = {**(self.kite_read or {}), "error": str(error)[:200] if error else "no answer"}

    def changed(self, reason: str) -> None:
        """Owner 8 Nov 2026: tell each listener that what the Trades view shows may have changed (a pass, a tick, a plan)."""
        self._change_seq += 1   # T-3428: an off-market kept positions body is not served past its window any more
        for fn in list(self.on_change):
            try:
                fn(reason)
            except Exception:  # noqa: BLE001 - a listener never stops a pass
                log.warning("trades_view_listener_failed reason=%s", reason, exc_info=True)

    HOLDINGS_RETRY_SECONDS = 60.0   # an unpriced holdings sale re-reads holdings at most this often (a load bound)

    async def _holding_carries(self, client: httpx.AsyncClient, body: dict) -> dict[str, dict]:
        """T-2389: per contract key, the delivery quantity sold from holdings priced at the holding's average
        (delivery.holding_carry). The server's holdings read (GET /zerodha/holdings) is made only when a row sold
        from holdings, and a priced answer is kept for the process (a holding's average does not change with a sale);
        an unpriced one is asked again after HOLDINGS_RETRY_SECONDS.
        T-3847 (17 Nov 2026: Account B's sale from holdings got no carry, only rows without an account were priced,
        against Account A's holdings): every account's row is priced from ITS OWN account's holdings (one read per
        account that sold from holdings, on that account's own key), never another account's."""
        wanted = {position_key(r): r for r in body.get("net") or [] if delivery.sold_from_holdings(r)}
        if not wanted:
            return {}
        cache = self._holding_carry_cache
        clock = self._monotonic()
        out, missing = {}, {}
        for key, row in wanted.items():
            kept = cache.get((key, delivery.sold_from_holdings(row)))
            if kept and (kept[1]["price"] is not None or clock - kept[0] < self.HOLDINGS_RETRY_SECONDS):
                out[key] = kept[1]
            else:
                missing.setdefault(row.get("account_id") or PRIMARY_ACCOUNT, {})[key] = row
        for account, rows in missing.items():
            holdings, error = await self._read_holdings(client, account)
            for key, row in rows.items():
                carry = delivery.holding_carry(row, holdings, error)
                cache[(key, carry["quantity"])] = (clock, carry)
                out[key] = carry
        return out

    async def _read_holdings(self, client: httpx.AsyncClient,
                             account: str | None = None) -> tuple[list[dict] | None, str | None]:
        """(the server's holdings rows, None) or (None, why the read failed): GET /zerodha/holdings, read-only.
        T-3847: ``account`` reads that account's own holdings (``?account=``, on its own key); the primary's without."""
        params = {"account": account} if account and account != PRIMARY_ACCOUNT else None
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + delivery.HOLDINGS_PATH, params=params)
            holdings = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as exc:
            return None, type(exc).__name__
        if not isinstance(holdings, list):
            return None, f"HTTP {response.status_code}"
        return holdings, None

    STORED_SALE_LOOKBACK_DAYS = 10   # calendar days of closed records searched for a stored sale (a load bound)

    async def _repair_stored_sales(self, client: httpx.AsyncClient, now: datetime) -> int:
        """T-2389 follow-up (live 30 Oct 16:13: JPL de2f56b38fe9 stayed a closed CNC "short", review RULES_BROKEN): a
        delivery (CNC) sale from holdings that the Tracker stored as a short AND already closed before T-2389 (the
        in-place conversion in ``_apply`` sees stored OPEN records only) becomes the closed "sold from holdings" leg by
        the same rule (holdings_sale_repair.sale_leg: the record's session fills from the server's store, entry = the
        holding's average from the server's holdings read), in place, audited in ``repair_history``; no alert. Runs at
        every account read, in or out of session, so no manual database command is needed. Idempotent: a converted
        record has its close kind and is never a candidate again; one that cannot be converted (the holding is no
        longer listed after settlement, the fills do not match) is marked ``holdings_sale_repair`` NOT_REPAIRABLE with
        the reason (the manual path, python -m trades.holdings_sale_repair, takes the owner's average). A failed
        read is retried at the next read. Returns the number converted."""
        found = await asyncio.to_thread(self._stored_sale_candidates, now)   # T-3485: off the event loop
        if not found:
            return 0
        converted, read = 0, {}
        for pos in found:
            # T-3847: a stored sale is priced from its own account's holdings and fills (never the primary's for B's)
            account = account_of_key(pos.get("position_key") or "")
            if account not in read:
                read[account] = await self._read_holdings(client, account)
            holdings, error = read[account]
            if error:
                continue
            session = self._session_day(pos)
            row = {"kind": pos.get("kind"), "product": pos.get("product"), "tradingsymbol": pos.get("tradingsymbol"),
                   "exchange": pos.get("exchange"), "overnight_quantity": abs(int(pos.get("quantity") or 0)),
                   "quantity": 0}
            carry = delivery.holding_carry(row, holdings)
            leg, reason = None, carry["reason"]
            if carry["price"] is not None:
                fills = await self._stored_fills(client, session, None if account == PRIMARY_ACCOUNT else account)
                if fills is None:
                    continue   # the store could not be read: asked again at the next read
                if any(f is None for f in fills):
                    reason = f"a stored fill of {session} is unusable"
                else:
                    leg, reason = holdings_sale_repair.sale_leg(
                        pos, fills, {**carry["holding"], "source": "SERVER_HOLDINGS_READ"})
            if leg is None:
                pos["holdings_sale_repair"] = {"at": _iso(now), "status": "NOT_REPAIRABLE", "reason": reason,
                                               "ticket": "T-2389"}
                await asyncio.to_thread(self._save_one, pos, now)
                continue
            await asyncio.to_thread(self._as_holdings_sale, pos, leg, now, "a delivery (CNC) sale from holdings was "
                                    "stored as a short and closed before T-2389")
            converted += 1
        return converted

    def _stored_sale_candidates(self, now: datetime) -> list[dict]:
        """The closed records of the last STORED_SALE_LOOKBACK_DAYS that are a stored delivery "short" not yet repaired
        (read and hydrated on a worker thread, T-3485)."""
        floor = (now.astimezone(IST).date() - timedelta(days=self.STORED_SALE_LOOKBACK_DAYS)).isoformat()
        with self.repo.connect() as conn:
            rows = packed_dicts(conn, "SELECT payload FROM personal_positions WHERE status='CLOSED' AND closed_at >= ?",
                                (floor,))   # T-4303: one step
            return [p for p in trade_advice.hydrate(conn, [json.loads(r["payload"]) for r in rows])
                    if holdings_sale_repair.not_a_stored_sale(p) is None and not p.get("holdings_sale_repair")]

    async def _stored_fills(self, client: httpx.AsyncClient, session: str,
                            account: str | None = None) -> list[dict | None] | None:
        """The server's stored broker fills of ``session`` (read-only GET /kite/trade-journal?session_date=),
        parsed (fills_basis.parse_fill: an unusable fill is None); None when the store could not be read. T-3398: a
        further ``account``'s fills (its own store, ``&account=``) carry its ``account_id``, so they key to its legs."""
        body = await self._stored_journal(client, session, account)
        if body is None:
            return None
        return [tag_account(fills_basis.parse_fill(r), account) for r in body["items"]]

    async def _stored_journal(self, client: httpx.AsyncClient, session: str, account: str | None = None) -> dict | None:
        """The server's stored journal of ``session`` (T-3398: of ``account``, the primary when None); None when the
        store could not be read."""
        params = {"session_date": session}
        if account and account != PRIMARY_ACCOUNT:
            params["account"] = account
        try:
            _local(self.cfg.server_base)
            response = await client.get(self.cfg.server_base + "/kite/trade-journal", params=params)
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None
        # T-2809: only a stored answer is an answer (NOT_CAPTURED_YET after a server restart lists no items, which is
        # "no data yet", never "no fills")
        if not isinstance(body, dict) or not isinstance(body.get("items"), list) \
                or body.get("status") not in ("AVAILABLE", "NO_CAPTURED_HISTORY"):
            return None
        return body

    async def _carried_entries(self, client: httpx.AsyncClient, net: dict, today: str) -> dict[str, dict]:
        """T-2809: per contract Kite carried overnight (not a delivery: T-2389), the carried quantity's own entry fills
        from the server's stored broker fills of the sessions before ``today`` (fills_basis.carried_entries), so a
        carried leg's P&L, charges and risk are fills-based instead of "your Kite average (an estimate)". Kite's GET
        /trades lists only the day's trades (https://kite.trade/docs/connect/v3/orders/, retrieved 2026-11-05); the
        broker service's capture keeps every session's fills, read here through its existing read-only route GET
        /kite/trade-journal?session_date= (``_stored_fills``), session by session backwards (shared.session on the
        Tracker calendar) until the fills prove where the leg started, at most CARRY_REPAIR_MAX_SESSIONS. Earlier
        sessions do not change: the store reads and answers are kept for the read day; an unreadable store is asked
        again at the next read. {key: carried_entries result} (a result without ``lots`` carries the reason)."""
        wanted = {key: int(parse_number(row.get("overnight_quantity")) or 0) for key, row in net.items()
                  if not delivery.is_delivery(row) and int(parse_number(row.get("overnight_quantity")) or 0)}
        if not wanted:
            return {}
        sched = tracker_schedule(self.cfg)
        if sched is None:
            return {}
        found_by = self._carry_cache(today)["found"]
        out = {}
        for key, overnight in wanted.items():
            found = found_by.get((key, overnight))
            if found is None:
                found = await self._entries_from_store(client, key, overnight, today, sched)
                if found is None:
                    continue   # the store could not be read: the estimate stays, asked again at the next read
                found_by[(key, overnight)] = found
            out[key] = found
        return out

    def _carry_cache(self, today: str) -> dict:
        """T-2809: the earlier sessions' stored fills and carried-entry answers of the read day ``today`` (cleared
        when the day changes): an earlier session's fills do not change, so each is read once a day per process."""
        cache = self._carry_entry_cache
        if cache.get("day") != today:
            cache.clear()
            cache.update(day=today, sessions={}, found={})
        return cache

    async def _session_fills(self, client: httpx.AsyncClient, session: str, today: str,
                             account: str | None = None) -> list[dict | None] | None:
        """One earlier session's stored fills of that session (``_stored_fills``), kept for the read day ``today``;
        None (not kept) when the store could not be read. Shared by the carried entries and the carry-in repair.
        T-3398: kept per account (the primary's under the session alone, as before)."""
        store = self._carry_cache(today)["sessions"]
        key = session if not account or account == PRIMARY_ACCOUNT else f"{account}|{session}"
        if key not in store:
            parsed = await self._stored_fills(client, session, account)
            if parsed is None:
                return None
            store[key] = [f for f in parsed if f is None or session_day(_parse(f["at"]), self.cfg) == session]
        return store[key]

    async def _entries_from_store(self, client: httpx.AsyncClient, key: str, overnight: int, today: str,
                                  sched: shared.session.Schedule) -> dict | None:
        sessions: list[tuple[str, list]] = []
        day, found = date.fromisoformat(today), {"reason": "no earlier session"}
        for _ in range(self.CARRY_REPAIR_MAX_SESSIONS):
            day = shared.session.previous_session(day, schedule=sched)
            fills = await self._session_fills(client, day.isoformat(), today)
            if fills is None:
                return None
            sessions.append((day.isoformat(), fills))
            found = fills_basis.carried_entries(sessions, key, overnight)
            if not found.get("more"):
                return found
        return found

    def _from_row(self, row: dict) -> dict:
        quantity = delivery.trade_quantity(row)   # T-2389: a delivery row's holdings part is not a trade
        return {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
                "instrument_token": row.get("instrument_token"), "kind": row.get("kind"),
                "underlying": row.get("underlying"), "expiry": row.get("expiry"), "strike": row.get("strike"),
                "option_type": row.get("option_type"), "product": row.get("product"), "quantity": quantity,
                "display_name": row.get("display_name"), "broker_gtt": row.get("broker_gtt"),
                "lot_size": row.get("lot_size"), "lots": row.get("lots"), "avg_price": parse_number(row.get("average_price")),
                "avg_basis": "KITE_NET_AVERAGE", "ltp": parse_number(row.get("last_price")),
                # T-2844: Kite's previous-session close; a REST last_price equal to it is no trade of today yet
                "close_price": parse_number(row.get("close_price")),
                **({"kite_user": row["kite_user"]} if row.get("kite_user") else {}),   # T-3313: whose login
                **({"account_id": row["account_id"]} if row.get("account_id") else {}),
                "side": "BUY" if (quantity or 0) > 0 else "SELL"}

    # ── fills basis (T-253): legs, averages and P&L come from fills, never from Kite's day-average price ──
    def _journal_day(self, body: dict, now: datetime) -> str:
        """T-2809: the broker session whose fills the positions read ``body`` describes, asked of the trade journal.
        The journal read without a date is the server's CALENDAR day, so after midnight IST it was the new day's empty
        journal while Kite still lists the previous session's book (Kite's docs give no reset time; observed ~06:00-
        08:00 IST). The same rule as ``_read_day`` with no fills: the session ``now`` belongs to (shared.session on
        the Tracker calendar: 00:30 / 07:45 IST -> the previous session), moved to the next session once Kite shows an
        open leg of that session as carried overnight (its book was reset)."""
        net = {position_key(r): r for r in body.get("net") or []}
        with self.repo.connect() as conn:
            stored = self._open_rows(conn)
        return self._read_day(None, net, stored, now)

    async def _fetch_fills(self, client: httpx.AsyncClient, session: str, now: datetime,
                           account: str | None = None) -> list[dict] | None:
        """The executed fills of the broker ``session`` (``_journal_day``) from the server's read-only trade journal
        (GET /kite/trade-journal?session_date=). None when unavailable or unusable: the Tracker then keeps Kite's
        position figures and every fills-derived number is unknown (never 0). A session after the server's calendar
        day (Kite's book reset on a weekend morning for the next session) has no fills yet: [] without a call. An
        earlier session the server captured during or after it but holds no fills of (NO_CAPTURED_HISTORY) had none."""
        if session > now.astimezone(IST).date().isoformat():
            return []
        try:
            _local(self.cfg.server_base)
            params = {"session_date": session} if account is None else {"session_date": session, "account": account}
            response = await client.get(self.cfg.server_base + "/kite/trade-journal", params=params)
            if response.status_code != 200:
                return None
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            return None
        captured = _parse(body.get("captured_at")) if isinstance(body.get("captured_at"), str) else None
        empty_ok = (body.get("status") == "NO_CAPTURED_HISTORY" and not body["items"] and captured is not None
                    and session_day(captured, self.cfg) >= session)
        if body.get("status") != "AVAILABLE" and not empty_ok:
            return None
        # T-3313: a further account's fills key to its own legs (fills_basis.contract_key)
        fills = [tag_account(fills_basis.parse_fill(r), account) for r in body["items"]]
        return None if any(f is None for f in fills) else fills

    async def _read_fills(self, client: httpx.AsyncClient, body: dict, session: str,
                          now: datetime) -> tuple[list[dict] | None, set[str]]:
        """(fills, the accounts whose journal was read) for the read accounts of ``body`` (T-3844: the first read
        account leads, the book's when it was read, whichever account that is). The lead's journal not read: no fills
        (None), every account builds on Kite's figures alike and none is dropped. A further account whose journal was
        not read is unknown, never "no fills" (T-3313: _drop_accounts_without_fills leaves it out of the pass)."""
        read = list(body.get("accounts_read") or ())
        own = lambda account: None if account == PRIMARY_ACCOUNT else account   # noqa: E731 - the primary: no param
        fills = await self._fetch_fills(client, session, now, account=own(read[0]))
        if fills is None:
            return None, set(read)
        with_fills = {read[0]}
        for account in read[1:]:
            more = await self._fetch_fills(client, session, now, account=own(account))
            if more is not None:
                fills, _ = fills + more, with_fills.add(account)
        return fills, with_fills

    def _read_day(self, fills: list[dict] | None, net: dict, stored: dict[str, dict], now: datetime) -> str:
        """T-2158: the broker day a positions + fills read describes (the session of its fills, legs and records).

        Kite Connect serves the account as one day's book: GET /trades is "all executed trades for the day", the order
        book "only lives for a day in the system", positions `day` is "a snapshot of the buying and selling activity
        for that particular day" and `overnight_quantity` the "quantity held previously and carried forward over
        night" (https://kite.trade/docs/connect/v3/orders/ and https://kite.trade/docs/connect/v3/portfolio/,
        retrieved 2026-10-29). The docs give NO time at which the day's book resets, so no clock is assumed: between a
        session's close and the reset Kite still serves that session's fills (live 29 Oct 02:56 IST). The day is
        therefore read from the data: the session (shared.session) of the newest fill; with no fills, the session
        ``now`` belongs to (00:20 / 06:30 IST -> the previous session), moved to the next session once Kite shows an
        open leg of that session as carried overnight (its book was reset). Never the calendar date (the old filter
        dropped every fill after midnight IST, so each open leg's P&L was unknown until the next session)."""
        if fills:
            return max(session_day(_parse(f["at"]), self.cfg) for f in fills)
        day = session_day(now, self.cfg)
        # T-2812: a record of ``day`` already marked carried into a LATER session (``_mark_carried_in`` at the first
        # read after the reset) still proves the reset; only a record carried INTO ``day`` itself is not a sign
        # (old: every marked record was skipped, so from the second read after the reset the day fell back to the
        # session that ended and its carried legs lost their entry fills until the open; live 5 Nov 07:45 IST)
        # T-4013 (live 19 Nov: after a same-day re-entry the book day read 20 Nov on 19 Nov and the leg's fills were
        # "unknown" all session): Kite keeps the overnight quantity on the row all day, so a contract carried in, sold
        # flat and bought again that day has a record of ``day`` that is not carried on a row with an overnight
        # quantity too. That proves the reset only while the row still HOLDS the overnight quantity (carry_still_open:
        # nothing of it sold in the row's own book); once the row's sales cover it, it was a carry INTO ``day``
        rolled = any(self._session_day(pos) == day and (net.get(key) or {}).get("overnight_quantity")
                     and ((pos.get("carried_into") or "") > day
                          or (not pos.get("carried") and not pos.get("carried_into") and carry_still_open(net[key])))
                     for key, pos in stored.items())
        if not rolled:
            return day
        sched = tracker_schedule(self.cfg)
        return shared.session.next_session(date.fromisoformat(day), schedule=sched).isoformat() if sched else day

def _drop_accounts_without_fills(body: dict, with_fills: set) -> None:
    """T-3313 review: a further account whose positions were read but whose fills were not is treated as NOT read this
    pass (its stored legs are parked by _apply, never rebuilt without their fills or closed); the lead account (the
    first read, T-3844) stays."""
    read = body.get("accounts_read") or []
    missing = {a for a in read[1:] if a not in with_fills}
    if not missing:
        return
    body["accounts_read"] = [a for a in read if a not in missing]
    for name in ("open", "net", "day"):
        body[name] = [r for r in body.get(name) or [] if not (isinstance(r, dict)
                                                              and (r.get("account_id") or PRIMARY_ACCOUNT) in missing)]


def _why(exc: BaseException) -> str:
    """The plain reason an account's positions were not read (no detail of the broker's, no secret)."""
    why = getattr(exc, "why", None)
    if why:
        return why
    return f"no answer from the broker service ({type(exc).__name__})" if isinstance(exc, httpx.HTTPError) \
        else f"its answer could not be read ({type(exc).__name__})"
