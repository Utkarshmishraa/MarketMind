"""The market mood service: gathers each part's data from its one owner, composes the label, serves it.

Reads (over HTTP from their owners, never their stores), each with a short upstream deadline (UPSTREAM_S):
  market-data   the option chain of an index from ideas.market_context's own cached read (shared_context + kept_chain:
                no second option-context request; an index the context does not warm is read once per fixed read point), the index list with India VIX and the GIFT NIFTY estimate (the one
                MarketClient read), quotes of the breadth names ONLY at the fixed read points (record.read_points; the
                part says "read at HH:MM"), quotes of the asked F&O stocks (per symbol, cached), the stored ATM IV per
                session (once per index per day)
  ai            the stored news (GET /v1/news, main subject in ``symbols``), the watch names (GET /v1/news/briefings/watch:
                holdings and today's ideas, read server-side, never in the browser's query) and their extractions
  ideas' own    the stored day bars and the mood record: every SQLite read and write runs in a worker thread
                (asyncio.to_thread), never on the event loop the alert workers share
  broker        an index's member list (GET /kite/dashboard/members, the one owner of index member lists: broker
                dashboard_market.members), once a day per index; an index with no verified list has no breadth
                count and says so (never the whole market's count under its name)
Time: in session a mood is cached ``serve.cache_seconds``; off-market the last read is served labelled "as of the close"
(ideas.market_context.in_session / closed_market_since) and kept ``serve.closed_cache_seconds``. T-3834: every part
carries the ONE time its data was read (``as_of`` = ``read_at``, "read at HH:MM") and whether it is ``stale`` against its
own refresh (config freshness, read points from shared.session); the mood carries its oldest part's time and is never
called live. Every failure is a missing part with its reason, never an error. INFORMATION ONLY: no alert, idea, gate or
size reads this.

Routes (owner only: front-door-routes.json private): GET /api/ideas/mood?symbol= · /api/ideas/mood/indices ·
/api/ideas/mood/stocks?symbols=A,B (F&O stocks only) · /api/ideas/mood/insights (the News › Insights page model)
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta
from typing import Any, Callable

from fastapi import APIRouter, Query

import shared.session
from ideas import clock as clk
from ideas.clock import IST
from ideas.mood import compose as comp
from ideas.mood import config as mood_config
from ideas.mood import parts as P
from ideas.mood import record as rec

_log = logging.getLogger(__name__)
CALLER = "ideas-mood"
UPSTREAM_S = 3.0   # technical: one upstream read's deadline (a slow source is a missing part, never a slow page)
AI_RETRY_S = 15.0  # technical: a failed ai read keeps its last good answer and is asked again after this long
STOCK_CACHE_MAX = 400   # technical: kept stock moods (oldest dropped first)
WAITED_LOG_S = 0.5   # technical: a read of the every-index list that waited this long for its build is logged with its reason
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
SOURCE_DOWN = ("INSIGHT_UNREACHABLE", "KITE_SESSION_EXPIRED")   # ideas.market_context: the source did not answer
STOCK_POSITIONING_GAP = "option chains are recorded for the indices only (no stock chain is stored)"


def stock_not_applicable() -> list[dict]:
    """The two parts that never apply to a stock, said once per stocks read. T-4155 (live 19 Nov 2026: a stock read was
    4.5 KB per stock every minute): the same 400 bytes rode in every stock's mood and no page read them there."""
    return [P.missing("positioning", STOCK_POSITIONING_GAP), P.missing("cues", "the overnight cue is read for the indices")]
CONFIG_OFF = {"label": comp.NO_DATA, "available": False, "information_only": True,
              "reason": "the market mood is off: its settings could not be read"}


def index_roots() -> list[str]:
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return list(INDEX_SPOT_NAMES)


def is_index(symbol: str) -> bool:
    return symbol in index_roots()


def as_of_label(as_of: datetime | None, now: datetime, schedule=None, stale: bool = False) -> dict:
    """In session: 'Read at HH:MM' (the oldest part's time; ', stale' once a part is older than its own refresh; never
    'Live', T-3834). Off-market: 'As of the close, <day>' naming the SESSION whose close the data is (the close that
    began the quiet spell, ideas.market_context.closed_market_since; before the open that is the previous session, never
    the read's own date). No time at all: 'No read yet'."""
    from ideas import market_context as mc
    if as_of is None:
        closed = not mc.in_session(now, schedule)
        return {"market_closed": closed, "as_of_label": "No read yet"}
    since = mc.closed_market_since(as_of, now, schedule)
    if since is not None:
        return {"market_closed": True, "as_of_label": f"As of the close, {since.astimezone(IST):%a %d %b}"}
    if not mc.in_session(now, schedule):
        return {"market_closed": True, "as_of_label": f"Last read {as_of.astimezone(IST):%a %d %b %H:%M}"}
    return {"market_closed": False, "as_of_label": f"Read at {as_of.astimezone(IST):%H:%M}" + (", stale" if stale else "")}


MINUTE, POINTS = "each minute", "at the fixed read times"   # a part's refresh (T-3834)
ONCE = "once, before the open"   # T-4163: today's overnight estimate, kept from its last pre-open read


def part_read_label(at: datetime, now: datetime, schedule=None) -> str:
    """'read at HH:MM' in session (with the day when it is not today); off-market a read of the last session's data
    says 'as of the close'."""
    from ideas import market_context as mc
    ist = at.astimezone(IST)
    if not mc.in_session(now, schedule) and mc.closed_market_since(at, now, schedule) is not None:
        return "as of the close"
    return f"read at {ist:%H:%M}" + ("" if ist.date() == now.astimezone(IST).date() else f", {ist:%a %d %b}")


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=IST)


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at else None


async def _within(awaitable, seconds: float = UPSTREAM_S):
    try:
        return await asyncio.wait_for(awaitable, seconds)
    except Exception:  # noqa: BLE001 - a slow or failed source is a missing part
        return None


