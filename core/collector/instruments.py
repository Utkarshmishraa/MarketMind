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
2026 list) is far above 3 x 3000, so the plan ranks it and the coverage record names what is NOT subscribed.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set

from shared.contracts.instrument_dump import day_dump, open_dump
from shared.contracts.kite_names import INDEX_SPOT_NAMES

KITE_CONNECTIONS_PER_KEY = 3          # Kite WebSocket doc above: "upto 3 websocket connections" per API key
FNO_EXCHANGE = "NFO"                  # the intended universe: NSE F&O. BSE F&O (BFO) is out of scope and reported so
OUT_OF_SCOPE = {"BFO": "BSE F&O (SENSEX / BANKEX contracts) is not part of the intended NSE F&O universe"}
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
def intended_universe(instruments: Iterable[Instrument], day: date) -> List[Instrument]:
    """Every NFO future and option whose expiry is on or after ``day`` (all strikes, all expiries): what MVP-004 means by
    the F&O universe. Cash underlyings and indices ride on the engine's own connection (collector.Universe)."""
    iso = day.isoformat()
    return [i for i in instruments if i.exchange == FNO_EXCHANGE and i.kind in ("FUT", "OPT") and i.expiry >= iso]


def _rank_key(spot: Mapping[str, float]):
    """Sort key of the plan: futures first; then options by expiry order within the underlying (nearest first) and
    by the strike's distance from the spot (ATM first; CE and PE of a strike together). With no spot the median strike
    of that expiry stands in. Ties: underlying, tradingsymbol (deterministic)."""
    def build(universe: Sequence[Instrument]):
        expiries: Dict[str, List[str]] = {}
        strikes: Dict[tuple, List[float]] = {}
        for i in universe:
            if i.kind == "OPT":
                expiries.setdefault(i.underlying, []).append(i.expiry)
                strikes.setdefault((i.underlying, i.expiry), []).append(float(i.strike or 0.0))
        order = {u: {e: n for n, e in enumerate(sorted(set(es)))} for u, es in expiries.items()}
        centre = {}
        for key, values in strikes.items():
            values = sorted(set(values))
            ref = spot.get(key[0])
            centre[key] = float(ref) if ref else values[len(values) // 2]
        distance_rank: Dict[tuple, Dict[float, int]] = {}
        for key, values in strikes.items():
            ranked = sorted(set(values), key=lambda s: (abs(s - centre[key]), s))
            distance_rank[key] = {s: n for n, s in enumerate(ranked)}

        def key(i: Instrument):
            if i.kind == "FUT":
                return (0, 0, 0, i.expiry, i.underlying, i.tradingsymbol)
            e = order[i.underlying][i.expiry]
            d = distance_rank[(i.underlying, i.expiry)][float(i.strike or 0.0)]
            return (1, e, d, "", i.underlying, i.tradingsymbol)
        return key
    return build


def plan(universe: Sequence[Instrument], held: Set[int], connections: int, per_connection: int,
         spot: Optional[Mapping[str, float]] = None) -> List[List[Instrument]]:
    """The extra connections' subscription lists: the intended universe minus what the engine's own connection holds,
    ranked (``_rank_key``) and cut into ``connections`` lists of at most ``per_connection`` each. Never more than Kite's
    3 connections per key in all (the engine's own is one of them) or 3000 instruments per connection."""
    connections = max(0, min(int(connections), KITE_CONNECTIONS_PER_KEY - 1))
    per_connection = max(0, min(int(per_connection), 3000))
    todo = [i for i in universe if i.token not in held]
    todo.sort(key=_rank_key(spot or {})(universe))
    room = connections * per_connection
    chosen = todo[:room]
    return [chosen[n * per_connection:(n + 1) * per_connection] for n in range(connections)
            if chosen[n * per_connection:(n + 1) * per_connection]]


def coverage(universe: Sequence[Instrument], subscribed: Set[int], received: Set[int], day: date,
             planned: int = 0, limits: Optional[dict] = None) -> dict:
    """The subscribed-vs-intended record. ``subscribed``: tokens a CONNECTED port holds now (never the plan);
    ``received``: tokens with at least one packet today. Gaps are named per (underlying, expiry), largest first."""
    intended = {i.token: i for i in universe}
    sub = {t for t in subscribed if t in intended}
    got = {t for t in received if t in intended}
    by_kind: Dict[str, dict] = {}
    groups: Dict[tuple, List[int]] = {}
    for token, inst in intended.items():
        row = by_kind.setdefault(inst.kind, {"intended": 0, "subscribed": 0, "received": 0})
        row["intended"] += 1
        row["subscribed"] += token in sub
        row["received"] += token in got
        if token not in sub:
            groups.setdefault((inst.underlying, inst.expiry, inst.kind), []).append(token)
    gaps = sorted(((u, e, k, len(t)) for (u, e, k), t in groups.items()), key=lambda g: (-g[3], g[0], g[1]))
    total = len(intended)
    return {"schema": "mm.capture_coverage.v1", "day": day.isoformat(), "exchange": FNO_EXCHANGE,
            "intended": total, "planned": int(planned), "subscribed": len(sub), "received": len(got),
            "not_subscribed": total - len(sub),
            "subscribed_pct": round(100.0 * len(sub) / total, 1) if total else None,
            "by_kind": by_kind,
            "gaps": [{"underlying": u, "expiry": e, "kind": k, "not_subscribed": n} for u, e, k, n in gaps[:GAP_ROWS]],
            "gap_groups": len(gaps), "out_of_scope": dict(OUT_OF_SCOPE), "limits": limits or {},
            "basis": "subscribed = held by a connected Kite WebSocket now (never the plan); received = at least one "
                     "packet today; intended = every NFO future and option of every live expiry"}


def index_spot_names() -> Dict[str, str]:
    """F&O root -> NSE index tradingsymbol (the one index-name home), for the plan's spot lookup."""
    return dict(INDEX_SPOT_NAMES)
