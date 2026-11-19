"""T-3527 (owner 14 Nov 2026, multi-leg strategy platform, Phase 2): the strategy workbench read of the trades service.

Each strategy of the strategies read (trades.strategies: the stored ones, every open single leg, the suggested
groupings) joined with the strategy math engine (shared.contracts.strategy_math):
  * ``payoff``: net debit / credit, max profit, max loss (``UNLIMITED`` where it is), breakevens and the ``curve`` at
    expiry (EXACT arithmetic of the legs);
  * ``mark``: each leg's price now (its quote, labelled LIVE / STALE / OFF_MARKET / MISSING), IV, Greeks summed per
    strategy (MODELLED) and the modelled P&L against the entry prices;
  * ``stress``: the model value change for underlying moves, IV shifts, one session of decay and an overnight gap;
  * ``margin``: Kite's basket margin CALCULATION through market-data (every stored strategy and open single leg;
    T-3551: one leg too, no longer 2 to 4 legs only; a kept answer is reused for kite_calcs.MARGIN_SECONDS). Margin is
    the capital the broker blocks, never the maximum loss;
  * ``charges``: T-3551, the legs' charges at their entry prices from Kite's charges CALCULATION (virtual contract
    note) through market-data, the modelled charges beside it and in its place (labelled MODELLED) when Kite cannot
    answer (sm.read_charges).
A figure that cannot be stated is None with the reason, never 0 or a guess. INFORMATION ONLY: nothing here approves,
sizes or orders; MarketMind never places, modifies or cancels an order.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any, Callable

import httpx
from fastapi import APIRouter, HTTPException, Query

import shared.session
from shared.contracts import event_risk as er
from shared.contracts import strategy_legs as sl
from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from shared.contracts.kite_history import family_reads_per_second
from shared.contracts.kite_names import option_is_index
from shared.contracts import kite_session
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_meta, account_scope
from trades.kite_calcs import MARGIN_SECONDS
from shared.contracts.numeric import parse_number
from trades.strategies import FEED_REUSE_S, FEED_TIMEOUT_S, PERSONAL, StrategyBook, _iso, _when, leg_of

log = logging.getLogger(__name__)

ROUTE = "/api/trades/personal/strategy-workbench"
KINDS = {"FUTURE": "FUT", "EQUITY": "EQ"}   # strategy_legs instrument -> strategy_math leg kind (an option: its right)
LABEL = ("Your strategies with their payoff at expiry, Greeks, stress and Kite's margin and charges calculations. "
         "Information only: "
         "nothing here is an instruction, no orders are placed")
SUGGESTION_MARGIN = "read once you confirm the grouping"
# DB audit 17 Nov 2026 (read took 1.7-2.5 s, every upstream read one after another): the workbench's market-data
# calculations (basket margin, charges: Kite's "other" endpoint family) run concurrently, at most this many in flight at
# once across EVERY workbench read of this process (one shared slot limiter). Sized from kite_limits.yaml's "other"
# target per second (the one place the Kite limits live); the per-second spacing itself stays in market-data's
# kite_limiter, so no Kite limit is changed or added here.
KITE_CALC_SLOTS = max(1, int(family_reads_per_second("other")))
_KITE_CALC_SLOTS = threading.BoundedSemaphore(KITE_CALC_SLOTS)
# Perf capture 17-19 Nov 2026 (the workbench read p50 0.15 s, p95 2.9 s; the page reads it every 15 s in session): a
# kept calculation older than MARGIN_SECONDS was read again while the page's read waited, so one read in eight paid for
# every strategy's two Kite calculations (0.8-1 s each through market-data). A kept answer younger than this is now
# served at once while ONE background read per leg set replaces it (kite_calcs.BasketMargins' rule; the answer carries
# Kite's ``fetched_at``). Longer than the page's off-market poll (15 min), so a watched page never waits; a page opened
# after longer waits once for the calculation, as before.
KEPT_SERVE_SECONDS = 20 * 60.0


def math_leg(leg: dict, pos: dict | None) -> tuple[sm.Leg | None, str | None]:
    """One strategy leg as a strategy_math leg, or (None, the plain reason). A personal leg reads its tracker row (open
    quantity, average entry, lot size, last price and its time); an idea or paper leg its stated quantity and entry."""
    name = leg.get("tradingsymbol") or leg["leg_key"]
    if leg["ref_kind"] == PERSONAL:
        if pos is None:
            return None, f"{name}: the leg is not in the tracker"
        if str(pos.get("status")).upper() != "OPEN":
            return None, (f"{name} is closed: the payoff covers open legs only (its booked P&L is in the combined "
                          "P&L)")
        qty, price, lot = abs(parse_number(pos.get("quantity")) or 0.0), parse_number(pos.get("avg_price")), parse_number(pos.get("lot_size"))
        ltp = parse_number(pos.get("ltp"))
        quote = sm.Quote(ltp, _when(pos.get("price_at"))) if ltp is not None else None
        product = pos.get("product") or None
    else:
        qty, price, lot = parse_number(leg.get("quantity")) or 0.0, parse_number(leg.get("entry_price")), parse_number(leg.get("lot_size"))
        quote, product = None, None
    if not qty:
        return None, f"{name}: no open quantity"
    if price is None:
        return None, f"{name}: no entry price"
    kind = leg["option_right"] if leg["instrument_type"] == "OPTION" else KINDS[leg["instrument_type"]]
    try:
        expiry = date.fromisoformat(str(leg["expiry"])) if leg.get("expiry") else None
        out = sm.Leg(kind=kind, side=leg["transaction_side"], price=float(price),
                     lot_size=lot if lot and lot > 0 else qty, lots=qty / lot if lot and lot > 0 else 1,
                     strike=leg.get("strike"), expiry=expiry, quote=quote, exchange=leg.get("exchange"),
                     tradingsymbol=leg.get("tradingsymbol"), product=product)
    except ValueError as exc:
        return None, f"{name}: {exc}"
    return out, None


def underlying_quote(payloads: list[dict | None], legs: list[sm.Leg]) -> sm.Quote | None:
    """The underlying's price: the newest underlying quote a personal leg holds, else a share leg's own quote (the
    share IS the underlying), else None (unknown)."""
    seen = [(_when(p["underlying_quote"].get("price_at")), parse_number(p["underlying_quote"].get("ltp")))
            for p in payloads if p and isinstance(p.get("underlying_quote"), dict)]
    seen = [(at, px) for at, px in seen if px is not None]
    if seen:
        at, px = max(seen, key=lambda s: s[0].timestamp() if s[0] else float("-inf"))
        return sm.Quote(px, at)
    for leg in legs:
        if leg.kind == "EQ" and leg.quote is not None:
            return leg.quote
    return None


def future_quote(legs: list[sm.Leg]) -> sm.Quote | None:
    """T-3875 (live 17 Nov 2026: NIFTY JAN FUT and BANKNIFTY JAN FUT alone read "no underlying price: nothing can be
    valued" while their own prices were live): with no underlying quote, a future leg's own price is the price the
    strategy is valued on (Black-76 for options), and ONLY when every option leg expires with that future (a future
    carries its own expiry's carry: trades.portfolio_risk.spot_of, T-3811). None otherwise."""
    expiries = {leg.expiry for leg in legs if leg.kind in sm.OPTION_KINDS}
    for leg in legs:
        if leg.kind == "FUT" and leg.quote is not None and leg.quote.price is not None and (
                not expiries or expiries == {leg.expiry}):
            return leg.quote
    return None


def off_market_close(under: sm.Quote | None, underlying: str | None, now: datetime, schedule,
                     last_close: Callable[[str | None, datetime, Any], dict] | None) -> tuple[sm.Quote | None, dict]:
    """Owner 16 Nov 2026: off-market (shared.session: F&O not in its continuous session) the tracker's
    underlying quote is gone or older than the last close (the collector rests after the close), so the marks and the
    recovery use the underlying's last close from market-data's recorded bars, labelled "as of close <time>". In
    session, or with no ``last_close`` reader, the tracker's quote stays. (quote, basis)."""
    live = {"source": "TRACKER_QUOTE" if under is not None else None, "label": None}
    try:
        in_session = schedule.in_continuous(now, "FO")
    except ValueError:   # a day the calendar cannot state: no off-market close is named
        return under, {**live, "reason": "the session calendar cannot state today"}
    if in_session or last_close is None:
        return under, live
    close = last_close(underlying, now, schedule)
    if close.get("price") is None:
        return under, live if under is not None else {**live, "reason": close.get("reason")}
    if under is not None and under.at is not None and under.at >= close["at"]:
        return under, live   # the tracker's quote is from after the close: it is the last good value
    return sm.Quote(float(close["price"]), close["at"]), {"source": "LAST_CLOSE", "label": close["label"],
                                                           "session": close.get("session")}


class KiteReads:
    """Kite's two CALCULATIONS of a strategy's legs through market-data: the basket margin (sm.read_margin) and the
    charges (sm.read_charges, T-3551). One calculation of each kind per leg set per MARGIN_SECONDS (kept answers are
    reused; a failure is kept as not_read for the same time). A kept answer older than that and younger than
    KEPT_SERVE_SECONDS is served at once while one background read per leg set replaces it (``spawn``); only a leg
    set with no answer that young is calculated while the read waits."""

    def __init__(self, transport: httpx.BaseTransport | None = None, clock: Callable[[], float] = time.monotonic,
                 spawn: Callable[[Callable[[], None]], None] | None = None):
        self.transport, self.clock = transport, clock
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, name="workbench-kite-calc", daemon=True).start())
        self._kept: dict[tuple, tuple[float, dict]] = {}
        self._reading: set[tuple] = set()
        self._lock = threading.Lock()

    def _calculate(self, key: tuple, legs: list[sm.Leg], fn: Callable) -> dict:
        with _KITE_CALC_SLOTS, httpx.Client(transport=self.transport,
                                            timeout=httpx.Timeout(8.0, connect=1.0)) as client:
            value = fn(client, legs)
        with self._lock:
            self._kept[key] = (self.clock(), value)
        return value

    def _refresh(self, key: tuple, legs: list[sm.Leg], fn: Callable) -> None:
        try:
            self._calculate(key, legs, fn)
        finally:
            with self._lock:
                self._reading.discard(key)

    def _read(self, kind: str, legs: list[sm.Leg], fn: Callable, failed: dict) -> dict:
        specs, reason, _ = sm.margin_legs(legs)
        if specs is None:
            return {**failed, "state": "not_read", "reason": reason}
        key = (kind, *specs)
        with self._lock:
            kept = self._kept.get(key)
            age = self.clock() - kept[0] if kept is not None else None
            if age is not None and age < MARGIN_SECONDS:
                return kept[1]
            behind = age is not None and age < KEPT_SERVE_SECONDS
            start = behind and key not in self._reading
            if start:
                self._reading.add(key)
        if not behind:
            return self._calculate(key, legs, fn)
        if start:
            self.spawn(lambda: self._refresh(key, legs, fn))
        return kept[1]

    def margin(self, legs: list[sm.Leg]) -> dict:
        return self._read("margin", legs, sm.read_margin, {"note": sm.MARGIN_NOTE})

    def charges(self, legs: list[sm.Leg]) -> dict:
        return self._read("charges", legs, sm.read_charges, {})


