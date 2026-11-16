"""The market mood service: gathers each part's data from its one owner, composes the label, serves it.

Reads (all over HTTP from their owners, never their stores):
  market-data   the served option chain of an index (GET /api/market/option-context/{root}, the same read the market
                context makes), the index list with India VIX and the GIFT NIFTY estimate (MarketClient.fetch_kite_indices),
                quotes of the breadth names (GET /api/market/quotes, 50 a call), the stored ATM IV per session
                (GET /api/snapshots/atm-iv-history)
  ai            the stored news (GET /v1/news, main subject in ``symbols``, mentions apart) and the stored extractions
                (GET /v1/news/extractions)
  ideas' own    the stored day bars (IdeaStore.daily_bars: India VIX, index closes) and the mood record (record.py)
Time: in session a mood is cached ``serve.cache_seconds``; off-market the last read is served labelled "as of the close"
(shared.session via ideas.market_context.in_session / closed_market_since) and kept ``serve.closed_cache_seconds``.
Every failure is a missing part with its reason, never an error. INFORMATION ONLY: no alert, idea, gate or size reads this.

Routes: GET /api/ideas/mood?symbol=  ·  GET /api/ideas/mood/indices  ·  GET /api/ideas/mood/stocks?symbols=A,B
        GET /api/ideas/mood/insights?symbols=A,B (the News › Insights page model)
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
_SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9&_-]{0,29}$")
STOCK_POSITIONING_GAP = "option chains are recorded for the indices only (no stock chain is stored)"


def index_roots() -> list[str]:
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return list(INDEX_SPOT_NAMES)


def is_index(symbol: str) -> bool:
    return symbol in index_roots()


def as_of_label(as_of: datetime | None, now: datetime, schedule=None) -> dict:
    """In session: live. Off-market: 'As of the close, <day>' (the last session's data cannot change before the next
    pre-open; the one rule is ideas.market_context.closed_market_since)."""
    from ideas import market_context as mc
    closed = mc.closed_market_since(as_of, now, schedule) if as_of else None
    if closed is not None:
        return {"market_closed": True, "as_of_label": f"As of the close, {as_of.astimezone(IST):%a %d %b}"}
    if as_of is None and not mc.in_session(now, schedule):
        return {"market_closed": True, "as_of_label": "Market closed: no read of the last session"}
    return {"market_closed": False, "as_of_label": f"Live, {as_of.astimezone(IST):%H:%M}" if as_of else "Live"}


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=IST)


class Inputs:
    """The data reads, one method each (tests replace them with fixtures)."""

    def __init__(self, market=None, idea_store=None, client_factory: Callable | None = None):
        self.market = market
        self.store = idea_store
        self._factory = client_factory

    def _client(self, timeout: float):
        from ideas.loopback_url import caller_headers, service_client
        return self._factory(timeout) if self._factory else service_client(timeout, headers=caller_headers(CALLER))

    @staticmethod
    def _market_base() -> str:
        from ideas.loopback_url import market_data_url
        return market_data_url().rstrip("/")

    async def option_context(self, root: str) -> dict | None:
        from ideas import chain_symbols
        base = self._market_base()
        try:
            if not chain_symbols.may_ask(root, base, self._client):
                return None
            async with self._client(10.0) as client:
                r = await client.get(f"{base}/api/market/option-context/{root}")
            return r.json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001 - upstream trouble is a missing part
            return None

    async def indices(self) -> dict | None:
        if self.market is None:
            return None
        try:
            return await self.market.fetch_kite_indices()
        except Exception:  # noqa: BLE001
            return None

    async def quotes(self, symbols: list[str]) -> list[dict]:
        from ideas.candles import fetch_zerodha_batch_quotes
        try:
            async with self._client(10.0) as client:
                return await fetch_zerodha_batch_quotes(client, "", "", "", [f"NSE:{s}" for s in symbols])
        except Exception:  # noqa: BLE001
            return []

    async def atm_iv_history(self, root: str, before: str) -> list[float]:
        from shared.contracts import market_data_client
        try:
            async with self._client(5.0) as client:
                return list(await market_data_client.atm_iv_history(client, root, before))
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def _ai() -> tuple[str, str | None]:
        from shared.contracts.aiad_client import client_token
        return os.getenv("AIAD_URL", "http://127.0.0.1:8766").strip().rstrip("/"), client_token()

    async def news_items(self, window_hours: int, pages: int, limit: int) -> list[dict] | None:
        base, token = self._ai()
        if not token:
            return None
        items: list[dict] = []
        try:
            async with self._client(8.0) as client:
                for page in range(int(pages)):
                    r = await client.get(f"{base}/v1/news", params={"window_hours": window_hours, "limit": limit,
                                                                    "offset": page * limit},
                                         headers={"Authorization": f"Bearer {token}"})
                    if r.status_code != 200:
                        return items or None
                    body = r.json()
                    items.extend(i for i in body.get("items") or [] if isinstance(i, dict))
                    if not (body.get("page") or {}).get("hasMore"):
                        break
        except Exception:  # noqa: BLE001
            return items or None
        return items

    async def extractions(self, symbol: str, since: str) -> list[dict] | None:
        base, token = self._ai()
        if not token:
            return None
        try:
            async with self._client(5.0) as client:
                r = await client.get(f"{base}/v1/news/extractions", params={"symbol": symbol, "since": since, "limit": 10},
                                     headers={"Authorization": f"Bearer {token}"})
            if r.status_code != 200:
                return None
            body = r.json()
            return body.get("items") if isinstance(body, dict) else body if isinstance(body, list) else None
        except Exception:  # noqa: BLE001
            return None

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

    @staticmethod
    def nifty50() -> tuple[list[str], str]:
        import index_constituents
        lst = index_constituents.load_nifty50()
        return [r["symbol"] for r in lst.rows], lst.status


class MoodService:
    def __init__(self, inputs: Inputs, cfg: dict | None = None, store: rec.MoodStore | None = None,
                 history: rec.MoodStore | None = None, schedule=None):
        self.inputs = inputs
        self.cfg = cfg or mood_config.load()
        self.store = store or rec.MoodStore()
        self.history = history or rec.MoodStore(rec.history_path(), read_only=True)
        self.schedule = schedule
        self._cache: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _sched(self):
        return self.schedule or shared.session.load()

    # ── a small per-minute cache (one fetch per key in flight) ────────────────────────────────────────────────────
    async def _cached(self, key: str, make, closed_ok: bool = True):
        from ideas import market_context as mc
        ttl = float(self.cfg["serve"]["cache_seconds"])
        if not mc.in_session(clk.now(), self._sched()) and closed_ok:
            ttl = float(self.cfg["serve"].get("closed_cache_seconds", ttl))
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._cache.get(key)
            if hit and clk.monotonic() - hit[0] < ttl:
                return hit[1]
            value = await make()
            self._cache[key] = (clk.monotonic(), value)
            return value

    async def _indices(self) -> dict:
        return await self._cached("indices", self.inputs.indices) or {}

    async def _news(self) -> list[dict] | None:
        n = self.cfg["news"]
        return await self._cached("news", lambda: self.inputs.news_items(int(n["window_hours"]), int(n.get("pages", 3)),
                                                                         int(n["page_limit"])))

    async def _breadth(self, root: str | None, index_change_pct: Any, now: datetime) -> dict:
        if root == "NIFTY":
            names, status = self.inputs.nifty50()
            basis = "NIFTY 50 constituents (official list" + ("" if status == "FRESH" else f", {status.lower()}") + ")"
        else:
            names, basis = self.inputs.fno_names(), "all F&O stocks (no constituent list for this index in the repository)"
        key = "quotes:nifty50" if root == "NIFTY" else "quotes:fno"
        quotes = await self._cached(key, lambda: self.inputs.quotes(names)) if names else []
        return P.breadth(quotes, self.cfg, basis=basis, index_change_pct=index_change_pct, as_of=now.isoformat())

    def _record_lines(self, symbol: str, mood: dict, point: str) -> dict:
        try:
            live = self.store.reads(symbol)
        except Exception:  # noqa: BLE001
            live = []
        try:
            rebuilt = self.history.reads(symbol)
        except Exception:  # noqa: BLE001 - no history file yet
            rebuilt = []
        rc = self.cfg["record"]
        label_rate = rec.base_rate(live, symbol=symbol, label=mood["label"], point=point, min_sessions=rc["min_sessions"])
        merged = rec.merge_reads(live, rebuilt)
        per_part = {}
        for p in mood["parts"]:
            if p.get("reading") is not None:
                per_part[p["key"]] = rec.part_rate(merged, symbol=symbol, key=p["key"], reading=p["reading"], point=point,
                                                   min_sessions=rc["min_sessions"], name=p["name"])
        return {"label": label_rate, "parts": per_part, "point": point}

    def _point_now(self, now: datetime) -> str:
        """The read point this moment belongs to: the latest one passed today (the first one before it)."""
        pts = mood_config.read_points(self.cfg, now.astimezone(IST).date(), self._sched())
        passed = [label for label, at in pts if at <= now]
        return passed[-1] if passed else (pts[0][0] if pts else "close")

    # ── one index ──────────────────────────────────────────────────────────────────────────────────────────────────
    async def index_mood(self, root: str) -> dict:
        return await self._cached(f"index:{root}", lambda: self._build_index(root))

    async def _build_index(self, root: str) -> dict:
        from ideas import market_context as mc
        now = clk.now()
        today = now.astimezone(IST).date()
        sched = self._sched()
        ctx_raw, indices = await asyncio.gather(self.inputs.option_context(root), self._indices())
        row = next((r for r in indices.get("indices") or [] if isinstance(r, dict) and r.get("symbol") == root), None)
        parts: list[dict] = []
        spot, as_of = None, None
        if isinstance(ctx_raw, dict) and isinstance(ctx_raw.get("analytics"), dict):
            mcfg = mc.shared_context().cfg
            ctx = mc.build_context(root, ctx_raw["analytics"], ctx_raw.get("chain"), ctx_raw.get("index"), None, None, mcfg, now)
            spot, as_of = ctx.get("spot"), _parse(ctx.get("as_of"))
            if ctx.get("available"):
                chain = ctx_raw.get("chain") or {}
                prev = shared.session.previous_session(today, schedule=sched)
                opening = self._mark(today.isoformat(), root, "open")
                cfg_bu = {"buildup": {"atm_strikes_each_side": int(self.cfg["positioning"]["buildup_strikes_each_side"])}}
                buildup = mc.atm_buildup(chain, ctx.get("atm_strike"), cfg_bu)
                ivs = await self.inputs.atm_iv_history(root, today.isoformat())
                pos = P.positioning(chain, ctx.get("atm_strike"), self.cfg, pcr_bias=(ctx.get("pcr") or {}).get("bias"),
                                    buildup=buildup, max_pain=(ctx.get("max_pain") or {}).get("strike"),
                                    opening_walls=opening, previous_walls=self._mark(prev.isoformat(), root, "last"),
                                    iv_history=ivs, atm_iv_open=(opening or {}).get("atm_iv"),
                                    source="recorded option chain (market-data, Kite)", as_of=ctx.get("as_of"))
                if mc.in_session(now, sched) and pos["status"] == P.OK:
                    self._store_marks(today.isoformat(), root, now, pos)
                parts.append(pos)
            else:
                parts.append(P.missing("positioning", "the option chain could not be read now", source="market-data"))
        else:
            parts.append(P.missing("positioning", "no option chain is served for this index", source="market-data"))
        if spot is None and isinstance(row, dict) and P.real(row.get("last")):
            spot, as_of = float(row["last"]), as_of or _parse(row.get("timestamp"))
        change_pct = (row or {}).get("percent_change")
        parts.append(await self._breadth(root, change_pct, now))
        parts.append(self._volatility(indices, root, parts[0]))
        window_end = mood_config.anchor_at(self.cfg["cues"]["valid_until"], today, sched)
        news_items = await self._news()
        macro = self._macro_counts(news_items)
        parts.append(P.cues(indices.get("gift_nifty"), self.cfg, today=today.isoformat(),
                            in_window=bool(window_end and mc.in_session(now, sched) and now < window_end),
                            macro_counts=macro, as_of=now.isoformat()))
        parts.append(self._news_part(news_items, root, index=True, day=today.isoformat()))
        return self._finish(root, "index", parts, spot, as_of, now)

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
                            as_of=clk.now().isoformat())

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
            chosen = [i for i in items if P.story_marks(i).get("category") in cats]
            counts = P.news_counts(chosen)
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
                      as_of=clk.now().isoformat())

    def _finish(self, symbol: str, kind: str, parts: list[dict], spot, as_of: datetime | None, now: datetime) -> dict:
        weights = self.cfg["weights"]
        parts = [p for p in parts if p["key"] in weights]
        mood = {"symbol": symbol, "kind": kind, **comp.compose(parts, self.cfg), "parts": parts,
                "spot": spot, "as_of": as_of.isoformat() if as_of else None, "read_at": now.isoformat(),
                **as_of_label(as_of, now, self._sched())}
        mood["chip"] = comp.chip_text(mood)
        mood["record"] = self._record_lines(symbol, mood, self._point_now(now))
        return mood

    # ── one stock ──────────────────────────────────────────────────────────────────────────────────────────────────
    async def stock_moods(self, symbols: list[str]) -> list[dict]:
        now = clk.now()
        today = now.astimezone(IST).date().isoformat()
        indices = await self._indices()
        backdrop_breadth = await self._breadth(None, None, now)
        backdrop_breadth = {**backdrop_breadth, "reason": "market backdrop: " + backdrop_breadth["reason"]}
        vol = self._volatility(indices, None, None)
        vol = {**vol, "reason": "market backdrop: " + vol["reason"]}
        quotes = {q["symbol"]: q for q in await self.inputs.quotes(symbols)}
        items = await self._news()
        out = []
        for sym in symbols:
            q = quotes.get(sym)
            parts = [P.missing("positioning", STOCK_POSITIONING_GAP), backdrop_breadth, vol,
                     P.missing("cues", "the overnight cue is read for the indices"),
                     self._news_part(items, sym, index=False, day=today), P.price(q, self.cfg, as_of=now.isoformat())]
            spot = (q or {}).get("last_price")
            out.append(self._finish(sym, "stock", parts, spot, now if q else None, now))
        return out

    async def stocks(self, symbols: list[str]) -> list[dict]:
        clean = [s for s in dict.fromkeys(s.strip().upper() for s in symbols) if _SYMBOL.match(s) and not is_index(s)]
        clean = clean[: int(self.cfg["serve"]["max_stocks"])]
        if not clean:
            return []
        return await self._cached("stocks:" + ",".join(clean), lambda: self.stock_moods(clean))

    async def mood(self, symbol: str) -> dict:
        sym = symbol.strip().upper()
        if not _SYMBOL.match(sym):
            return {"symbol": sym, "label": comp.NO_DATA, "reason": "not a symbol", "information_only": True}
        if is_index(sym):
            return await self.index_mood(sym)
        found = await self.stocks([sym])
        return found[0] if found else {"symbol": sym, "label": comp.NO_DATA, "information_only": True}

    async def all_indices(self) -> list[dict]:
        out = []
        for root in index_roots():   # one after another: never a burst on market-data's Kite budget
            out.append(await self.index_mood(root))
        return out

    async def insights(self, symbols: list[str]) -> dict:
        """The News › Insights page model: the mood of every index with its parts and record, the day's news flow by
        class, the per-stock moods of the watch and position names, and the extracted facts of those names."""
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
        stocks = await self.stocks(symbols)
        since = (clk.now() - timedelta(days=int(n.get("extract_days", 7)))).date().isoformat()
        facts = []
        for s in stocks[: int(n.get("extract_names", 10))]:
            got = await self.inputs.extractions(s["symbol"], since)
            facts.append({"symbol": s["symbol"], "status": "UNAVAILABLE" if got is None else "OK",
                          "items": [fact_row(x) for x in (got or [])]})
        return {"indices": await self.all_indices(), "news_flow": flow, "stocks": stocks, "extracted": facts,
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
    global _SHARED
    if _SHARED is None:
        _SHARED = MoodService(Inputs(market, idea_store))
    return _SHARED


def build_router(idea_store=None, market=None, service: MoodService | None = None) -> APIRouter:
    api = APIRouter()

    def svc() -> MoodService:
        return service or shared_service(market, idea_store)

    @api.get("/api/ideas/mood")
    async def mood(symbol: str = Query("NIFTY", max_length=30)):
        return await svc().mood(symbol)

    @api.get("/api/ideas/mood/indices")
    async def indices():
        return {"items": await svc().all_indices(), "information_only": True}

    @api.get("/api/ideas/mood/stocks")
    async def stocks(symbols: str = Query("", max_length=1200)):
        return {"items": await svc().stocks([s for s in symbols.split(",") if s.strip()]), "information_only": True}

    @api.get("/api/ideas/mood/insights")
    async def insights(symbols: str = Query("", max_length=1200)):
        return await svc().insights([s for s in symbols.split(",") if s.strip()])

    return api
