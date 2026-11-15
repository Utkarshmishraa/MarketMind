"""T-3553 (owner 14 Nov 2026: the multi-leg strategy platform): the fill of a MULTI-LEG PACKAGE over recorded order
books. SIMULATED, paper, decision support only: MarketMind never places, modifies or cancels an order, and nothing here
builds one.

* **Synchronised snapshot.** Each leg's book is a recorded ``execution.Quote`` (raw capture full-mode depth, five levels
  a side). The package is priced at the FIRST common moment ``T`` from the decision time up to ``sync.window_seconds``
  later (``T`` = the decision time or a recorded quote time of any leg) at which every leg has a book recorded at or
  before ``T`` (never one after it: no look-ahead) and the oldest of those books is at most ``sync.max_skew_ms`` before
  ``T``. The skew used is reported with the limit. No such moment = ``INCOMPLETE_LEG_DATA``: a missing or stale leg
  quote is never interpolated, carried forward past the skew or replaced by a model price.
* **Leg-by-leg fills consuming depth.** In ``fill.leg_order`` (BUY_FIRST: the bought legs, then the sold ones; or as
  given), each leg is a marketable limit at its touch +/- ``fill.limit_ticks`` ticks for ``units x ratio`` whole lots,
  walking the levels of its side (``execution.fill_from_book``: the one depth walk); a later leg on the same contract
  sees only the depth left. A leg that fills fewer lots cuts the units every later leg asks for, so the package keeps its
  ratios.
* **States.** ``FILLED`` every unit, every leg; ``PARTIALLY_FILLED`` some lots filled but not every unit, with the
  completed units and each leg's lots beyond them (``unhedged``: the legged exposure the replay would be left holding);
  ``NO_FILL`` no lot of any leg; ``INCOMPLETE_LEG_DATA`` no synchronised snapshot (reason named). Incomplete packages are
  counted apart and never enter fill statistics.

The skew limit, the search window, the limit ticks and the leg order are UNCALIBRATED house conventions
(config/package_fill.yaml, settings registry ``rules.package_fill_*``).
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from backtest.research.execution import Quote, fill_from_book

CONFIG = Path(__file__).resolve().parents[2] / "config" / "package_fill.yaml"
FILLED, PARTIAL, NO_FILL, INCOMPLETE = "FILLED", "PARTIALLY_FILLED", "NO_FILL", "INCOMPLETE_LEG_DATA"
STATES = (FILLED, PARTIAL, NO_FILL, INCOMPLETE)
LEG_ORDERS = ("BUY_FIRST", "AS_GIVEN")
SIGN = {"BUY": 1, "SELL": -1}
CALIBRATION = "UNCALIBRATED"


class ConfigError(ValueError):
    """config/package_fill.yaml breaks a rule of its own header."""


def load_config(path: Path | None = None) -> dict:
    from config_cache import parse_yaml
    source = Path(path or CONFIG)
    cfg = parse_yaml(source.read_bytes(), str(source)) or {}
    check_config(cfg)
    return cfg


def check_config(cfg: dict) -> None:
    sync, fill = cfg.get("sync") or {}, cfg.get("fill") or {}
    if not float(sync.get("max_skew_ms", -1)) >= 0 or not float(sync.get("window_seconds", 0)) > 0:
        raise ConfigError("sync.max_skew_ms >= 0 and sync.window_seconds > 0 are required")
    if not int(fill.get("limit_ticks", -1)) >= 0 or fill.get("leg_order") not in LEG_ORDERS:
        raise ConfigError(f"fill.limit_ticks >= 0 and fill.leg_order one of {LEG_ORDERS} are required")


@dataclass(frozen=True)
class PackageLeg:
    key: str            # the contract's identity as of that day ("NFO:NIFTY26NOV24000CE")
    side: str           # BUY / SELL
    ratio: int          # lots of this leg per package unit
    lot_size: float     # the contract's lot size in force that day
    tick: float         # the contract's tick size


def _latest(quotes: list[Quote], times: list[datetime], at: datetime) -> Quote | None:
    i = bisect.bisect_right(times, at) - 1
    return quotes[i] if i >= 0 else None


def synchronise(legs: list[PackageLeg], books: dict[str, list[Quote]], start: datetime, cfg: dict) -> dict:
    """The first synchronised snapshot (module docstring): {"at", "skew_ms", "books": {key: Quote}} or
    {"state": INCOMPLETE_LEG_DATA, "reason"}."""
    max_skew = timedelta(milliseconds=float(cfg["sync"]["max_skew_ms"]))
    end = start + timedelta(seconds=float(cfg["sync"]["window_seconds"]))
    series = {}
    for leg in legs:
        quotes = sorted(books.get(leg.key) or [], key=lambda q: q.at)
        series[leg.key] = (quotes, [q.at for q in quotes])
    missing = [leg.key for leg in legs if not any(q.at <= end for q in series[leg.key][0])]
    if missing:
        return {"state": INCOMPLETE, "reason": "no recorded book for " + ", ".join(missing) + " by the window's end"}
    moments = sorted({start, *(q.at for quotes, _t in series.values() for q in quotes if start <= q.at <= end)})
    best = None
    for at in moments:
        snap = {k: _latest(quotes, times, at) for k, (quotes, times) in series.items()}
        if any(q is None for q in snap.values()):
            continue
        skew = at - min(q.at for q in snap.values())
        if skew <= max_skew:
            return {"at": at, "skew_ms": round(skew / timedelta(milliseconds=1), 3), "books": snap}
        best = skew if best is None else min(best, skew)
    why = (f"the legs' books were never within {max_skew / timedelta(milliseconds=1):g} ms of one moment "
           f"(closest {best / timedelta(milliseconds=1):g} ms)") if best is not None else "no moment with every leg's book"
    return {"state": INCOMPLETE, "reason": why}


def ordered(legs: list[PackageLeg], cfg: dict) -> list[PackageLeg]:
    """The legs in fill order (``fill.leg_order``): the order of ``fill_package``'s leg rows."""
    return sorted(legs, key=lambda leg: leg.side != "BUY") if cfg["fill"]["leg_order"] == "BUY_FIRST" else list(legs)