def unavailable(reason: str) -> dict:
    return {"state": "unavailable", "reason": reason}


def index_of(legs: list[dict], payloads: dict[str, dict], underlying: str | None = None) -> bool | None:
    """T-3597: True when the strategy's options are index options, False for stock options (each leg's own underlying,
    else its tracker row's, else the strategy's); None when a leg's is unknown or the legs disagree."""
    kinds = {option_is_index(leg.get("underlying") or (payloads.get(leg.get("leg_ref")) or {}).get("underlying")
                             or underlying, leg.get("tradingsymbol")) for leg in legs}
    return kinds.pop() if len(kinds) == 1 else None


# Perf capture 18 Nov 2026 (ideas' event-risk read: p50 0.25 s, p95 0.76 s, each inside a Trades page read): the
# workbench (the stored strategies' underlyings) and the portfolio risk card (the open legs') ask different questions
# in the same minute and the cache held ONE entry, so each asker threw the other's answer away and nearly every page
# poll paid for a new event read. Each question now keeps its own answer for FEED_REUSE_S.
_EVENT_CACHE: dict[tuple, tuple[float, dict]] = {}
_EVENT_LOCK = threading.Lock()


_MEMBERS: dict[str, Any] = {"day": None, "by_symbol": {}}


def _industry_of(root: str, today: date) -> str | None:
    """T-4219: a stock's NSE industry from the NIFTY 500 member list the Portfolio risk concentration reads
    (pullback_read.sector_fact), read once a day; None when it is not known (an index, a name not on the list, a read
    that failed: never kept, asked again) so that no event is cut on doubt."""
    from trades.pullback_read import SECTOR_LIST, broker_base
    if _MEMBERS["day"] != today.isoformat():
        try:
            got = httpx.get(f"{broker_base()}/kite/dashboard/members", params={"symbol": SECTOR_LIST},
                            timeout=FEED_TIMEOUT_S)
            members = got.json().get("members") if got.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            members = None
        if not members:
            return None
        _MEMBERS.update(day=today.isoformat(), by_symbol={str(m.get("symbol") or "").upper(): m.get("sector")
                                                          for m in members if isinstance(m, dict) and m.get("sector")})
    return _MEMBERS["by_symbol"].get(str(root or "").upper())


