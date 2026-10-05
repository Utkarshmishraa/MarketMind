"""Live idea scanning: official universe, cached daily bars, ranking and intraday idea generation.

Intraday passes re-run the same deterministic simulation used by historical replay over the
session's closed bars so far; stable IDs make repeated passes idempotent.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import httpx

from orchestrator.candles import fetch_zerodha_candles
from orchestrator.ideas import backtest_gate
from orchestrator.ideas.equity import daily_contexts
from orchestrator.ideas.options import Contract, option_bias
from orchestrator.ideas.messages import render_index_levels
from orchestrator.ideas.params import load_params
from orchestrator.ideas.policy import apply_notification_budget, apply_staged_budget, silence_duplicate_options
from orchestrator.ideas.scan import rank_universe
from orchestrator.ideas.staged import (choose_staged_contract, find_breakout_at, find_watch, index_levels,
                                       simulate_staged)
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.simulate import simulate_equity, simulate_options
from orchestrator.ideas.store import IdeaStore

UNIVERSE_SOURCE = "https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
LIVE_SESSIONS = {"OPENING", "ACTIVE", "LATE_SESSION", "CLOSING"}


class RateLimiter:
    def __init__(self, per_second: float) -> None:
        self.interval, self.next_at, self.lock = 1 / per_second, 0.0, asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            now = time.monotonic()
            if now < self.next_at:
                await asyncio.sleep(self.next_at - now)
            self.next_at = max(now, self.next_at) + self.interval


def parse_members(text: str) -> dict[str, dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    members = {r["Symbol"].strip(): {"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(),
                                     "industry": r["Industry"].strip(), "company": r["Company Name"].strip()}
               for r in rows if r.get("Symbol")}
    if len(members) < 500:
        raise ValueError("Official NIFTY Total Market list looks incomplete")
    return members


def to_bars(candles) -> list[Bar]:
    return [Bar(c.open_time.astimezone(IST), c.open, c.high, c.low, c.close, c.volume) for c in candles if c.is_closed]


class IdeasService:
    def __init__(self, settings, manager, watch_market, store: IdeaStore, session_engine=None,
                 ban_list=None) -> None:
        from orchestrator.session import MarketSessionEngine
        self.settings, self.manager, self.watch_market, self.store = settings, manager, watch_market, store
        self.sessions = session_engine or MarketSessionEngine()
        self.ban_list = ban_list  # BanListStore | None; None disables the gate (safe default)
        self.limiter = RateLimiter(2.0)
        self.lock = asyncio.Lock()
        self.members_cache: tuple[float, dict] | None = None
        self.state = {"state": "IDLE", "phase": None, "done": 0, "total": 0, "error": None,
                      "started_at": None, "finished_at": None, "last_intraday_pass": None}

    def params(self) -> dict:
        return load_params()

    def last_completed_session(self, now: datetime | None = None) -> date:
        now_ist = (now or datetime.now(timezone.utc)).astimezone(IST)
        day = now_ist.date()
        if self.sessions.is_market_open_today(day) and now_ist.time() >= datetime.strptime("15:30", "%H:%M").time():
            return day
        day -= timedelta(days=1)
        for _ in range(15):
            if self.sessions.is_market_open_today(day) or not self.sessions.calendar_verified(day):
                if day.weekday() < 5:
                    return day
            day -= timedelta(days=1)
        return day

    async def members(self) -> dict[str, dict]:
        if self.members_cache and time.monotonic() - self.members_cache[0] < 86400:
            return self.members_cache[1]
        try:
            response = await self.manager.client.get(UNIVERSE_SOURCE, timeout=15, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*", "Referer": "https://niftyindices.com/"})
            response.raise_for_status()
            members = parse_members(response.text)
        except (httpx.HTTPError, ValueError, KeyError):
            cached = self.store.latest_scan()
            if cached and cached.get("members"):
                return cached["members"]
            raise
        self.members_cache = (time.monotonic(), members)
        return members

    async def catalogue(self) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        rows = await self.watch_market.catalogue()
        tokens = {r["symbol"]: r["instrument_token"] for r in rows if r["exchange"] == "NSE" and r["segment"] == "NSE"}
        contracts: dict[str, list[Contract]] = defaultdict(list)
        for r in rows:
            if r["exchange"] == "NFO":
                contracts[r["underlying"]].append(Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                                           date.fromisoformat(r["expiry"]), r["strike"],
                                                           r["option_type"], r["lot_size"]))
        return tokens, contracts

    async def _history(self, token: int, interval: str, start: datetime, end: datetime) -> list[Bar]:
        key, access = self.manager.zerodha_credentials()
        await self.limiter.wait()
        candles = await fetch_zerodha_candles(client=self.manager.client, api_base=self.settings.zerodha_api_base_url,
                                              api_key=key, access_token=access, instrument_token=token,
                                              interval=interval, from_dt=start, to_dt=end)
        return to_bars(candles)

    async def refresh_daily(self, symbols: list[str], tokens: dict[str, int], target: date) -> None:
        self.state.update(phase="DAILY_BARS", done=0, total=len(symbols))
        end = datetime.combine(target, datetime.strptime("15:30", "%H:%M").time(), IST)
        for symbol in symbols:
            last = self.store.last_daily_session(symbol)
            if not last or last < target:
                start_day = last + timedelta(days=1) if last else target - timedelta(days=450)
                start = datetime.combine(start_day, datetime.strptime("09:15", "%H:%M").time(), IST)
                bars = await self._history(tokens[symbol], "day", start, end)
                self.store.upsert_daily_bars(symbol, [b for b in bars if b.session <= target])
            self.state["done"] += 1

    async def scan(self) -> dict:
        async with self.lock:
            self.state.update(state="RUNNING", error=None, started_at=datetime.now(timezone.utc).isoformat())
            try:
                params = self.params()
                members = await self.members()
                tokens, contracts = await self.catalogue()
                target = self.last_completed_session()
                symbols = sorted(s for s in members if s in tokens)
                await self.refresh_daily(symbols + ["NIFTY_50"], {**tokens, "NIFTY_50": 256265}, target)
                self.state.update(phase="RANKING")
                contexts = {}
                for symbol in symbols:
                    bars = self.store.daily_bars(symbol)
                    if bars and bars[-1].session == target:
                        contexts[symbol] = daily_contexts(symbol, bars)[-1]
                ranked = await asyncio.to_thread(rank_universe, contexts, members, params,
                                                 lambda s: contracts.get(s, []))
                scan = {"scan_id": uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(),
                        "as_of": target.isoformat(), "mode": "LIVE", "config_version": params["config_version"],
                        "algorithm_version": params["algorithm_version"],
                        "universe": {"name": "NIFTY TOTAL MARKET", "source": UNIVERSE_SOURCE, "members": len(members),
                                     "with_current_bars": len(contexts), "missing_tokens": len(members) - len(symbols)},
                        "members": members, **ranked}
                self.store.save_scan(scan)
                self.state.update(state="IDLE", phase=None, finished_at=datetime.now(timezone.utc).isoformat())
                return scan
            except Exception as exc:
                self.state.update(state="FAILED", phase=None, error=f"{type(exc).__name__}: {exc}"[:300],
                                  finished_at=datetime.now(timezone.utc).isoformat())
                raise

    async def intraday_pass(self, now: datetime | None = None) -> int:
        """One live pass over watchlist stocks and F&O option candidates. Returns new inbox items."""
        now = now or datetime.now(timezone.utc)
        if self.sessions.current_session(now).value not in LIVE_SESSIONS:
            return 0
        scan = self.store.latest_scan()
        if not scan:
            return 0
        params = self.params()
        tokens, contracts = await self.catalogue()
        today = now.astimezone(IST).date()
        start = datetime.combine(today - timedelta(days=21), datetime.strptime("09:15", "%H:%M").time(), IST)
        active = {i["symbol"] for i in self.store.ideas(status="ACTIVE")}
        watch = (set(scan.get("watchlist") or []) | active) & set(tokens)
        collected = []
        for symbol in sorted(watch):
            daily = self.store.daily_bars(symbol)
            intraday = await self._history(tokens[symbol], "15m", start, now)
            sessions = sorted({b.session for b in intraday})[-15:]
            collected += simulate_equity(symbol, daily, intraday, 15, sessions, params)
        active_options = {i["symbol"] for i in self.store.ideas(status="ACTIVE") if i["kind"] == "OPTION"}
        banned = self.ban_list.banned_symbols(today) if self.ban_list else frozenset()
        five_start = datetime.combine(today - timedelta(days=7), datetime.strptime("09:15", "%H:%M").time(), IST)
        for symbol, chain in contracts.items():
            daily = self.store.daily_bars(symbol)
            if symbol not in tokens or not daily:
                continue
            if symbol in banned and symbol not in active_options:
                continue  # F&O ban: skip new ideas; active positions already entered are monitored
            if symbol not in active_options and option_bias(daily_contexts(symbol, daily)[-1]) is None:
                continue
            five = await self._history(tokens[symbol], "5m", five_start, now)
            sessions = sorted({b.session for b in five})[-5:]
            by_symbol = {c.tradingsymbol: c for c in chain}
            option_bars: dict[int, list[Bar]] = {}
            ideas = []
            for _ in range(3):
                notes = []
                ideas = simulate_options(symbol, daily, five, sessions, chain, option_bars, params, notes)
                missing = {by_symbol[n.detail].instrument_token for n in notes
                           if n.code == "OPTION_HISTORY_MISSING" and n.detail in by_symbol} - set(option_bars)
                if not missing:
                    break
                for token in missing:
                    option_bars[token] = await self._history(token, "5m", five_start, now)
            collected += ideas
        if not backtest_gate.enforce_mode():
            # off / shadow (the committed config): exactly the Batch 2 path; save_ideas stores shadow verdicts.
            apply_notification_budget(collected, params)
            collected += await self.staged_pass(now, tokens, contracts, scan)
            silence_duplicate_options(collected)
            # T-225: saving now also reads the backtest gate cache (file + SQLite I/O); keep it off the event loop.
            created = len(await asyncio.to_thread(self.store.save_ideas, collected))
        else:
            # T-225 Batch 3 enforce: gate -> budget (held ideas take no slot) -> duplicate silencing -> save, with
            # the one screen the budget used (design 3.1 order of operations).
            screen = await asyncio.to_thread(self.store.backtest_screen, collected)
            apply_notification_budget(collected, params, screen.held_ideas)
            screens: list = []
            collected += await self.staged_pass(now, tokens, contracts, scan, screens)
            for extra in screens:
                screen = screen.merge(extra)
            silence_duplicate_options(collected, screen.held_ideas)
            created = len(await asyncio.to_thread(self.store.save_ideas, collected, None, screen))
        self.state["last_intraday_pass"] = now.isoformat()
        return created

    async def staged_pass(self, now: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                          scan: dict, screens: list | None = None) -> list:
        """Liquide-style staged alerts on today's closed 1-minute bars (same engine as replay_lab/staged_replay).
        ``screens`` (T-225 enforce only): the backtest gate is screened before the staged budget and the screen is
        appended here for save_ideas; None = the budget exactly as before."""
        params = self.params()
        today = now.astimezone(IST).date()
        session_start = datetime.combine(today, datetime.strptime("09:15", "%H:%M").time(), IST)
        members = scan.get("members") or {}
        sectors = {s: m.get("industry", s) for s, m in members.items()}
        option_cache: dict[int, list[Bar]] = {}

        async def option_minutes(contract: Contract) -> list[Bar]:
            if contract.instrument_token not in option_cache:
                option_cache[contract.instrument_token] = await self._history(contract.instrument_token, "1m",
                                                                              session_start, now)
            return option_cache[contract.instrument_token]

        banned_staged = self.ban_list.banned_symbols(today) if self.ban_list else frozenset()
        ideas = []
        # NIFTY 50 (index) is never in the F&O ban list — only individual stocks are.
        targets = [("NIFTY 50", 256265, "NIFTY")] + [(s, tokens[s], s) for s in sorted(contracts)
                                                       if s in tokens and s in members
                                                       and s not in banned_staged]
        for symbol, token, root in targets:
            daily = self.store.daily_bars("NIFTY_50" if symbol == "NIFTY 50" else symbol)
            if not daily:
                continue
            prev = [c for c in daily_contexts(symbol, daily) if c.session < today]
            if not prev:
                continue
            bars = await self._history(token, "1m", session_start, now)
            if not bars:
                continue
            if symbol == "NIFTY 50":
                await self._post_index_plan(prev[-1], bars, today, params, contracts.get(root, []))
            for side in ("CE", "PE"):
                setup = find_watch(symbol, prev[-1], bars, side, params["staged"])
                signal = None if setup or symbol == "NIFTY 50" else find_breakout_at(prev[-1], bars, side,
                                                                                      params["staged"])
                spot = setup.spot_at_watch if setup else signal[1] if signal else None
                if spot is None:
                    continue
                pick = choose_staged_contract(contracts.get(root, []), spot, side, today, prev[-1].atr,
                                              params["staged"], symbol == "NIFTY 50")
                if pick:
                    await option_minutes(pick)
            ideas += simulate_staged(symbol, prev[-1], bars, contracts.get(root, []),
                                     lambda c: option_cache.get(c.instrument_token, []), params["staged"], now=now)
        if screens is None:
            apply_staged_budget(ideas, params, sectors)
        else:
            screen = await asyncio.to_thread(self.store.backtest_screen, ideas)
            apply_staged_budget(ideas, params, sectors, set(screen.holds))
            screens.append(screen)
        return ideas

    async def _post_index_plan(self, prev, bars: list[Bar], today: date, params: dict,
                               contracts: list[Contract] | None = None) -> None:
        opening = [b for b in bars if b.ts.astimezone(IST).time() < datetime.strptime("09:30", "%H:%M").time()]
        if len(opening) < 15:
            return
        plan = index_levels("NIFTY", prev, opening, params["staged"], contracts, today)
        at = datetime.combine(today, datetime.strptime("09:30", "%H:%M").time(), IST)
        event_id = f"INDEX_PLAN:NIFTY:{today}"
        if backtest_gate.index_plan_policy() is None:   # off / shadow: exactly as before
            self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                    title="INTRADAY LEVELS · NIFTY", message=render_index_levels(plan, at),
                                    payload={**plan, "session": today.isoformat()}, symbol="NIFTY",
                                    event_at=at.isoformat())
            return
        # T-225 Batch 3 enforce, backtest_gate.index_plan: info_only (D4): the plan stays category INDEX_PLAN but is
        # INFO_ONLY (never pending, not approvable). A plan already recorded today (e.g. before a mode switch) is
        # left as it is rather than re-accepted with different content.
        if self.store.inbox.get(event_id) is not None:
            return
        self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                title="INTRADAY LEVELS · NIFTY (information only)",
                                message=render_index_levels(plan, at),
                                payload={**plan, "session": today.isoformat(), "approval": "INFO_ONLY",
                                         "backtest_gate": backtest_gate.index_plan_marker()},
                                symbol="NIFTY", event_at=at.isoformat(), status="INFO_ONLY")

    async def worker(self) -> None:
        """Daily scan after the close (or when stale) and intraday passes every five minutes."""
        while True:
            key, access = self.manager.zerodha_credentials()
            if not key or not access:
                self.state.update(error="Kite credentials unavailable; idea scanning paused")
                await asyncio.sleep(300)
                continue
            try:
                latest = self.store.latest_scan()
                if not latest or latest.get("as_of") != self.last_completed_session().isoformat():
                    await self.scan()
                await self.intraday_pass()
            except Exception as exc:
                self.state.update(error=f"{type(exc).__name__}: {exc}"[:300])
            await asyncio.sleep(300)


def idea_segment(idea: dict) -> str:
    """Cash-equity ideas are STOCK; every option idea (stock or index option) is F&O."""
    return "FNO" if idea.get("kind") == "OPTION" else "STOCK"


def top_view(scan: dict | None, live_ideas: list[dict], top_n: int) -> dict:
    """Today's triggered live ideas plus approaching setups; triggered first, then by score.

    `stocks` (Buy / Sell) holds cash-equity ideas and approaching scan setups; `fno` (Calls / Puts) holds
    triggered option ideas. `buy` / `sell` keep the older merged lists for existing consumers.
    """
    if not scan:
        return {"buy": [], "sell": [], "stocks": {"buy": [], "sell": []}, "fno": {"calls": [], "puts": []},
                "as_of": None}
    # T-049: F&O ideas are always long positions (buy CE or buy PE).
    # CE = bullish direction (shown as BUY); PE = bearish direction (shown as SELL).
    # Neither is an option-selling trade. The labels BUY/SELL describe market direction, not position type.
    _LIVE_OR_EXIT = {"ACTIVE", "TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "STOP_HIT", "TIME_EXIT", "CLOSED"}
    triggered: dict[str, list[dict]] = {"BUY": [], "SELL": []}
    for idea in live_ideas:
        # T-031: include ideas from a prior session that have a lifecycle event today
        if idea["opened_session"] != scan["as_of"] and idea["status"] not in _LIVE_OR_EXIT:
            continue
        # T-049: F&O enforcement — only long CE (bullish) or long PE (bearish) ever enter this list
        if idea["kind"] == "OPTION":
            option_type = (idea.get("contract") or {}).get("option_type", "")
            if option_type not in {"CE", "PE"}:
                continue  # not a recognised long option type; skip
        last = idea["events"][-1] if idea.get("events") else None
        side = "BUY" if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "CE" else idea["side"]
        if idea["kind"] == "OPTION" and (idea.get("contract") or {}).get("option_type") == "PE":
            side = "SELL"
        status_label = "TRIGGERED" if idea["status"] == "ACTIVE" else (last or {}).get("type")
        triggered[side].append({"symbol": idea["symbol"], "side": side, "family": idea["family"],
                                "status": status_label,
                                "score": idea.get("score"), "entry": idea["entry"], "stop": idea["stop"],
                                "targets": idea["targets"], "contract_to_watch": idea.get("contract"),
                                "horizon": idea["horizon"], "idea_id": idea["idea_id"], "reasons": idea["reasons"],
                                "entry_at": idea["entry_at"], "segment": idea_segment(idea),
                                "long_option": idea["kind"] == "OPTION"})
    out: dict = {"as_of": scan["as_of"], "stocks": {}, "fno": {}}
    for side in ("BUY", "SELL"):
        scanned = [dict(row, segment="STOCK") for row in scan[side.lower()]]
        symbols = {t["symbol"] for t in triggered[side]}
        out[side.lower()] = (triggered[side] + [r for r in scanned if r["symbol"] not in symbols])[:top_n]
        stocks = [t for t in triggered[side] if t["segment"] == "STOCK"]
        held = {t["symbol"] for t in stocks}
        out["stocks"][side.lower()] = (stocks + [r for r in scanned if r["symbol"] not in held])[:top_n]
        out["fno"]["calls" if side == "BUY" else "puts"] = [t for t in triggered[side] if t["segment"] == "FNO"][:top_n]
    return out