def fill_package(legs: list[PackageLeg], snapshot: dict, units: int, cfg: dict) -> dict:
    """Leg-by-leg fills of ``units`` package units on one synchronised snapshot (module docstring)."""
    ticks = int(cfg["fill"]["limit_ticks"])
    order = ordered(legs, cfg)
    left = {k: {"BUY": q.asks, "SELL": q.bids} for k, q in snapshot["books"].items()}
    target, rows = units, []
    for leg in order:
        want = target * leg.ratio
        levels = left[leg.key][leg.side]
        touch = (min if leg.side == "BUY" else max)((px for px, _q in levels), default=None)
        if touch is None or want == 0:
            filled, avg = 0, None
            limit = None
        else:
            limit = round(touch + SIGN[leg.side] * ticks * leg.tick, 6)
            filled, avg, rest = fill_from_book(levels, limit, leg.lot_size, want, leg.side)
            left[leg.key][leg.side] = rest
        rows.append({"key": leg.key, "side": leg.side, "ratio": leg.ratio, "wanted_lots": want, "filled_lots": filled,
                     "touch": touch, "limit": limit, "avg_price": None if avg is None else round(avg, 4),
                     "state": FILLED if want and filled == want else NO_FILL if filled == 0 else PARTIAL,
                     "why": None if touch is not None else f"no {'offer' if leg.side == 'BUY' else 'bid'} in the book"})
        target = min(target, filled // leg.ratio)
    done = target
    unhedged = [{"key": r["key"], "side": r["side"], "lots": r["filled_lots"] - done * r["ratio"]}
                for r in rows if r["filled_lots"] > done * r["ratio"]]
    any_lot = any(r["filled_lots"] for r in rows)
    state = FILLED if done == units and not unhedged else PARTIAL if any_lot else NO_FILL
    by = {leg.key: leg for leg in legs}
    net = None
    if done:
        # rupees paid per package unit at the fills (a debit is positive, a credit negative)
        net = round(sum(SIGN[r["side"]] * r["avg_price"] * r["ratio"] * by[r["key"]].lot_size for r in rows), 2)
    depth_cost = round(sum(SIGN[r["side"]] * (r["avg_price"] - r["touch"]) * r["filled_lots"] * by[r["key"]].lot_size
                           for r in rows if r["avg_price"] is not None), 2)
    return {"state": state, "units_wanted": units, "units_filled": done, "legs": rows, "unhedged": unhedged,
            "net_per_unit": net, "depth_cost_rupees": depth_cost}


def replay(legs: list[PackageLeg], books: dict[str, list[Quote]], start: datetime, units: int, cfg: dict) -> dict:
    """One package: synchronise, then fill. Every result carries the conventions it used."""
    used = {"max_skew_ms": cfg["sync"]["max_skew_ms"], "window_seconds": cfg["sync"]["window_seconds"],
            "limit_ticks": cfg["fill"]["limit_ticks"], "leg_order": cfg["fill"]["leg_order"], "status": CALIBRATION}
    snap = synchronise(legs, books, start, cfg)
    if snap.get("state") == INCOMPLETE:
        return {**snap, "conventions": used}
    return {**fill_package(legs, snap, units, cfg), "at": snap["at"].isoformat(), "skew_ms": snap["skew_ms"],
            "conventions": used}