def ideas_event_risk(symbols: list[str], until: date, since: datetime, now: datetime) -> dict:
    """T-3611 step 6: the event inputs of the held strategies from ideas (GET /api/ideas/event-risk,
    ideas/ideas/event_risk_read.py). A failed read is {symbols: {}, reason} (each strategy then says its event context
    unavailable, never 'no event'); a failure is never reused."""
    import os
    base = os.getenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:8001").rstrip("/")
    params = {"symbols": ",".join(symbols), "until": until.isoformat(), "since": since.isoformat()}
    key = tuple(sorted(params.items()))
    with _EVENT_LOCK:
        held = _EVENT_CACHE.get(key)
    if held is not None and time.monotonic() - held[0] < FEED_REUSE_S:
        return held[1]
    try:
        response = httpx.get(f"{base}/api/ideas/event-risk", params=params, timeout=FEED_TIMEOUT_S)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or body.get("contract") != er.CONTRACT:
            raise ValueError("not an event risk answer")
    except (httpx.HTTPError, ValueError) as exc:
        return {"contract": er.CONTRACT, "symbols": {},
                "reason": f"the event read could not be reached ({type(exc).__name__})"}
    body = er.scope_inputs(body, lambda root: _industry_of(root, now.date()))   # T-4219: only events that move the name
    at = time.monotonic()
    with _EVENT_LOCK:   # one entry per question still inside its reuse time (an older answer is never served)
        for old in [k for k, (kept_at, _) in _EVENT_CACHE.items() if at - kept_at >= FEED_REUSE_S]:
            del _EVENT_CACHE[old]
        _EVENT_CACHE[key] = (at, body)
    return body