class Inputs:
    """The data reads, one method each (tests replace them with fixtures). Async reads are network only; the sync ones
    (stores, files) are called by the service from a worker thread."""

    def __init__(self, market=None, idea_store=None, client_factory: Callable | None = None):
        self.market = market
        self.store = idea_store
        self._factory = client_factory

    def _client(self, timeout: float):
        from ideas.loopback_url import caller_headers, service_client
        return self._factory(timeout) if self._factory else service_client(timeout, headers=caller_headers(CALLER))

    async def option_context(self, root: str, fresh: bool = False) -> tuple[dict | None, dict | None]:
        """(the condensed context, its served chain) from ideas.market_context's one cache: a warm answer at once, a
        cold one within UPSTREAM_S (the read goes on in the background and fills the shared cache). ``fresh``: a read
        made once per read point waits for a current answer instead of taking the process's last one at once (T-3834:
        the 10:15 read of MIDCPNIFTY was handed the 09:30 answer and kept it until the next point)."""
        from ideas import market_context as mc
        svc = mc.shared_context()
        ctx = await _within(asyncio.shield(svc.get(root, wait=fresh or not svc.answered(root))))
        return (ctx if isinstance(ctx, dict) else None), mc.kept_chain(root)

    async def indices(self) -> dict | None:
        if self.market is None:
            return None
        return await _within(self.market.fetch_kite_indices())

    async def quotes(self, symbols: list[str]) -> list[dict]:
        from ideas.candles import fetch_zerodha_batch_quotes

        async def read():
            async with self._client(UPSTREAM_S) as client:
                return await fetch_zerodha_batch_quotes(client, "", "", "", [f"NSE:{s}" for s in symbols])
        return await _within(read(), UPSTREAM_S * 3) or []   # up to a few 50-name calls

    async def atm_iv_history(self, root: str, before: str) -> list[float]:
        from shared.contracts import market_data_client

        async def read():
            async with self._client(UPSTREAM_S) as client:
                return list(await market_data_client.atm_iv_history(client, root, before))
        return await _within(read()) or []

    @staticmethod
    def _ai() -> tuple[str, str | None]:
        from shared.contracts.ai_client import client_token
        return os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), client_token()

    async def _ai_get(self, path: str, params: dict) -> Any:
        base, token = self._ai()
        if not token:
            return None

        async def read():
            async with self._client(UPSTREAM_S) as client:
                r = await client.get(f"{base}{path}", params=params, headers={"Authorization": f"Bearer {token}"})
            return r.json() if r.status_code == 200 else None
        return await _within(read())

    async def news_items(self, window_hours: int, pages: int, limit: int) -> list[dict] | None:
        items: list[dict] = []
        for page in range(int(pages)):
            body = await self._ai_get("/v1/news", {"window_hours": window_hours, "limit": limit, "offset": page * limit})
            if not isinstance(body, dict):
                return items or None
            items.extend(i for i in body.get("items") or [] if isinstance(i, dict))
            if not (body.get("page") or {}).get("hasMore"):
                break
        return items

    async def drishti_reads(self, symbols: list[str], days: int, aggregate: bool) -> dict | None:
        """T-4119: the AI service's stored Drishti sentiment reads (0 credits) of ``symbols``; None when it does not answer."""
        body = await self._ai_get("/v1/news/drishti/reads", {"symbols": ",".join(symbols), "days": days,
                                                              "aggregate": "true" if aggregate else "false"})
        return body if isinstance(body, dict) and isinstance(body.get("names"), dict) else None

    async def watch_names(self) -> list[str] | None:
        body = await self._ai_get("/v1/news/briefings/watch", {})
        return [str(s).upper() for s in body.get("symbols") or []] if isinstance(body, dict) else None

    async def extractions(self, symbol: str, since: str) -> list[dict] | None:
        body = await self._ai_get("/v1/news/extractions", {"symbol": symbol, "since": since, "limit": 10})
        return body.get("items") if isinstance(body, dict) else None

    def daily_closes(self, key: str) -> list[tuple[str, float]]:
        if self.store is None:
            return []
        try:
            return [(b.session.isoformat() if hasattr(b.session, "isoformat") else str(b.session), float(b.close))
                    for b in self.store.daily_bars(key) if P.real(getattr(b, "close", None))]
        except Exception:  # noqa: BLE001
            return []

    def daily_bars(self, key: str) -> list:
        if self.store is None:
            return []
        try:
            return list(self.store.daily_bars(key))
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def fno_names() -> list[str]:
        from ideas.tomorrow_watchlist import fno_names
        return sorted(fno_names() or [])

    async def index_members(self, root: str) -> dict | None:
        """The index's member list from its one owner (the broker's member lists, GET /kite/dashboard/members):
        {status: AVAILABLE, members: [{symbol, ...}], quality, list_owner, price_exchange} or {status: UNSUPPORTED} (no
        list for this index); None when the broker did not answer."""
        from ideas.server_address import broker_base_url
        from shared.contracts.kite_names import index_spot_name

        async def read():
            async with self._client(UPSTREAM_S) as client:
                r = await client.get(f"{broker_base_url()}/kite/dashboard/members", params={"symbol": index_spot_name(root)})
            return r.json() if r.status_code == 200 else None
        body = await _within(read())
        return body if isinstance(body, dict) else None


