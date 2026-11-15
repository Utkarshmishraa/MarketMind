"""MVP-002 / MVP-006 (owner 11 Nov 2026): one canonical instrument identity, the intended F&O capture universe, the
subscription plan inside Kite's limits, and the subscribed-vs-intended coverage record. Pure: no Kite call, no clock.

Identity. Kite: "Exchanges may reuse instrument tokens for different derivative instruments after each expiry" and "it
is recommended to use a combination of exchange and tradingsymbol as the unique key" (Kite Connect v3 Market quotes and
instruments, https://kite.trade/docs/connect/v3/market-quotes/, retrieved 11 Nov 2026). So the canonical id is
``EXCHANGE:TRADINGSYMBOL`` and a token is resolved only against the instrument list OF THE SAME DAY. Every complete
daily list is kept by market-data (``instruments-<EXCHANGE>-<day>.csv[.gz]``, compressed, never deleted:
market_data.instrument_master.compress_old_dumps; versioned in instrument_master.sqlite3) and archived per day by
backtest.tools.kite_archive, so an expired contract stays resolvable; nothing here writes or overwrites a list.

Limits. "You can subscribe for up to 3000 instruments on a single WebSocket connection" and "Single API key can have
upto 3 websocket connections" (Kite Connect v3 WebSocket, https://kite.trade/docs/connect/v3/websocket/, retrieved
11 Nov 2026). The intended universe (every NFO future and option of every live expiry, 41 220 contracts in the 9 Nov
2026 list) is far above 3 x 3000, so the plan ranks it and the coverage record names what is NOT subscribed. The
order (owner 12 Nov 2026): index options near the money, then the most traded stocks' options near the money, then
futures (``tiers``); the money is the previous session's close, so the set is fixed for the day.

T-3531 / T-3515 (owner 14 Nov 2026): capture priority for the strategy engine, five classes in this order: 1 every leg
of every open personal position (``positions``), 2 the contracts the strategy engine is evaluating (``evaluating``, the
hook list the ideas service publishes), 3 near the money of the shortlisted underlyings (``index_near_atm``,
``stock_near_atm``) and (T-3586) every underlying's current- and next-month futures (``near_futures``), 4 wider strikes for spread wings and hedges (``wings``), 5 the rest by capacity (``futures``,
``other_options``). BSE F&O (BFO) contracts of every BSE index (T-3662: SENSEX, BANKEX, SENSEX50) are part of the intended
universe and rank as index underlyings (near the money first); their expiries, strikes and lots come only from the day's
BFO instrument list. BSE session hours are NOT in the one session owner (shared.session has no BSE segment and no primary
BSE source could be read on 14 Nov 2026), so a BFO contract is captured but never judged quiet or missing (fail closed,
``UNJUDGED``). The coverage record counts; it never claims complete capture.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from shared.contracts.instrument_dump import day_dump, open_dump
from shared.contracts.kite_names import INDEX_SPOT_NAMES
from shared.session import IST

KITE_CONNECTIONS_PER_KEY = 3          # Kite WebSocket doc above: "upto 3 websocket connections" per API key
KITE_INSTRUMENTS_PER_CONNECTION = 3000   # Kite WebSocket doc above: "up to 3000 instruments on a single WebSocket
                                         # connection" (re-read 14 Nov 2026 for T-3531)
FNO_EXCHANGE = "NFO"                  # NSE F&O: every future and option of every live expiry is intended
BFO_EXCHANGE = "BFO"                  # BSE F&O (owner 14 Nov 2026): the configured underlyings' futures and options
UNJUDGED = {"BFO": "BSE contracts are judged quiet only inside a verified BSE derivatives session (shared.session "
                   "bse_derivatives, from BSE notices and the SEBI circular of 15 Oct 2026: 3 Aug to 31 Dec 2026); on any "
                   "other day or time, and an expiring index contract after its own trading end, they are captured but "
                   "never judged quiet or missing"}
GAP_ROWS = 40                         # coverage record: the largest uncovered (underlying, expiry) groups listed


@dataclass(frozen=True)
class Instrument:
    """One contract as Kite listed it on one day. ``instrument_id`` is the canonical identity (exchange:tradingsymbol)."""
    instrument_id: str
    token: int
    exchange: str
    segment: str
    tradingsymbol: str
    underlying: str
    kind: str                         # INDEX | EQ | FUT | OPT | OTHER
    expiry: str                       # YYYY-MM-DD, '' for a cash instrument
    strike: Optional[float]
    option_type: Optional[str]        # CE | PE for an option
    lot_size: int
    tick_size: float

    def as_row(self) -> dict:
        return asdict(self)


def instrument_id(exchange: str, tradingsymbol: str) -> str:
    """The canonical identity: Kite's own recommended unique key (exchange + tradingsymbol), upper-case."""
    return f"{str(exchange).strip().upper()}:{str(tradingsymbol).strip().upper()}"