def entry_of(strategy: dict, payloads: dict[str, dict]) -> datetime | None:
    """When the strategy was entered: its earliest personal leg's open time, else the strategy's own creation."""
    seen = []
    for leg in strategy.get("legs") or []:
        pos = payloads.get(leg.get("leg_ref")) if leg.get("ref_kind") == PERSONAL else None
        at = _when((pos or {}).get("opened_at") or (pos or {}).get("first_seen"))
        if at is not None:
            seen.append(at)
    return min(seen) if seen else _when(strategy.get("created_at"))


def _event_context(mlegs: list[sm.Leg], under, now: datetime, *, index, marked: dict | None, events: dict,
                   underlying: str | None, entry_at: datetime | None, cfg: dict, schedule) -> dict:
    sym = str(underlying or "").upper()
    expiries = [leg.expiry for leg in mlegs if leg.expiry is not None]
    mine = (events.get("symbols") or {}).get(sym) or {
        "reason": events.get("reason") or f"no event read for {sym or 'this underlying'}"}
    return er.context(what="strategy", underlying=sym, legs=mlegs, quote=under, now=now, index=index,
                      entry_at=entry_at, expiry=min(expiries) if expiries else None, inputs=mine, cfg=cfg,
                      schedule=schedule, iv_now=er.near_atm_iv(marked))