class MoodService:
    BREADTH_REREADS = 3   # T-4222 technical: a breadth read that left members unquoted is repeated this often a read point

    def __init__(self, inputs: Inputs, cfg: dict | None = None, store: rec.MoodStore | None = None,
                 history: rec.MoodStore | None = None, schedule=None):
        self.inputs = inputs
        self.cfg = cfg or mood_config.load()
        self.store = store or rec.MoodStore()
        self.history = history or rec.MoodStore(rec.history_path(), read_only=True)
        self.schedule = schedule
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._stocks: dict[str, tuple[float, dict, tuple]] = {}   # symbol -> (kept at, mood, (IST day, in session))
        self._stocks_due: set[str] = set()                    # T-3835: served past their window, rebuilt behind the read
        self._stocks_refresh: asyncio.Future | None = None
        self._breadth_reads: dict[str, tuple[datetime, list[dict], int]] = {}   # key -> (when the quotes were read, quotes, re-reads made)
        self._chain_reads: dict[str, tuple] = {}   # non-warmed index -> (read point, context, chain, final)
        self._fetched: dict[str, datetime] = {}    # cache key -> when its value was read (a part's own time)
        self._members: dict[str, tuple] = {}       # index -> (day, member list body) / (day, point, None) after a failure
        self._gift_kept: tuple[str, dict, str] | None = None   # T-4163: (IST day, today's pre-open estimate, its read time)
        # T-4029: the every-index list (GET /mood/indices) is served from its last build while one build replaces it
        # behind the read, as long as that build still says what a compose of its parts would say now (_still_current)
        from ideas.read_flights import KeptAnswers
        self._index_list = KeptAnswers(clk.monotonic, self._ttl, self._index_list_stale_seconds, max_queries=1,
                                       on_error=lambda exc: _log.warning("mood_indices_rebuild_failed error=%s",
                                                                         type(exc).__name__))

    def _sched(self):
        return self.schedule or shared.session.load()

    def _ttl(self) -> float:
        from ideas import market_context as mc
        ttl = float(self.cfg["serve"]["cache_seconds"])
        return ttl if mc.in_session(clk.now(), self._sched()) else float(self.cfg["serve"].get("closed_cache_seconds", ttl))

    async def _cached(self, key: str, make, keep: bool = False):
        """One read per ttl. `keep`: a read that fails (None) leaves the last good answer in place (its read time stays
        the time it was really read) and is asked again after AI_RETRY_S, so a slow source never empties what a page
        shows between two good reads (News > Insights flickered between a full and a bare page, 19 Nov 2026)."""
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._cache.get(key)
            if hit and clk.monotonic() - hit[0] < self._ttl():
                return hit[1]
            value = await make()
            if keep and value is None and hit and hit[1] is not None:
                self._cache[key] = (clk.monotonic() - max(0.0, self._ttl() - AI_RETRY_S), hit[1])
                return hit[1]
            self._cache[key] = (clk.monotonic(), value)
            self._fetched[key] = clk.now()
            return value

    def _read_time(self, key: str) -> str | None:
        at = self._fetched.get(key)
        return at.isoformat() if at else None

    async def _indices(self) -> dict:
        return await self._cached("indices", self.inputs.indices) or {}

    async def _news(self) -> list[dict] | None:
        n = self.cfg["news"]
        return await self._cached("news", lambda: self.inputs.news_items(int(n["window_hours"]), int(n.get("pages", 3)),
                                                                         int(n["page_limit"])), keep=True)

    async def _drishti(self, key: str, names: list[str], aggregate: bool) -> dict | None:
        """T-4119: the provider's sentiment reads of ``names`` (an index's members together, or each stock), kept like any
        other input; None when there is nothing to ask or the AI service did not answer (the part says so)."""
        if not names:
            return None

        async def read():
            try:
                return await self.inputs.drishti_reads(names, int(self.cfg["sentiment"]["window_days"]), aggregate)
            except Exception:  # noqa: BLE001 - the mood goes on without the part
                _log.warning("mood_sentiment_read_failed", exc_info=True)
                return None
        return await self._cached(f"drishti:{key}", read)

    async def _iv_history(self, root: str, day: str) -> list[float]:
        for key in [k for k in self._cache if k.startswith(f"iv:{root}:") and not k.endswith(day)]:
            self._cache.pop(key, None)   # one kept day per index
            self._locks.pop(key, None)
        return await self._cached(f"iv:{root}:{day}", lambda: self.inputs.atm_iv_history(root, day)) or []

    # ── breadth: read at the fixed read points only ─────────────────────────────────────────────────────────────────
    def breadth_point(self, now: datetime) -> tuple[str, str] | None:
        """(day, point label) of the breadth read this moment uses: the newest read point passed today; off-market with
        none passed today, one read of the last close ('close'); None in session before the first point."""
        from ideas import market_context as mc
        sched = self._sched()
        day = now.astimezone(IST).date()
        if sched.is_trading_day(day) is not True:   # a holiday, a weekend or an unverified day: the last close
            return day.isoformat(), "close"
        passed = [label for label, at in mood_config.read_points(self.cfg, day, sched) if at <= now]
        if passed:
            return day.isoformat(), passed[-1]
        return None if mc.in_session(now, sched) else (day.isoformat(), "close")

    def _point_at(self, now: datetime) -> datetime | None:
        """The instant of the newest read point passed today (None before the first one or on a non-trading day)."""
        sched = self._sched()
        day = now.astimezone(IST).date()
        if sched.is_trading_day(day) is not True:
            return None
        passed = [at for _, at in mood_config.read_points(self.cfg, day, sched) if at <= now]
        return passed[-1] if passed else None

    async def _member_list(self, root: str, now: datetime) -> dict | None:
        """The index's member list body (broker), read once a day; a failed read is tried again at the next read point."""
        day = now.astimezone(IST).date().isoformat()
        point = self.breadth_point(now)
        kept = self._members.get(root)
        if kept and kept[0] == day and (kept[-1] is not None or kept[1] == point):
            return kept[-1]
        body = await self.inputs.index_members(root)
        self._members[root] = (day, body) if body is not None else (day, point, None)
        return body

    async def _breadth_basis(self, root: str | None, now: datetime) -> tuple[list[str], str, str, str | None]:
        """(names, scope words, cache key, why there is no count) of a breadth read. An index is counted over its OWN
        companies only (the broker's list of that index: NSE's daily file, or the dated hand-read list of a BSE index,
        priced on NSE and said so). T-3748 / T-4010 (live 19 Nov 2026: Midcap NIFTY, SENSEX, BANKEX, NIFTY FPI 150 and
        SENSEX 50 all said '45 up, 172 down of 218', the whole F&O market's count under each index's name): an index
        whose list is missing or unread has NO breadth count and says why; the market's count is never put in its
        place. A stock's backdrop (``root`` None) is the whole F&O market, named as that."""
        from shared.contracts.kite_names import INDEX_LABELS
        if root:
            label = INDEX_LABELS.get(root, root)
            body = await self._member_list(root, now)
            names = [str(m.get("symbol")).upper() for m in (body or {}).get("members") or []
                     if isinstance(m, dict) and m.get("symbol")]
            if body and body.get("status") == "AVAILABLE" and names:
                owner, priced = str(body.get("list_owner") or "NSE"), str(body.get("price_exchange") or "NSE")
                stale = "" if body.get("quality") != "STALE" else f", {body.get('stale_words') or 'list older than its daily refresh'}"
                prices = "" if priced == owner else f", {priced} prices"
                return names, f"{label} members ({owner} list{prices}{stale})", root, None
            lacking = (f"no verified company list for {label}" if (body or {}).get("status") == "UNSUPPORTED"
                       else f"the company list of {label} could not be read")
            # the scope is what the page says after "Breadth:" (web mood-model moodScope): never a list that was not counted
            return [], f"not counted ({lacking})", root, f"{lacking}, so its breadth is not counted"
        return await asyncio.to_thread(self.inputs.fno_names), "whole F&O market", "fno", None

    async def _breadth(self, root: str | None, index_change_pct: Any, now: datetime) -> dict:
        names, scope, basis_key, no_list = await self._breadth_basis(root, now)
        if no_list:
            return {**P.missing("breadth", no_list, source=scope), "refresh": POINTS, "scope": scope}
        point = self.breadth_point(now)
        if point is None:
            first = mood_config.read_points(self.cfg, now.astimezone(IST).date(), self._sched())
            out = P.missing("breadth", f"breadth is read at the fixed read times, the first at {first[0][0]}"
                            if first else "breadth is read at the fixed read times", source=scope)
            return {**out, "refresh": POINTS, "scope": scope}
        key = f"breadth:{basis_key}:{point[0]}:{point[1]}"
        # T-4222 (live 19 Nov 2026: Midcap NIFTY counted '13 up, 1 down of 14' of its 25 members while Home counted 22 up, 3
        # down of 25): market-data answers a name its stream and REST cache do not hold yet as ``pending`` and the read
        # kept that partial answer for the whole read point. A read that left some of the list unquoted is repeated
        # (at most BREADTH_REREADS times a point, on the next builds) and says how many members it did not quote.
        def short(kept) -> bool:
            have = {str(q.get("symbol")) for q in kept[1] if isinstance(q, dict)}
            return kept[2] < self.BREADTH_REREADS and any(n not in have for n in names)
        kept = self._breadth_reads.get(key)
        if kept is None or short(kept):
            async with self._locks.setdefault(key, asyncio.Lock()):
                kept = self._breadth_reads.get(key)
                if kept is None or short(kept):
                    quotes = await self.inputs.quotes(names) if names else []
                    for old in [k for k in self._breadth_reads if k != key and k.split(":")[1] == basis_key]:
                        del self._breadth_reads[old]   # one kept read per basis
                        self._locks.pop(old, None)
                    self._breadth_reads[key] = (clk.now(), quotes, kept[2] + 1 if kept else 0)
        read_at, quotes, _tries = self._breadth_reads[key]
        part = P.breadth(quotes, self.cfg, basis=scope, index_change_pct=index_change_pct, as_of=read_at.isoformat(),
                         listed=len(names))
        part["reason"] = f"{scope}: {part['reason']}"
        part.update(refresh=POINTS, scope=scope)
        return part

    # ── records (sync: called in a worker thread) ─────────────────────────────────────────────────────────────────
    def _record_lines(self, symbol: str, mood: dict, point: str) -> dict:
        try:
            live = self.store.reads(symbol)
        except Exception:  # noqa: BLE001
            live = []
        try:
            rebuilt = self.history.reads(symbol)
        except Exception:  # noqa: BLE001 - no history file yet, or not readable here
            rebuilt = []
        rc = self.cfg["record"]
        from shared.contracts.kite_names import INDEX_LABELS
        shown = INDEX_LABELS.get(symbol, symbol)   # T-4055 (live 19 Nov 2026: "NIFTYNXT50 closed higher on 0 of 2"): an index by its plain name
        # T-3834: rows are counted by the word of their raw score under today's cut-offs (old labels are re-read)
        label_rate = rec.base_rate(live, symbol=shown, label=mood.get("label_word") or mood["label"], point=point,
                                   min_sessions=rc["min_sessions"],
                                   word_of=lambda r: comp.word_for(r.get("score"), r.get("label"), self.cfg))
        merged = rec.merge_reads(live, rebuilt)
        per_part = {}
        for p in mood["parts"]:
            if p.get("reading") is not None:
                per_part[p["key"]] = rec.part_rate(merged, symbol=shown, key=p["key"], reading=p["reading"], point=point,
                                                   min_sessions=rc["min_sessions"], name=p["name"])
        table = rec.record_table(live, symbol=shown, point=point, min_sessions=rc["min_sessions"],
                                 word_of=lambda r: comp.word_for(r.get("score"), r.get("label"), self.cfg))
        return {"label": label_rate, "parts": per_part, "point": point, "table": table}

    def _point_now(self, now: datetime) -> str:
        pts = mood_config.read_points(self.cfg, now.astimezone(IST).date(), self._sched())
        passed = [label for label, at in pts if at <= now]
        return passed[-1] if passed else (pts[0][0] if pts else "close")

    def _mark(self, day: str, root: str, kind: str) -> dict | None:
        try:
            return self.store.mark(day, root, kind)
        except Exception:  # noqa: BLE001
            return None

    def _store_marks(self, day: str, root: str, now: datetime, pos: dict) -> None:
        try:
            for kind in ("open", "last"):
                self.store.put_mark(day, root, kind, now.isoformat(), pos["facts"]["walls"], pos["facts"]["atm_iv"])
        except Exception:  # noqa: BLE001 - a record write never stops a read
            _log.warning("mood_mark_write_failed", exc_info=True)

    def _volatility(self, indices: dict, root: str | None, positioning: dict | None) -> dict:
        from ideas.ideas.vix_context import DAILY_KEY, vix_context
        vix_hist = vix_context(self.inputs.daily_bars(DAILY_KEY), clk.now())
        realised, implied = None, None
        if root:
            from shared.contracts.kite_names import INDEX_DAILY_KEYS
            closes = [c for _, c in self.inputs.daily_closes(INDEX_DAILY_KEYS.get(root, root))]
            closes = closes[-int(self.cfg["volatility"]["history_days"]):]
            realised = P.annualised_realised(closes, self.cfg) if closes else None
            implied = ((positioning or {}).get("facts") or {}).get("atm_iv")
        return P.volatility(indices.get("vix"), self.cfg, vix_history=vix_hist, realised=realised, implied=implied,
                            as_of=self._read_time("indices"), closed_on=self._closed_on("indices"))

    def _closed_on(self, key: str) -> str | None:
        """T-4308: the session day ('Thu') whose close a part's data is, off-market only; None while prices can move."""
        from ideas import market_context as mc
        now, at = clk.now(), self._fetched.get(key)
        if at is None or mc.in_session(now):
            return None
        since = mc.closed_market_since(at, now)
        return f"{since.astimezone(IST):%a}" if since is not None else None

    def _macro_counts(self, items: list[dict] | None) -> dict:
        if items is None:
            return {}
        cats = set(self.cfg["news"]["index_categories"])
        out: dict[str, int] = {}
        for item in items:
            marks = P.story_marks(item)
            if marks.get("category") in cats:
                out[marks["category"]] = out.get(marks["category"], 0) + 1
        return out

    def _news_part(self, items: list[dict] | None, symbol: str, *, index: bool, day: str) -> dict:
        n = self.cfg["news"]
        if items is None:
            return P.news(None, self.cfg, window_hours=int(n["window_hours"]), scope="")
        if index:
            cats = set(n["index_categories"])
            counts = P.news_counts([i for i in items if P.story_marks(i).get("category") in cats])
            scope = "market-wide " + " and ".join(c.lower() for c in sorted(cats)) + " stories"
        else:
            counts = P.news_counts(items, symbol)
            scope = f"stories about {symbol} (mentions left out)"
        effects = {}
        try:
            effects = rec.class_effects(self.store.news_moves(), int(n["effect_min_events"]))
            if counts["by_class"]:
                self.store.put_news(day, symbol, counts["by_class"])
        except Exception:  # noqa: BLE001
            _log.warning("mood_news_record_failed", exc_info=True)
        seen = {k: effects.get(k, {"status": "NOT_ENOUGH_DATA", "events": 0, "min_events": int(n["effect_min_events"])})
                for k in counts["by_class"]}
        return P.news(counts, self.cfg, window_hours=int(n["window_hours"]), scope=scope, effects=seen,
                      as_of=self._read_time("news"))

    # ── time: each part's one read time and whether it is stale (T-3834) ──────────────────────────────────────────
    def _stale(self, at: datetime, refresh: str, now: datetime) -> bool:
        """Older than the part's own refresh. In session: a part read each minute past freshness.minute_part_stale_seconds;
        a part read at the fixed read times when the newest passed read point is more than read_point_grace_seconds
        ahead of its read (before the first point: any read from before today's open). Off-market: a read of the
        session that closed is the close (never stale); anything older is."""
        from ideas import market_context as mc
        sched, f = self._sched(), self.cfg["freshness"]
        if not mc.in_session(now, sched):
            return mc.closed_market_since(at, now, sched) is None
        if refresh == ONCE:   # T-4163: today's pre-open estimate is read once; it is today's until the session ends
            return at.astimezone(IST).date() != now.astimezone(IST).date()
        if refresh == POINTS:
            point = self._point_at(now)
            if point is None:
                opened = shared.session.session_open_at(now.astimezone(IST).date(), "CM_CAS", sched)
                return opened is None or at < opened
            return at < point - timedelta(seconds=float(f["read_point_grace_seconds"]))
        return (now - at).total_seconds() > float(f["minute_part_stale_seconds"])

    def _stamp(self, parts: list[dict], now: datetime) -> list[dict]:
        sched = self._sched()
        for p in parts:
            p.setdefault("refresh", MINUTE)
            at = _parse(p.get("as_of"))
            p["read_at"] = at.isoformat() if at else None
            p["as_of"] = p["read_at"]
            p["read_label"] = part_read_label(at, now, sched) if at else None
            p["stale"] = bool(at) and self._stale(at, p["refresh"], now)
        return parts

    def _refresh_text(self, parts: list[dict], now: datetime) -> str:
        at_points = [p["name"].lower() for p in parts if p.get("refresh") == POINTS]
        if not at_points:
            return "Read again each minute in session."
        pts = [label for label, _ in mood_config.read_points(self.cfg, now.astimezone(IST).date(), self._sched())]
        when = (" at " + ", ".join(pts)) if pts else " at the fixed read times"
        return f"Read again each minute in session; {' and '.join(at_points)}{when}."

    def _finish(self, symbol: str, kind: str, parts: list[dict], spot, now: datetime) -> dict:
        weights = self.cfg["weights"]
        parts = self._stamp([p for p in parts if p["key"] in weights], now)
        mood = {"symbol": symbol, "kind": kind, **comp.compose(parts, self.cfg), "parts": parts, "spot": spot}
        counted = [p for p in parts if p.get("reading") is not None] or parts
        times = [(_parse(p["read_at"]), p) for p in counted if p.get("read_at")]
        oldest = min(times, key=lambda t: t[0]) if times else None
        stale = [p["name"] for p in counted if p.get("stale")]
        mood.update({"as_of": oldest[0].isoformat() if oldest else None, "oldest_part": oldest[1]["name"] if oldest else None,
                     "stale": bool(stale), "stale_parts": stale, "built_at": now.isoformat(),
                     "refresh": self._refresh_text(parts, now),
                     **as_of_label(oldest[0] if oldest else None, now, self._sched(), stale=bool(stale))})
        mood["chip"] = comp.chip_text(mood)
        mood["record"] = self._record_lines(symbol, mood, self._point_now(now))
        if mood["record"]["label"].get("measured"):
            mood["not_this"] = f"{comp.NOT_THIS} Measured against past sessions: see its record."
        return mood

    # ── one index ──────────────────────────────────────────────────────────────────────────────────────────────────
    async def index_mood(self, root: str) -> dict:
        return await self._cached(f"index:{root}", lambda: self._build_index(root))

    async def _option_context(self, root: str, now: datetime) -> tuple[dict | None, dict | None]:
        """The warmed indices (ideas.market_context.warm_symbols: its own one-minute warm-up keeps them) are read through
        the shared context every build. Every other index is read ONCE per fixed read point (breadth_point) and kept
        between them: no market-data or collector read per minute for them (review 17 Nov). Before the first point of
        the session it has no read yet, said so."""
        from ideas import market_context as mc
        if root in mc.warm_symbols():
            return await self.inputs.option_context(root)
        point = self.breadth_point(now)
        if point is None:
            # T-4163 (live 19 Nov 2026 09:25: six indices 'Read at 09:00-09:04, stale'): in session before the first read
            # point, the read kept from before the open (the last close's chain) is not today's read. It was served as
            # this session's positioning, flagged stale, until 09:30; now the index says its chain is read at the fixed
            # times, as it does after a start in session
            return {"symbol": root, "available": False, "reason": "NOT_READ_YET"}, None
        kept = self._chain_reads.get(root)
        if kept is None or kept[0] != point or not kept[3]:
            async with self._locks.setdefault(f"chain:{root}", asyncio.Lock()):
                kept = self._chain_reads.get(root)
                if kept is None or kept[0] != point or not kept[3]:
                    # the point's first read waits for a current answer; a re-read takes the shared cache at once
                    first = kept is None or kept[0] != point
                    ctx, chain = await self.inputs.option_context(root, fresh=first)
                    kept = (point, ctx, chain, self._chain_final(ctx, now))
                    self._chain_reads[root] = kept
        if kept is None:
            return {"symbol": root, "available": False, "reason": "NOT_READ_YET"}, None
        return kept[1], kept[2]

    def _chain_final(self, ctx: Any, now: datetime) -> bool:
        """T-3834 (cause of 'read at 10:15' beside an as_of of 09:30:04): a read point's chain is kept until the next
        point only when it is the point's own read: data from at or after the point (less the grace). An older answer
        (the shared context handed back its last one while refreshing) is shown with its own time and read again on the
        next build (a cache hit by then: the shared context's own refresh fills it). No answer within the deadline is read
        again the same way; an answer that says why there is no chain is final until the next point (never a read per
        minute of an index the context does not warm)."""
        if not isinstance(ctx, dict):
            return False
        if not ctx.get("available"):
            # T-3748 (live 19 Nov 2026 08:05, before the open: option positioning for NIFTY and Bank NIFTY only): a
            # source that did not answer (market-data not up yet after the morning start, Kite logged out) was kept as
            # this point's answer, off-market until the next session's first read point. Only an answer about the index
            # itself is settled; a source that did not answer is asked again on the next build, through the shared
            # context's own cache and its Kite-login pause (no read of its own per minute).
            return ctx.get("reason") not in SOURCE_DOWN
        at, point = _parse(ctx.get("as_of")), self._point_at(now)
        if point is None or at is None:
            return at is not None
        return at >= point - timedelta(seconds=float(self.cfg["freshness"]["read_point_grace_seconds"]))

    async def _build_index(self, root: str) -> dict:
        now = clk.now()
        today = now.astimezone(IST).date()
        (ctx, chain), indices, news_items = await asyncio.gather(self._option_context(root, now), self._indices(),
                                                                 self._news())
        row = next((r for r in indices.get("indices") or [] if isinstance(r, dict) and r.get("symbol") == root), None)
        ivs = await self._iv_history(root, today.isoformat()) if ctx and ctx.get("available") else []
        breadth = await self._breadth(root, (row or {}).get("percent_change"), now)
        members = (await self._breadth_basis(root, now))[0]   # T-4119: the index's own companies, for the sentiment part
        drishti = await self._drishti(f"index:{root}", members, True)
        return await asyncio.to_thread(self._compose_index, root, now, ctx, chain, row, indices, ivs, breadth, news_items,
                                       drishti)

    def _compose_index(self, root, now, ctx, chain, row, indices, ivs, breadth, news_items, drishti=None) -> dict:
        from ideas import market_context as mc
        sched = self._sched()
        today = now.astimezone(IST).date()
        spot = None
        if isinstance(ctx, dict) and ctx.get("available") and isinstance(chain, dict):
            spot = ctx.get("spot")
            prev = shared.session.previous_session(today, schedule=sched)
            opening = self._mark(today.isoformat(), root, "open")
            cfg_bu = {"buildup": {"atm_strikes_each_side": int(self.cfg["positioning"]["buildup_strikes_each_side"])}}
            pos = P.positioning(chain, ctx.get("atm_strike"), self.cfg, pcr_bias=(ctx.get("pcr") or {}).get("bias"),
                                buildup=mc.atm_buildup(chain, ctx.get("atm_strike"), cfg_bu),
                                max_pain=(ctx.get("max_pain") or {}).get("strike"), opening_walls=opening,
                                previous_walls=self._mark(prev.isoformat(), root, "last"), iv_history=ivs,
                                atm_iv_open=(opening or {}).get("atm_iv"), source="recorded option chain (market-data, Kite)",
                                as_of=ctx.get("as_of"), no_direction=ctx.get("no_direction"))
            if opening and pos["facts"].get("atm_iv_change_today") is not None:
                pos["facts"]["atm_iv_change_basis"] = f"since the first read at {_parse(opening['at']).astimezone(IST):%H:%M}"
            if mc.in_session(now, sched) and pos["status"] == P.OK:
                self._store_marks(today.isoformat(), root, now, pos)
        elif isinstance(ctx, dict) and ctx.get("reason") == "NOT_READ_YET":
            first = mood_config.read_points(self.cfg, today, sched)
            pos = P.missing("positioning", "this index's option chain is read at the fixed read times"
                            + (f", the first at {first[0][0]}" if first else ""), source="market-data")
        elif isinstance(ctx, dict) and ctx.get("reason") == "CHAIN_NOT_SERVED":
            pos = P.missing("positioning", "no option chain is served for this index", source="market-data")
        elif isinstance(ctx, dict) and ctx.get("reason") == "KITE_SESSION_EXPIRED":
            pos = P.missing("positioning", "the option chain is not read while Kite is logged out", source="market-data")
        else:
            pos = P.missing("positioning", "the option chain could not be read now", source="market-data")
        pos["refresh"] = MINUTE if root in mc.warm_symbols() else POINTS
        if spot is None and isinstance(row, dict) and P.real(row.get("last")):
            spot = float(row["last"])
        window_end = mood_config.anchor_at(self.cfg["cues"]["valid_until"], today, sched)
        gift, gift_at, kept_gift = self._gift_today(indices.get("gift_nifty"), today.isoformat())
        cue = P.cues(gift, self.cfg, today=today.isoformat(),
                     in_window=bool(window_end and mc.in_session(now, sched) and now < window_end),
                     macro_counts=self._macro_counts(news_items), as_of=gift_at)
        if kept_gift:
            cue["refresh"] = ONCE
            if cue.get("reading") is not None:
                cue["reason"] += f", read before the open at {_parse(gift_at).astimezone(IST):%H:%M}"
        parts = [pos, breadth, self._volatility(indices, root, pos), cue,
                 self._news_part(news_items, root, index=True, day=today.isoformat()),
                 P.sentiment(drishti, self.cfg, symbol=root, index=True, as_of=self._read_time(f"drishti:index:{root}"))]
        return self._finish(root, "index", parts, spot, now)

    async def keep_gift(self, today: str) -> None:
        """T-3879: read market-data's estimate and hold it for ``today`` (the recorder calls this before the open)."""
        indices = await self._indices()
        self._gift_today(indices.get("gift_nifty"), today)

    def _gift_today(self, gift: Any, today: str) -> tuple[Any, str | None, bool]:
        """T-4163 (live 19 Nov 2026: before the open the cue said it 'counts only in the first hour', at 09:24 that the
        estimate 'is now of the next open ... not counted': it never counted). Market-data serves ONE GIFT NIFTY estimate,
        and from today's open it is of the next session (T-3879), so the pre-open estimate of today is gone exactly when
        its window opens. The last estimate of today's open read before that is kept here for the day and used once the
        served one names another session. -> (the estimate to judge, its read time, True when it is the kept one). Kept
        in memory only: after a restart in the first hour there is none and the cue says so, as before."""
        g = gift if isinstance(gift, dict) else {}
        read_at = self._read_time("indices")
        if str(g.get("target_session") or "") == today and g.get("status") == "OK" and P.real(g.get("implied_gap_pct")):
            self._gift_kept = (today, dict(g), read_at)
            return gift, read_at, False
        kept = self._gift_kept
        if kept is not None and kept[0] == today and kept[2] and str(g.get("target_session") or "") not in ("", today):
            return kept[1], kept[2], True
        return gift, read_at, False

    # ── stocks (F&O only, cached per symbol) ────────────────────────────────────────────────────────────────────────
    async def stock_moods(self, symbols: list[str]) -> list[dict]:
        now = clk.now()
        indices, items = await asyncio.gather(self._indices(), self._news())
        breadth = await self._breadth(None, None, now)
        quotes = {q["symbol"]: q for q in await self.inputs.quotes(symbols)}
        drishti = await self._drishti("stocks:" + ",".join(sorted(symbols)), list(symbols), False)   # T-4119
        return await asyncio.to_thread(self._compose_stocks, symbols, now, indices, items, breadth, quotes, drishti)

    def _compose_stocks(self, symbols, now, indices, items, breadth, quotes, drishti=None) -> list[dict]:
        today = now.astimezone(IST).date().isoformat()
        backdrop = {**breadth, "reason": "market backdrop, " + breadth["reason"]}
        vol = self._volatility(indices, None, None)
        vol = {**vol, "reason": "market backdrop: " + vol["reason"]}
        out = []
        for sym in symbols:
            q = quotes.get(sym)
            # option positioning and the overnight cue never apply to a stock: they are not counted in its parts
            parts = [backdrop, vol, self._news_part(items, sym, index=False, day=today),
                     P.sentiment(drishti, self.cfg, symbol=sym, index=False,
                                 as_of=self._read_time("drishti:stocks:" + ",".join(sorted(symbols)))),
                     P.price(q, self.cfg, as_of=_iso(self._quote_time(q, now)))]
            mood = self._finish(sym, "stock", [dict(p) for p in parts], (q or {}).get("last_price"), now)
            out.append(mood)
        return out

    def _quote_time(self, q: dict | None, now: datetime) -> datetime | None:
        """A quote's own time: its stamp when it carries one; else now in session and, off-market, the close that began
        the quiet spell (shared.session.quiet_since: a Saturday read is "as of the close, Fri"); None without a quote."""
        from ideas import market_context as mc
        if not q:
            return None
        stamp = _parse(q.get("timestamp") or q.get("last_trade_time"))
        if stamp:
            return stamp
        return now if mc.in_session(now, self._sched()) else shared.session.quiet_since(now, self._sched())

    async def stocks(self, symbols: list[str]) -> list[dict]:
        """The mood of every asked F&O stock. T-3924 / T-4036 (live 17 Nov 2026: 'No market mood for LICHSGFIN: it is
        read for the indices and F&O stocks only', the same for POLYCAB, both F&O stocks): the page asks for all its
        stocks in one read, sorted by name, and the answer was cut to the first ``serve.max_stocks``, so every name
        past the 40th in the alphabet was silently left out and read as "not an F&O stock". No asked F&O name is
        dropped now: the ones not kept are built ``serve.max_stocks`` at a time, one batch after another (never a burst
        on market-data), each kept ``serve.cache_seconds`` as before.
        T-3835 (perf capture 17-19 Nov 2026: p50 377 ms, p95 897-1,109 ms against 500 ms): the moods are kept
        ``serve.cache_seconds`` (60 s) and the page polls every 60 s, so most reads found every mood just expired and
        waited for all of them to be built again. A kept stock mood past the window is now served at once while ONE
        build replaces it behind the read, under the every-index list's own rule (all_indices): the same IST day and
        session state, younger than _index_list_stale_seconds, and still saying what a compose would say now
        (_still_current). A stock with no such mood is built while the read waits, as before."""
        fno = set(await asyncio.to_thread(self.inputs.fno_names))
        clean = [s for s in dict.fromkeys(s.strip().upper() for s in symbols)
                 if _SYMBOL.match(s) and not is_index(s) and s in fno]
        ttl, at, now = self._ttl(), clk.monotonic(), clk.now()
        hard, stale_s = self._stock_hard(now), self._index_list_stale_seconds()
        missing, behind = [], []
        for s in clean:
            hit = self._stocks.get(s)
            if hit is not None and at - hit[0] < ttl:
                continue
            if hit is not None and hit[2] == hard and at - hit[0] < stale_s and self._still_current(hit[1], now):
                behind.append(s)
            else:
                missing.append(s)
        if missing:
            began = clk.monotonic()
            await self._build_stocks(missing)
            waited = clk.monotonic() - began
            if waited >= WAITED_LOG_S:   # T-4029: stock moods the read had to wait for (never kept, or too old to serve)
                _log.warning("mood_stocks_waited waited_s=%.2f built=%d asked=%d", waited, len(missing), len(clean))
        if behind:
            self._stocks_due.update(behind)
            if self._stocks_refresh is None or self._stocks_refresh.done():
                self._stocks_refresh = asyncio.ensure_future(self._refresh_stocks())
        return [self._stocks[s][1] for s in clean if s in self._stocks]

    def _stock_hard(self, now: datetime) -> tuple:
        return now.astimezone(IST).date().isoformat(), self._in_session(now)

    async def _build_stocks(self, symbols: list[str]) -> None:
        batch = max(1, int(self.cfg["serve"]["max_stocks"]))
        for start in range(0, len(symbols), batch):
            for m in await self.stock_moods(symbols[start:start + batch]):
                self._stocks[m["symbol"]] = (clk.monotonic(), m, self._stock_hard(clk.now()))
        for old in sorted(self._stocks, key=lambda k: self._stocks[k][0])[: max(0, len(self._stocks) - STOCK_CACHE_MAX)]:
            del self._stocks[old]

    async def _refresh_stocks(self) -> None:
        """T-3835: the one build behind the reads: every stock whose kept mood was served past its window."""
        try:
            while self._stocks_due:
                due = sorted(self._stocks_due)
                self._stocks_due.clear()
                await self._build_stocks(due)
        except Exception as exc:  # noqa: BLE001 - the served moods stay; the next read asks again
            self._stocks_due.clear()
            _log.warning("mood_stocks_rebuild_failed error=%s", type(exc).__name__)

    async def mood(self, symbol: str) -> dict:
        sym = symbol.strip().upper()
        if not _SYMBOL.match(sym):
            return {"symbol": sym, "label": comp.NO_DATA, "reason": "not a symbol", "information_only": True}
        if is_index(sym):
            return await self.index_mood(sym)
        found = await self.stocks([sym])
        return found[0] if found else {"symbol": sym, "label": comp.NO_DATA, "information_only": True,
                                       "reason": "not an F&O stock or index"}

    async def all_indices(self) -> list[dict]:
        """Every index's mood. T-4029 (owner 17 Nov 14:12, 'idea page loading too slow': GET /mood/indices 1.0-1.6 s in
        session, ~22 browser reads per 15 min): each read after ``serve.cache_seconds`` waited for every index to be
        built again, one after another, behind the alert workers on the one event loop. Now a read inside the cache
        window is served the kept list (as before); a read after it is served the kept list AT ONCE while one build
        replaces it behind the read, when (1) it is the same IST day and session state, (2) it is younger than
        ``freshness.minute_part_stale_seconds`` (in session; off-market at any age: _index_list_stale_seconds) and
        (3) every mood in it still says exactly what a compose of its
        parts would say now (each part's stale flag and read label, the mood's time label, its record point:
        _still_current). Otherwise the read waits for the build, as before. Each mood keeps its own ``built_at`` and
        part read times, so a served older list says how old it is."""
        now = clk.now()
        hard = (now.astimezone(IST).date().isoformat(), self._in_session(now))
        hit = self._index_list.peek("all", hard, None)
        if hit is not None and (hit[0] == "kept" or all(self._still_current(m, now) for m in hit[1])):
            self._index_list.stats[hit[0]] += 1
            if hit[0] == "stale":
                self._index_list.rebuild_behind("all", hard, None, self._build_all_indices)
            return hit[1]
        self._index_list.stats["built"] += 1
        why = self._why_waiting(hit, hard, now)
        began = clk.monotonic()
        answer = await self._index_list.build("all", hard, None, self._build_all_indices)
        waited = clk.monotonic() - began
        if waited >= WAITED_LOG_S:
            # T-4029 (live 19 Nov 2026: p95 1.0 s over 726 reads in session, cause not named by any line): one line per read
            # that waited for the build, with why the kept list could not be served at once
            _log.warning("mood_indices_waited waited_s=%.2f reason=%s", waited, why)
        return answer

    def _why_waiting(self, hit: Any, hard: tuple, now: datetime) -> str:
        """Why a read of the every-index list had to wait for its build (words for the log line)."""
        kept = self._index_list.kept.get("all")
        if hit is not None:
            return "a part of the kept list was out of date"
        if kept is None:
            return "no list was kept yet (first read after a start)"
        if kept[1] != hard:
            return "the day or the session state changed"
        return "the kept list was too old to serve"

    async def _build_all_indices(self) -> list[dict]:
        out = []
        for root in index_roots():   # one after another: never a burst on market-data
            out.append(await self.index_mood(root))
        return out

    def _index_list_stale_seconds(self) -> float:
        """How old a kept every-index list may be served while its rebuild runs. In session: the minute parts' own
        stale rule, never shorter than the cache window. Off-market (T-3795 / T-3810, perf capture 17-19 Nov 2026: the
        page polls every 60 s, the list is kept ``serve.closed_cache_seconds``, so every 15 min a read waited 1.6-6 s
        for every index to be built again from data that cannot change before the next pre-open, past the page's own
        6 s timeout): any age, for as long as all_indices' other rules hold (the same IST day and session state, and
        every mood still saying what a compose would say now); the build behind the read replaces it."""
        if not self._in_session(clk.now()):
            return float("inf")
        return max(self._ttl(), float(self.cfg["freshness"]["minute_part_stale_seconds"]))

    def _in_session(self, now: datetime) -> bool:
        from ideas import market_context as mc
        return bool(mc.in_session(now, self._sched()))

    def _still_current(self, mood: Any, now: datetime) -> bool:
        """True when a kept mood says exactly what _finish would say now for the same parts: every part's ``stale``
        flag and ``read_label``, the mood's ``as_of_label`` / ``market_closed`` and its record's read point. Only the
        time-dependent fields are re-derived; the parts' readings and the label cannot change without new data."""
        if not isinstance(mood, dict):
            return False
        sched = self._sched()
        for p in mood.get("parts") or []:
            at = _parse(p.get("read_at"))
            if bool(p.get("stale")) != (bool(at) and self._stale(at, p.get("refresh") or MINUTE, now)):
                return False
            if p.get("read_label") != (part_read_label(at, now, sched) if at else None):
                return False
        label = as_of_label(_parse(mood.get("as_of")), now, sched, stale=bool(mood.get("stale")))
        if any(mood.get(k) != v for k, v in label.items()):
            return False
        return (mood.get("record") or {}).get("point") == self._point_now(now)

    async def insights(self) -> dict:
        """The News › Insights page model: every index's mood with its parts and record, the day's news flow by class,
        the moods of the watch names (holdings and today's ideas, read server-side from ai's watch list) and their
        extracted facts."""
        n = self.cfg["news"]
        items = await self._news()
        flow = None
        if items is not None:
            counts = P.news_counts(items)
            cats: dict[str, int] = {}
            for item in items:
                c = P.story_marks(item).get("category") or "UNKNOWN"
                cats[c] = cats.get(c, 0) + 1
            flow = {**counts, "by_category": dict(sorted(cats.items())), "window_hours": int(n["window_hours"])}
        names = await self._cached("watch", self.inputs.watch_names, keep=True)
        stocks = await self.stocks(names or [])
        since = (clk.now() - timedelta(days=int(n.get("extract_days", 7)))).date().isoformat()
        named = [s["symbol"] for s in stocks[: int(n.get("extract_names", 10))]]
        # one read per name per ttl, all at once (a slow ai answer costs one deadline, not one per name)
        got_all = await asyncio.gather(*[self._cached(f"extract:{sym}", lambda sym=sym: self.inputs.extractions(sym, since), keep=True)
                                         for sym in named])
        facts = [{"symbol": sym, "status": "UNAVAILABLE" if got is None else "OK", "items": [fact_row(x) for x in (got or [])]}
                 for sym, got in zip(named, got_all)]
        return {"indices": await self.all_indices(), "news_flow": flow, "stocks": stocks, "extracted": facts,
                "watch_names": "UNAVAILABLE" if names is None else "OK",
                "status": mood_config.STATUS, "status_reason": mood_config.STATUS_REASON, "information_only": True}