def _num(value, cast, default):
    try:
        return cast(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def kind_of(segment: str, instrument_type: str) -> str:
    itype = (instrument_type or "").upper()
    if (segment or "").upper() == "INDICES":
        return "INDEX"
    if itype in ("CE", "PE"):
        return "OPT"
    if itype == "FUT":
        return "FUT"
    if itype == "EQ":
        return "EQ"
    return "OTHER"


def from_master_row(row: Mapping[str, str]) -> Optional[Instrument]:
    """An Instrument from one row of Kite's instrument CSV (columns instrument_token, tradingsymbol, name, expiry, strike,
    tick_size, lot_size, instrument_type, segment, exchange); None for a row without a token or symbol."""
    token = _num(row.get("instrument_token"), int, None)
    symbol = (row.get("tradingsymbol") or "").strip()
    exchange = (row.get("exchange") or "").strip().upper()
    if token is None or not symbol or not exchange:
        return None
    kind = kind_of(row.get("segment") or "", row.get("instrument_type") or "")
    itype = (row.get("instrument_type") or "").upper()
    return Instrument(
        instrument_id=instrument_id(exchange, symbol), token=token, exchange=exchange,
        segment=(row.get("segment") or "").strip(), tradingsymbol=symbol,
        underlying=(row.get("name") or "").strip().strip('"') or symbol, kind=kind,
        expiry=(row.get("expiry") or "").strip(),
        strike=_num(row.get("strike"), float, None) if kind == "OPT" else None,
        option_type=itype if kind == "OPT" else None,
        lot_size=_num(row.get("lot_size"), int, 0), tick_size=_num(row.get("tick_size"), float, 0.0))


def read_master(path: Path) -> List[Instrument]:
    """Every instrument of one daily list (plain or gzip CSV, judged by content)."""
    with open_dump(path) as handle:
        return [i for i in (from_master_row(r) for r in csv.DictReader(handle)) if i is not None]


class IdentityBook:
    """token -> Instrument for ONE day, from that day's lists (point in time: a token reused after an expiry resolves to
    the contract listed on the day of the event). ``source`` names the lists used; ``missing`` the exchanges without one."""

    def __init__(self, day: date, instruments: Iterable[Instrument], source: Dict[str, str], missing: Sequence[str]):
        self.day = day
        self.by_token: Dict[int, Instrument] = {}
        for inst in instruments:
            self.by_token.setdefault(inst.token, inst)
        self.source = dict(source)
        self.missing = list(missing)

    def get(self, token: int) -> Optional[Instrument]:
        return self.by_token.get(int(token))

    @classmethod
    def for_day(cls, cache_dir: Optional[Path], day: date, exchanges: Sequence[str] = ("NSE", "NFO", "BFO", "BSE")
                ) -> "IdentityBook":
        """The day's own lists from market-data's cache. A day without its list falls back to the NEWEST EARLIER list
        (named in ``source`` as such, never as the day's own); an exchange with no list at all is ``missing``."""
        found: List[Instrument] = []
        source: Dict[str, str] = {}
        missing: List[str] = []
        for exchange in exchanges:
            path = day_dump(cache_dir, exchange, day) if cache_dir else None
            label = "same_day"
            if path is None and cache_dir and Path(cache_dir).is_dir():
                earlier = sorted(p for p in Path(cache_dir).glob(f"instruments-{exchange}-*.csv*")
                                 if p.name.split("-", 2)[-1][:10] < day.isoformat() and "early" not in p.name)
                if earlier:
                    path, label = earlier[-1], f"earlier_day:{earlier[-1].name.split('-', 2)[-1][:10]}"
            if path is None:
                missing.append(exchange)
                continue
            found.extend(read_master(path))
            source[exchange] = label
        return cls(day, found, source, missing)


# --- the intended universe and the plan ---------------------------------------------------------------------------------
def intended_universe(instruments: Iterable[Instrument], day: date,
                      bfo_underlyings: Sequence[str] = ()) -> List[Instrument]:
    """Every NFO future and option whose expiry is on or after ``day`` (all strikes, all expiries): what MVP-004 means by
    the F&O universe; plus (owner 14 Nov 2026) every BFO future and option of ``bfo_underlyings`` (T-3662: every BSE
    index of kite_names, SENSEX, BANKEX, SENSEX50).
    Expiry, strike and lot are the day's instrument list's own (never a constant). Cash underlyings and indices ride on
    the engine's own connection (collector.Universe)."""
    iso = day.isoformat()
    bse = {str(u).strip().upper() for u in bfo_underlyings}
    return [i for i in instruments if i.kind in ("FUT", "OPT") and i.expiry >= iso and (
        i.exchange == FNO_EXCHANGE or (i.exchange == BFO_EXCHANGE and i.underlying.upper() in bse))]


@dataclass(frozen=True)
class PlanRules:
    """The extra connections' order (owner 12 Nov 2026, near the money first), from ``capture`` of signal_engine.yaml:
    index options of the ``index_expiries`` nearest expiries, ``index_strikes`` listed strikes each side of the money;
    then the ``stock_underlyings`` stocks of highest traded value, their ``stock_expiries`` nearest expiries,
    ``stock_strikes`` listed strikes each side; then every future; then any room left takes the remaining options."""
    index_expiries: int
    index_strikes: int
    stock_underlyings: int
    stock_expiries: int
    stock_strikes: int
    index_wing_strikes: int = 0       # T-3531 class 4: listed strikes each side kept for spread wings and hedges
    stock_wing_strikes: int = 0
    future_months: int = 0            # T-3586: each underlying's nearest futures expiries pinned in class 3 (0 = none)


TIERS = ("positions", "evaluating", "index_near_atm", "stock_near_atm", "near_futures", "wings", "futures",
         "other_options")
# T-3531 (owner 14 Nov 2026): the five capture classes, in priority order, and the tiers each holds. T-3586: the
# current- and next-month futures (``near_futures``) sit in class 3 with near the money, ahead of the wings: at 8,700
# slots near the money and the wings filled every slot and no future of any index or stock was captured.
CLASSES = {"positions": 1, "evaluating": 2, "index_near_atm": 3, "stock_near_atm": 3, "near_futures": 3, "wings": 4,
           "futures": 5, "other_options": 5}
BANDS = ("near", "wings", "far", "future")
# T-3579: the rotating share of the capture slots. Classes 1-3 (positions, evaluated contracts, near the money) are
# pinned and never give up a slot; the rotating slots come off the end of the plan (classes 4-5) and go, each session
# day, to the contracts of the remainder captured longest ago (never first), so every contract the slots cannot hold
# is captured on some session days. Planned once each morning: the set never moves inside a session.
ROTATION = "rotation"
PINNED_TIERS = ("positions", "evaluating", "index_near_atm", "stock_near_atm", "near_futures")


def _rings(universe: Sequence[Instrument], spot: Mapping[str, float]) -> Dict[tuple, Dict[float, int]]:
    """(underlying, expiry) -> {strike: listed strikes away from the money}. The money is the listed strike nearest
    the underlying's previous close (``spot``); with no close the median listed strike stands in."""
    strikes: Dict[tuple, Set[float]] = {}
    for i in universe:
        if i.kind == "OPT":
            strikes.setdefault((i.underlying, i.expiry), set()).add(float(i.strike or 0.0))
    out: Dict[tuple, Dict[float, int]] = {}
    for key, values in strikes.items():
        ordered = sorted(values)
        ref = spot.get(key[0])
        centre = float(ref) if ref else ordered[len(ordered) // 2]
        atm = min(range(len(ordered)), key=lambda n: (abs(ordered[n] - centre), ordered[n]))
        out[key] = {s: abs(n - atm) for n, s in enumerate(ordered)}
    return out


def bands(universe: Sequence[Instrument], rules: PlanRules, spot: Optional[Mapping[str, float]] = None
          ) -> Dict[int, str]:
    """token -> strike band (BANDS) for the coverage record: ``near`` within the near-the-money strikes (the index or
    the stock rule), ``wings`` within the wing strikes, ``far`` beyond, ``future`` for a future. Strike geometry only."""
    rings = _rings(universe, dict(spot or {}))
    out: Dict[int, str] = {}
    for i in universe:
        if i.kind != "OPT":
            out[i.token] = "future"
            continue
        ring = rings[(i.underlying, i.expiry)][float(i.strike or 0.0)]
        index = i.underlying in INDEX_SPOT_NAMES
        near = rules.index_strikes if index else rules.stock_strikes
        wing = max(near, rules.index_wing_strikes if index else rules.stock_wing_strikes)
        out[i.token] = "near" if ring <= near else "wings" if ring <= wing else "far"
    return out


def tiers(universe: Sequence[Instrument], held: Set[int], rules: PlanRules,
          spot: Optional[Mapping[str, float]] = None,
          traded_value: Optional[Mapping[str, float]] = None,
          positions: Iterable[int] = (), evaluating: Iterable[int] = ()) -> Dict[str, List[Instrument]]:
    """The intended universe minus what the engine's connection holds, as ordered candidate lists per tier (TIERS).
    T-3531: class 1 ``positions`` (every leg of an open personal position: the ``positions`` tokens) and class 2
    ``evaluating`` (the strategy engine's hook list) come before everything else, nearer expiry first. Inside a
    near-the-money tier the order is ring by ring (the at-the-money strike of every underlying, then one strike away,
    ...; CE and PE of a strike together), nearer expiry first, then the underlying's rank: indices in the one index-name
    order (shared.contracts.kite_names; BSE's SENSEX and BANKEX among them), stocks by the previous session's traded
    value (highest first; stocks without one after, by name). ``wings``: the same expiries and underlyings, the strikes
    beyond near the money up to the wing strikes, ring by ring, indices first. T-3586 ``near_futures``: each
    underlying's ``future_months`` nearest futures expiries (current month first), indices before stocks, stocks by
    traded value; the later futures stay in ``futures``. Deterministic for the same day's list and the same previous
    close."""
    spot, traded_value = dict(spot or {}), dict(traded_value or {})
    first = {int(t) for t in positions}
    second = {int(t) for t in evaluating} - first
    index_roots = list(INDEX_SPOT_NAMES)
    expiries: Dict[str, Set[str]] = {}
    for i in universe:
        if i.kind == "OPT":
            expiries.setdefault(i.underlying, set()).add(i.expiry)
    expiry_no = {u: {e: n for n, e in enumerate(sorted(es))} for u, es in expiries.items()}
    fut_expiries: Dict[str, Set[str]] = {}
    for i in universe:
        if i.kind == "FUT":
            fut_expiries.setdefault(i.underlying, set()).add(i.expiry)
    fut_no = {u: {e: n for n, e in enumerate(sorted(es))} for u, es in fut_expiries.items()}
    stocks = sorted((u for u in set(expiries) | set(fut_expiries) if u not in INDEX_SPOT_NAMES),
                    key=lambda u: (traded_value.get(u) is None, -(traded_value.get(u) or 0.0), u))
    stock_rank = {u: n for n, u in enumerate(stocks[: max(0, int(rules.stock_underlyings))])}
    every_stock = {u: n for n, u in enumerate(stocks)}
    rings = _rings(universe, spot)
    out: Dict[str, List[tuple]] = {t: [] for t in TIERS}
    for i in universe:
        if i.token in held:
            continue
        if i.token in first or i.token in second:
            out["positions" if i.token in first else "evaluating"].append(((i.expiry, i.instrument_id), i))
            continue
        if i.kind == "FUT":
            f = fut_no[i.underlying][i.expiry]
            if f < rules.future_months:
                rank = (0, index_roots.index(i.underlying)) if i.underlying in INDEX_SPOT_NAMES                     else (1, every_stock[i.underlying])
                out["near_futures"].append(((f, *rank, i.tradingsymbol), i))
            else:
                out["futures"].append(((i.expiry, i.underlying, i.tradingsymbol), i))
            continue
        e = expiry_no[i.underlying][i.expiry]
        ring = rings[(i.underlying, i.expiry)][float(i.strike or 0.0)]
        index = i.underlying in INDEX_SPOT_NAMES
        if index and e < rules.index_expiries and ring <= rules.index_strikes:
            out["index_near_atm"].append(((ring, e, index_roots.index(i.underlying), i.tradingsymbol), i))
        elif i.underlying in stock_rank and e < rules.stock_expiries and ring <= rules.stock_strikes:
            out["stock_near_atm"].append(((ring, e, stock_rank[i.underlying], i.tradingsymbol), i))
        elif index and e < rules.index_expiries and ring <= rules.index_wing_strikes:
            out["wings"].append(((ring, e, 0, index_roots.index(i.underlying), i.tradingsymbol), i))
        elif i.underlying in stock_rank and e < rules.stock_expiries and ring <= rules.stock_wing_strikes:
            out["wings"].append(((ring, e, 1, stock_rank[i.underlying], i.tradingsymbol), i))
        else:
            out["other_options"].append(((e, ring, i.underlying, i.tradingsymbol), i))
    return {t: [i for _, i in sorted(rows, key=lambda r: r[0])] for t, rows in out.items()}


def plan(universe: Sequence[Instrument], held: Set[int], connections: int, per_connection: int, rules: PlanRules,
         spot: Optional[Mapping[str, float]] = None,
         traded_value: Optional[Mapping[str, float]] = None, positions: Iterable[int] = (),
         evaluating: Iterable[int] = ()) -> List[List[Instrument]]:
    """The extra connections' subscription lists: the tiers (``tiers``) in TIERS order, cut into ``connections`` lists
    of at most ``per_connection`` each. Never more than Kite's 3 connections per key in all (the engine's own is one of
    them) or 3000 instruments per connection."""
    return cut(tiers(universe, held, rules, spot, traded_value, positions, evaluating), connections, per_connection)


def cut(ranked: Mapping[str, Sequence[Instrument]], connections: int, per_connection: int) -> List[List[Instrument]]:
    """The tiers in TIERS order cut into at most Kite's 2 extra connections of at most 3000 each (the one-key case of
    ``split``)."""
    return split(ranked, connections, 0, per_connection)[0]


def split(ranked: Mapping[str, Sequence[Instrument]], engine_connections: int, other_connections: int,
          per_connection: int) -> Tuple[List[List[Instrument]], List[List[Instrument]]]:
    """T-3408 (two Kite keys): (the engine key's extra lists, the other key's lists). The tiers in TIERS order go first
    to the engine's key (at most 2 extra connections: its own connection is the third), the rest in the same order to
    the other key (at most 3). Kite: 3 connections per API key, 3000 instruments each
    (https://kite.trade/docs/connect/v3/websocket/, retrieved 2026-11-12). Every contract is on at most ONE list, so
    no contract is ever subscribed on both keys; the best-ranked contracts sit on the key the engine proved logged in."""
    engine = max(0, min(int(engine_connections), KITE_CONNECTIONS_PER_KEY - 1))
    other = max(0, min(int(other_connections), KITE_CONNECTIONS_PER_KEY))
    per = max(0, min(int(per_connection), KITE_INSTRUMENTS_PER_CONNECTION))
    todo = [i for t in (*TIERS, ROTATION) for i in ranked.get(t, ())]
    lists = [todo[n * per:(n + 1) * per] for n in range(engine + other)]
    return [x for x in lists[:engine] if x], [x for x in lists[engine:] if x]


def rotate(ranked: Mapping[str, Sequence[Instrument]], slots: int, share: float, last: Mapping[str, str],
           day: date) -> Tuple[Dict[str, List[Instrument]], dict, Dict[str, str]]:
    """T-3579: (the plan order with today's rotating window, the rotation facts, the updated ledger).

    ``slots``: every capture slot of the extra connections (both keys). When the ranked contracts fit, nothing rotates.
    Otherwise ``round(slots x share)`` slots (never a pinned class 1-3 slot: at most ``slots`` minus the pinned
    contracts) leave the end of the plan and take the remainder's contracts least recently rotated in: never rotated
    first, then by the oldest ``last`` day (instrument id -> ISO session day), then plan order. A contract already
    rotated in on ``day`` comes first, so a restart in the session plans the same window. The ledger keeps only the
    contracts still in the remainder today (an expired contract leaves it)."""
    order = [i for t in TIERS for i in ranked.get(t, ())]
    slots = max(0, int(slots))
    pinned = sum(len(ranked.get(t, ())) for t in PINNED_TIERS)
    iso = day.isoformat()
    want = 0 if len(order) <= slots else min(int(round(slots * max(0.0, float(share)))), max(0, slots - pinned))
    keep = order[: slots - want] if len(order) > slots else order
    pool = order[len(keep):]
    seen = {i.instrument_id: str(last.get(i.instrument_id) or "") for i in pool}
    pos = {i.token: n for n, i in enumerate(pool)}
    picked = sorted(pool, key=lambda i: (seen[i.instrument_id] != iso, seen[i.instrument_id] != "",
                                         seen[i.instrument_id], pos[i.token]))[:want]
    ledger = {k: v for k, v in seen.items() if v}
    ledger.update({i.instrument_id: iso for i in picked})
    chosen = {i.token for i in picked}
    kept = {i.token for i in keep}
    out: Dict[str, List[Instrument]] = {t: [i for i in ranked.get(t, ()) if i.token in kept] for t in TIERS}
    out[ROTATION] = [i for i in pool if i.token in chosen]
    rotated_before = sum(1 for i in pool if seen[i.instrument_id])
    facts = {"day": iso, "share": float(share), "slots": want, "pool": len(pool), "today": len(out[ROTATION]),
             "never_rotated": len(pool) - rotated_before - sum(1 for i in picked if not seen[i.instrument_id]),
             "oldest_day": min((v for v in ledger.values()), default=None),
             "cycle_sessions": -(-len(pool) // want) if want else None,
             "tokens": [i.token for i in out[ROTATION]]}
    return out, facts, ledger


def classify(universe: Sequence[Instrument], held: Set[int], ranked: Mapping[str, Sequence[Instrument]],
             lists: Sequence[Sequence[Instrument]], other_lists: Sequence[Sequence[Instrument]] = (),
             positions: Iterable[int] = ()) -> Dict[int, dict]:
    """T-3515: every intended contract's place in the plan: ``tier`` (TIERS, or ``engine`` for one the engine's own
    connection holds), ``capture_class`` 1-5 (a position leg is class 1 wherever it sits), ``where`` (``engine``,
    ``extra-<n>``, ``other-key-<n>``, or None when the plan leaves it out) and ``planned``."""
    tier_of = {i.token: t for t in TIERS for i in ranked.get(t, ())}
    legs = {int(t) for t in positions}
    where: Dict[int, str] = {}
    for n, rows in enumerate(lists):
        where.update({i.token: f"extra-{n + 1}" for i in rows})
    for n, rows in enumerate(other_lists):
        where.update({i.token: f"other-key-{n + 1}" for i in rows})
    out: Dict[int, dict] = {}
    for i in universe:
        tier = "engine" if i.token in held else tier_of.get(i.token, "other_options")
        spot = "engine" if i.token in held else where.get(i.token)
        out[i.token] = {"tier": tier, "capture_class": 1 if i.token in legs else CLASSES.get(tier, 5),
                        "where": spot, "planned": spot is not None}
    return out


def tier_tokens(ranked: Mapping[str, Sequence[Instrument]]) -> Dict[str, List[int]]:
    """tier -> candidate tokens in plan order (what the coverage record counts per tier)."""
    return {t: [i.token for i in ranked.get(t, ())] for t in TIERS}


def _tier_view(universe: Sequence[Instrument], tier_map: Mapping[str, Sequence[int]], planned: Set[int],
               subscribed: Set[int]) -> Dict[str, dict]:
    by_token = {i.token: i for i in universe}
    out: Dict[str, dict] = {}
    for tier in TIERS:
        tokens = [t for t in tier_map.get(tier, ()) if t in by_token]
        left = [by_token[t] for t in tokens if t not in planned]
        names: List[str] = []
        for inst in left:
            if inst.underlying not in names:
                names.append(inst.underlying)
        out[tier] = {"candidates": len(tokens), "planned": len(tokens) - len(left),
                     "subscribed": sum(t in subscribed for t in tokens), "not_planned": len(left),
                     "not_planned_underlyings": names[:GAP_ROWS], "not_planned_underlying_count": len(names)}
    return out


def coverage(universe: Sequence[Instrument], subscribed: Set[int], received: Set[int], day: date,
             planned: int = 0, limits: Optional[dict] = None, tier_map: Optional[Mapping[str, Sequence[int]]] = None,
             planned_tokens: Optional[Set[int]] = None, band_map: Optional[Mapping[int, str]] = None,
             last_seen: Optional[Mapping[int, float]] = None, full: bool = False,
             rotation: Optional[Mapping] = None) -> dict:
    """The subscribed-vs-intended record. ``subscribed``: tokens a CONNECTED port holds now (never the plan);
    ``received``: tokens with at least one packet today (``seen``). Gaps are named per (underlying, expiry), largest
    first. ``tier_map`` (tier -> candidate tokens): per tier the candidates, planned, subscribed and what was NOT planned
    (the count and the underlyings left out, in plan order). T-3515: ``band_map`` (token -> BANDS) adds ``bands`` (per
    exchange and strike band: intended, planned, subscribed, seen) and ``by_exchange``; ``full`` (the stored record)
    adds ``groups`` per exchange / underlying / expiry / band with the last time a contract of it was seen
    (``last_seen``: token -> epoch) and the ``contracts`` subscribed and seen by canonical id. A count, never a claim
    of complete capture. T-3579: ``rotation`` (``rotate``'s facts) adds ``rotation``: the rotating slots, the remainder
    they rotate through, today's window and how much of it is subscribed and seen; ``full`` lists its contracts."""
    intended = {i.token: i for i in universe}
    sub = {t for t in subscribed if t in intended}
    got = {t for t in received if t in intended}
    plan_set = set(planned_tokens or ())
    seen_at = dict(last_seen or {})
    by_kind: Dict[str, dict] = {}
    by_exchange: Dict[str, dict] = {}
    band_rows: Dict[tuple, dict] = {}
    group_rows: Dict[tuple, dict] = {}
    groups: Dict[tuple, List[int]] = {}
    for token, inst in intended.items():
        row = by_kind.setdefault(inst.kind, {"intended": 0, "subscribed": 0, "received": 0})
        row["intended"] += 1
        row["subscribed"] += token in sub
        row["received"] += token in got
        ex = by_exchange.setdefault(inst.exchange, {"intended": 0, "subscribed": 0, "received": 0})
        ex["intended"] += 1
        ex["subscribed"] += token in sub
        ex["received"] += token in got
        if token not in sub:
            groups.setdefault((inst.underlying, inst.expiry, inst.kind), []).append(token)
        if band_map is not None:
            band = band_map.get(token, "far")
            facts = [band_rows.setdefault((inst.exchange, band), {"intended": 0, "planned": 0, "subscribed": 0,
                                                                  "seen": 0})]
            if full:
                facts.append(group_rows.setdefault((inst.exchange, inst.underlying, inst.expiry, band), {
                    "intended": 0, "planned": 0, "subscribed": 0, "seen": 0, "last_seen_epoch": None}))
            for f in facts:
                f["intended"] += 1
                f["planned"] += token in plan_set or token in sub
                f["subscribed"] += token in sub
                f["seen"] += token in got
            if full and token in got and token in seen_at:
                g = facts[-1]
                g["last_seen_epoch"] = max(g["last_seen_epoch"] or 0.0, float(seen_at[token]))
    gaps = sorted(((u, e, k, len(t)) for (u, e, k), t in groups.items()), key=lambda g: (-g[3], g[0], g[1]))
    total = len(intended)
    exchanges = sorted(by_exchange) or [FNO_EXCHANGE]
    out = {"schema": "mm.capture_coverage.v2", "day": day.isoformat(), "exchanges": exchanges,
           "intended": total, "planned": int(planned), "subscribed": len(sub), "received": len(got),
           "not_subscribed": total - len(sub),
           "subscribed_pct": round(100.0 * len(sub) / total, 1) if total else None,
           "by_kind": by_kind, "by_exchange": by_exchange,
           "bands": [{"exchange": e, "band": b, **v} for (e, b), v in
                     sorted(band_rows.items(), key=lambda kv: (kv[0][0], BANDS.index(kv[0][1])))],
           "gaps": [{"underlying": u, "expiry": e, "kind": k, "not_subscribed": n} for u, e, k, n in gaps[:GAP_ROWS]],
           "gap_groups": len(gaps),
           "tiers": _tier_view(universe, tier_map, plan_set, sub) if tier_map is not None else {},
           "unjudged": {e: UNJUDGED[e] for e in exchanges if e in UNJUDGED}, "limits": limits or {},
           "complete": False,
           "basis": "subscribed = held by a connected Kite WebSocket now (never the plan); received (seen) = at least "
                    "one packet today; intended = every NFO future and option of every live expiry and the BFO "
                    "futures and options of the configured BSE underlyings. A count of what was captured, never a "
                    "claim that the market was captured completely"}
    if rotation:
        window = [t for t in rotation.get("tokens") or () if t in intended]
        out["rotation"] = {k: v for k, v in rotation.items() if k != "tokens"}
        out["rotation"].update(subscribed=sum(t in sub for t in window), seen=sum(t in got for t in window),
                               basis="pinned: positions, evaluated contracts, near the money; the rotating slots take "
                                     "the rest, least recently captured first, one window per session day")
    if full:
        out["groups"] = [{"exchange": e, "underlying": u, "expiry": x, "band": b, **v,
                          "last_seen": (datetime.fromtimestamp(v["last_seen_epoch"], IST).isoformat(timespec="seconds")
                                        if v["last_seen_epoch"] else None)}
                         for (e, u, x, b), v in sorted(group_rows.items(),
                                                       key=lambda kv: (kv[0][0], kv[0][1], kv[0][2],
                                                                       BANDS.index(kv[0][3])))]
        out["contracts"] = {"subscribed": sorted(intended[t].instrument_id for t in sub),
                            "seen": sorted(intended[t].instrument_id for t in got)}
        if rotation:
            out["contracts"]["rotated"] = sorted(intended[t].instrument_id for t in rotation.get("tokens") or ()
                                                 if t in intended)
    return out


def resolve_ids(universe: Sequence[Instrument], ids: Iterable[str]) -> List[int]:
    """Canonical ``EXCHANGE:SYMBOL`` ids -> the day's tokens, in the given order (an id not in the day's universe is
    left out: an expired or unknown contract is never guessed)."""
    by_id = {i.instrument_id: i.token for i in universe}
    out: List[int] = []
    for raw in ids:
        token = by_id.get(str(raw).strip().upper())
        if token is not None and token not in out:
            out.append(token)
    return out


def index_spot_names() -> Dict[str, str]:
    """F&O root -> NSE index tradingsymbol (the one index-name home), for the plan's spot lookup."""
    return dict(INDEX_SPOT_NAMES)