def _recovery(mlegs: list[sm.Leg], parts: dict, now: datetime, *, index, underlying: str | None, day_range,
              schedule) -> dict:
    """The chance-to-recover read from the strategy's own payoff and mark (owner 15 Nov 2026); unavailable with the
    reason when either is."""
    payoff, marked = parts.get("payoff") or {}, parts.get("mark") or {}
    for name, part in (("payoff", payoff), ("mark", marked)):
        if part.get("state") != "ok":
            return unavailable(part.get("reason") or f"no {name}")
    if marked.get("quality") == "MISSING" and (marked.get("underlying") or {}).get("quality") == "MISSING":
        return unavailable("no underlying price: nothing can be valued")
    rng = (day_range(underlying, now.astimezone(shared.session.IST).date()) if day_range is not None else
           {"points": None, "reason": "the average day range is not read here"})
    try:
        return sm.recovery(mlegs, marked, payoff, now, index=index, day_range=rng, schedule=schedule)
    except ValueError as exc:   # a day the session calendar cannot state
        return unavailable(str(exc))


def strategy_math(legs: list[dict], payloads: dict[str, dict], now: datetime, *, cfg: dict, schedule,
                  margin: Callable[[list[sm.Leg]], dict] | None, margin_reason: str | None = None,
                  charges: Callable[[list[sm.Leg]], dict] | None = None, underlying: str | None = None,
                  events: dict | None = None, entry_at: datetime | None = None,
                  day_range: Callable[[str | None, date], dict] | None = None,
                  last_close: Callable[[str | None, datetime, Any], dict] | None = None) -> dict:
    """The payoff, mark, stress, margin and charges of one strategy's legs. Each part is its engine's answer or
    {state: unavailable, reason}; a leg the engine cannot take makes every part unavailable with that leg named.
    ``underlying``: the strategy's own (its legs' expiry instant, index or stock option: ``index_of``).
    ``events`` (T-3611 step 6): the event risk read (``ideas_event_risk``); with it the answer has ``event_risk``.
    ``recovery`` (owner 15 Nov 2026): the chance to recover by expiry (sm.recovery over the payoff and mark), with the
    underlying's average day range from ``day_range`` (trades.day_range.DayRanges; None: the move lines say not read).
    ``last_close`` (owner 16 Nov 2026, trades.day_range.LastCloses): off-market the underlying's last close
    (``off_market_close``); ``underlying_basis`` says which price the marks use."""
    built = [math_leg(leg, payloads.get(leg["leg_ref"]) if leg["ref_kind"] == PERSONAL else None) for leg in legs]
    problems = [reason for _, reason in built if reason]
    if not legs or problems:
        why = "; ".join(problems) or "no legs"
        return {"information_only": True, "state": "unavailable", "reason": why, "payoff": unavailable(why),
                "curve": [], "mark": unavailable(why), "stress": unavailable(why),
                "margin": {"state": "not_read", "reason": why, "note": sm.MARGIN_NOTE},
                "charges": {"state": "not_read", "reason": why}, "recovery": unavailable(why),
                **({"event_risk": er.context(what="strategy", underlying="", legs=[], quote=None, now=now, index=None,
                                             entry_at=None, expiry=None, inputs={"reason": why}, cfg=cfg)}
                   if events is not None else {})}
    mlegs = [leg for leg, _ in built]
    under = underlying_quote([payloads.get(leg["leg_ref"]) for leg in legs if leg["ref_kind"] == PERSONAL], mlegs)
    kind = "SPOT"
    if under is None and (fut := future_quote(mlegs)) is not None:   # T-3875: the future's own live price
        under, kind = fut, "FUTURE"
    under, basis = off_market_close(under, underlying, now, schedule, last_close)
    if basis.get("source") == "LAST_CLOSE":
        kind = "SPOT"   # off-market the underlying's own last close stands in
    elif kind == "FUTURE":
        basis = {**basis, "source": "FUTURE_PRICE", "label": "the future's own price"}
    out: dict[str, Any] = {"information_only": True, "state": "ok", "reason": None, "underlying_basis": basis}
    try:
        out["payoff"] = {"state": "ok", **sm.payoff(mlegs)}
        if out["payoff"]["unavailable"]:
            out["payoff"] = {**out["payoff"], "state": "unavailable",
                             "reason": "; ".join(out["payoff"]["unavailable"].values())}
            out["curve"] = []
        else:
            out["curve"] = sm.curve(mlegs, reference=under.price if under else None, cfg=cfg)
    except ValueError as exc:
        out["payoff"], out["curve"] = unavailable(str(exc)), []
    for name, fn in (("mark", sm.mark), ("stress", sm.stress)):
        try:
            out[name] = {"state": "ok", **fn(mlegs, under, now, index=index_of(legs, payloads, underlying),
                                             underlying_kind=kind, schedule=schedule, cfg=cfg)}
        except ValueError as exc:   # a day the session calendar cannot state, an input the model refuses
            out[name] = unavailable(str(exc))
    if basis.get("source") == "LAST_CLOSE" and isinstance(out["mark"].get("underlying"), dict):
        out["mark"]["underlying"] = {**out["mark"]["underlying"], "label": basis["label"]}
    out["recovery"] = _recovery(mlegs, out, now, index=index_of(legs, payloads, underlying), underlying=underlying,
                                day_range=day_range, schedule=schedule)
    if out["stress"].get("unavailable"):
        out["stress"] = {**out["stress"], "state": "unavailable",
                         "reason": "; ".join(out["stress"]["unavailable"].values())}
    if margin is None:
        out["margin"] = {"state": "not_read", "reason": margin_reason or SUGGESTION_MARGIN, "note": sm.MARGIN_NOTE}
    else:
        out["margin"] = margin(mlegs)
    out["charges"] = (charges(mlegs) if charges is not None
                      else {"state": "not_read", "reason": margin_reason or SUGGESTION_MARGIN})
    if events is not None:
        out["event_risk"] = _event_context(mlegs, under, now, index=index_of(legs, payloads, underlying),
                                           marked=out["mark"] if out["mark"].get("state") == "ok" else None,
                                           events=events, underlying=underlying, entry_at=entry_at, cfg=cfg,
                                           schedule=schedule)
    return out