def fact_row(x: dict) -> dict:
    """One extracted record, plainly: what it is, its value or 'unknown' where the document did not say, and its link."""
    record = x.get("record") if isinstance(x.get("record"), dict) else {}
    kind = str(record.get("kind") or x.get("kind") or "document")
    body = record.get(kind.lower()) if isinstance(record.get(kind.lower()), dict) else {}
    shown = {k: ("unknown" if v is None else v) for k, v in body.items() if not str(k).startswith("_")}
    return {"kind": kind, "state": x.get("state"), "by": "AI" if x.get("label") == "AI" else "rules",
            "title": x.get("title") or "", "url": x.get("url"), "at": x.get("published_at"), "facts": shown}


_SHARED: MoodService | None = None


def shared_service(market=None, idea_store=None) -> MoodService:
    """The process's one mood service; raises mood_config.MoodConfigError when mood.yaml is unreadable (the routes
    answer 'the mood is off', the recorder logs one line; the ideas service is untouched)."""
    global _SHARED
    if _SHARED is None:
        _SHARED = MoodService(Inputs(market, idea_store))
    return _SHARED


def build_router(idea_store=None, market=None, service: MoodService | None = None) -> APIRouter:
    api = APIRouter()

    def svc() -> MoodService | None:
        try:
            return service or shared_service(market, idea_store)
        except mood_config.MoodConfigError:
            return None

    @api.get("/api/ideas/mood")
    async def mood(symbol: str = Query("NIFTY", max_length=30)):
        s = svc()
        return await s.mood(symbol) if s else {**CONFIG_OFF, "symbol": symbol}

    @api.get("/api/ideas/mood/indices")
    async def indices():
        s = svc()
        return {"items": await s.all_indices(), "information_only": True} if s else {**CONFIG_OFF, "items": []}

    @api.get("/api/ideas/mood/stocks")
    # a page asks for every stock it shows in one read: the request-size bound takes the whole F&O list (about 220
    # names, 4-12 letters and a comma each) and stays well under a URL's usual 8 KB (it was 1200, about 130 names)
    async def stocks(symbols: str = Query("", max_length=4000)):
        s = svc()
        if not s:
            return {**CONFIG_OFF, "items": []}
        return {"items": await s.stocks([x for x in symbols.split(",") if x.strip()]), "not_applicable": stock_not_applicable(),
                "information_only": True}

    @api.get("/api/ideas/mood/insights")
    async def insights():
        s = svc()
        return await s.insights() if s else {**CONFIG_OFF, "indices": [], "stocks": [], "extracted": []}

    return api