def _built(legs: list[dict], payloads: dict[str, dict]) -> list[sm.Leg] | None:
    """The strategy_math legs of one strategy, or None when any leg cannot be taken (strategy_math then reads
    nothing upstream for it)."""
    built = [math_leg(leg, payloads.get(leg["leg_ref"]) if leg["ref_kind"] == PERSONAL else None) for leg in legs]
    return [leg for leg, _ in built] if legs and all(reason is None for _, reason in built) else None


class Workbench:
    """The strategies read joined with the strategy math, over the strategy book (trades.strategies)."""

    def __init__(self, book: StrategyBook, kite: KiteReads | None = None, cfg_loader=sm.load_config,
                 schedule_loader=shared.session.load, events=None, day_range=None, last_close=None):
        self.book, self.kite = book, kite or KiteReads()
        self.day_range = day_range   # owner 15 Nov 2026: trades.day_range.DayRanges in the service (None: not read)
        self.last_close = last_close   # owner 16 Nov 2026: trades.day_range.LastCloses (None: no off-market close)
        self.cfg_loader, self.schedule_loader = cfg_loader, schedule_loader
        self.events = events   # T-3611 step 6: ``ideas_event_risk`` in the service (None: no event context)

    def _warm(self, now: datetime, schedule, view: dict, payloads: dict[str, dict], events_job) -> dict | None:
        """DB audit 17 Nov 2026: every upstream read the joins below will make, run concurrently BEFORE them: the one
        event read, Kite's margin and charges per distinct leg set (KiteReads keeps each answer, a failure included,
        so the joins reuse it and say the same failure labels), and the day range / last close per underlying (kept
        per day by trades.day_range). A read that raises here is not swallowed for good: the join makes it again and
        raises as it always did. Returns the event read's answer."""
        jobs: dict[tuple, Callable[[], Any]] = {}
        in_session = True
        try:
            in_session = schedule.in_continuous(now, "FO")
        except ValueError:
            pass
        today = now.astimezone(shared.session.IST).date()
        for group in ("strategies", "single_legs"):
            for s in view[group]:
                underlying = s.get("underlying")
                mlegs = _built(s["legs"], payloads)
                if mlegs is None:
                    continue
                if not in_session and self.last_close is not None:
                    jobs.setdefault(("close", str(underlying or "").upper()),
                                    lambda u=underlying: self.last_close(u, now, schedule))
                if self.day_range is not None:
                    jobs.setdefault(("range", str(underlying or "").upper()),
                                    lambda u=underlying: self.day_range(u, today))
                specs = sm.margin_legs(mlegs)[0]
                if specs is not None:
                    jobs.setdefault(("margin", *specs), lambda m=mlegs: self.kite.margin(m))
                    jobs.setdefault(("charges", *specs), lambda m=mlegs: self.kite.charges(m))
        if not jobs and events_job is None:
            return None
        with ThreadPoolExecutor(max_workers=max(1, min(len(jobs) + 1, 2 * KITE_CALC_SLOTS)),
                                thread_name_prefix="workbench") as pool:
            events = pool.submit(events_job) if events_job is not None else None
            for future in [pool.submit(job) for job in jobs.values()]:
                try:
                    future.result()
                except Exception:   # noqa: BLE001 - the join below makes the read again and raises as before
                    pass
            return events.result() if events is not None else None

    def _events(self, strategies: list[dict], payloads: dict[str, dict], now: datetime) -> Callable[[], dict] | None:
        """The one event read for the stored strategies (their underlyings, the last leg expiry, the earliest entry),
        as a job run beside the other upstream reads; None when there is no event read."""
        if self.events is None or not strategies:
            return None
        symbols = sorted({str(s.get("underlying") or "").upper() for s in strategies if s.get("underlying")})
        expiries = [date.fromisoformat(str(leg["expiry"])[:10]) for s in strategies for leg in s["legs"]
                    if leg.get("expiry")]
        entries = [e for e in (entry_of(s, payloads) for s in strategies) if e is not None]
        if not symbols or not expiries:
            return lambda: {"contract": er.CONTRACT, "symbols": {}, "reason": "no underlying or expiry on these legs"}
        return lambda: self.events(symbols, max(expiries), min(entries) if entries else now, now)

    def read(self, now: datetime | None = None) -> dict:
        now = now or self.book.clock.now()
        schedule, cfg = self.schedule_loader(), self.cfg_loader()
        view = self.book.view(now, schedule)
        singles = {leg["leg_key"]: leg for s in view["single_legs"] for leg in s["legs"]}
        ids = [leg["leg_ref"] for s in view["strategies"] + view["single_legs"] for leg in s["legs"]
               if leg["ref_kind"] == PERSONAL]
        with self.book.repo.connect() as conn:
            payloads = self.book.payloads(conn, ids)

        events = self._warm(now, schedule, view, payloads, self._events(view["strategies"], payloads, now))

        def joined(s: dict, risk: dict | None = None) -> dict:
            return {**s, "recognised": recognise(with_quantities(s["legs"], payloads)), "math": strategy_math(s["legs"], payloads, now, cfg=cfg, schedule=schedule,
                                               margin=self.kite.margin, charges=self.kite.charges,
                                               underlying=s.get("underlying"), events=risk,
                                               entry_at=entry_of(s, payloads) if risk is not None else None,
                                               day_range=self.day_range, last_close=self.last_close)}

        strategies = [joined(s, events) for s in view["strategies"]]
        single_legs = [joined(s) for s in view["single_legs"]]
        suggestions = []
        for s in view["suggestions"]:
            legs = []
            for key in s["leg_keys"]:
                pos = payloads.get(key.split(":", 1)[1])
                try:   # the leg in its suggested role (a protective hedge: BASE / PROTECTION)
                    legs.append(leg_of(pos, role=(s.get("roles") or {}).get(key, "SINGLE")) if pos else singles[key])
                except (ValueError, KeyError):
                    legs.append(singles.get(key) or {"leg_key": key})
            ok = all("instrument_type" in leg for leg in legs)
            structure = " + ".join(sl.exposure(leg) for leg in legs) if ok else None
            suggestions.append({**s, "legs": legs, "structure": structure, "recognised": recognise(with_quantities(legs, payloads)) if ok else None,
                                "math": strategy_math(legs, payloads, now, cfg=cfg, schedule=schedule, margin=None,
                                                      margin_reason=SUGGESTION_MARGIN,
                                                      underlying=s.get("underlying"),
                                                      last_close=self.last_close) if ok else
                                unavailable("a leg of this grouping cannot be read")})
        return {"as_of": _iso(now), "contract": sl.CONTRACT, "label": LABEL, "information_only": True,
                "margin_note": sm.MARGIN_NOTE, "strategies": strategies, "single_legs": single_legs,
                "suggestions": suggestions, "unreadable_legs": view["unreadable_legs"]}


def with_quantities(legs: list[dict], payloads: dict[str, dict]) -> list[dict]:
    """The legs with the quantity of the personal position each references (a stored strategy leg holds only its lots
    ratio): the classifier then compares real quantities, e.g. a base leg against the option that covers it."""
    out = []
    for leg in legs:
        pos = payloads.get(str(leg.get("leg_ref"))) if leg.get("ref_kind") == PERSONAL else None
        qty = parse_number((pos or {}).get("quantity"))
        out.append({**leg, "quantity": abs(qty)} if qty and not leg.get("quantity") else leg)
    return out


def recognise(legs: list[dict]) -> dict:
    """T-4069: the standard structure these legs form together (the ONE classifier research and Strategy ideas name
    theirs with, shared.contracts.structure_names): {id, name, view, loss, words, legs} or {id: None, why} (partly matched
    legs stay apart, never a near guess). Information only."""
    try:
        return sn.classify(legs)
    except (KeyError, TypeError, ValueError) as exc:   # a leg that cannot be read is said, never guessed
        return {"id": None, "name": None, "why": f"a leg could not be read ({type(exc).__name__})"}


def workbench_router(bench: Workbench) -> APIRouter:
    """The workbench read (owner-only: /api/trades/personal/ is in the web's owner-private list). Read-only."""
    router = APIRouter()

    @router.get(ROUTE)
    async def strategy_workbench(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict[str, Any]:
        """T-3811: ``account`` (a | b | both, the page's selector) keeps only those accounts' strategies, single legs and
        suggestions, and names them; none: every account's (the old answer)."""
        try:
            ids = account_scope(account) if account is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        body = await asyncio.to_thread(bench.read)
        return body if ids is None else for_accounts(body, ids)

    return router


def for_accounts(body: dict, ids: tuple[str, ...]) -> dict:
    """The workbench answer of the chosen accounts only (a strategy's ``account_id``; the primary account's rows carry
    none), with the accounts named. Pure."""
    mine = lambda s: (s.get("account_id") or "primary") in ids   # noqa: E731
    return {**body, **{k: [s for s in body.get(k) or [] if mine(s)] for k in ("strategies", "single_legs", "suggestions")},
            "accounts": [account_meta(a) for a in ids],
            "account_choices": [account_meta(a.id) for a in kite_session.ACCOUNTS]}   # the page's A / B / Both selector
