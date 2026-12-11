"""T-3528 (owner 14 Nov 2026, multi-leg strategy platform Phase 3; T-3517's stress report parts are in
trades.portfolio_stress): the portfolio risk read of the owner's open positions. INFORMATION ONLY (D-006): nothing here
gates, approves, sizes, blocks or alerts, and nothing places, modifies or cancels an order. No gate imports this
module (guard: trades/tests/test_t3528_portfolio_risk.py).

Over every open personal leg (contracts whose expiry has ended are settled, so left out: personal_config.contract_expired),
grouped as the strategy store groups them (trades.strategies.StrategyBook.view: confirmed strategies, else each leg as
its one-leg strategy):

* net Greeks per underlying and in total (shared.contracts.strategy_math.mark, Black-Scholes-Merton, MODELLED): delta
  and gamma in the underlying's units and as rupees for a 1 % move (delta x spot / 100; gamma's second-order term
  1/2 x gamma x (spot / 100)^2), theta per trading session and vega per volatility point in rupees. A leg without a
  price or IV makes every sum it is in unknown with the leg named (``incomplete``), never 0 and never a partial sum;
* concentration by underlying and by sector: each underlying's share of the book's rupee delta for a 1 % move (the
  sector is the stock's industry in NSE's NIFTY 500 list, sector_fact (below); an index is "index";
  a stock not in the list "unknown");
* one combined stress across all strategies (strategy_math.stress per underlying, every leg of that underlying in one
  call, so long and short legs net before any loss is counted): every underlying moving together; a correlated move
  (the reference index moves m %, each other underlying by its 60-session daily beta to it: shared.contracts.correlation
  over market-data's recorded daily bars, no Kite call); each scenario with the IV shifts; one session of decay; an
  overnight gap (the reference gaps g %, each underlying by its measured gap beta, at_open.leg_beta, assumed 1 where not
  measured, said). A scenario needing an underlying that cannot be stressed is unknown with that underlying named;
* the margin now per Kite account: Kite's basket margin CALCULATION of the account's open legs (kite_calcs.BasketMargins,
  kept 2 minutes, read in the background; T-3551: 1 to kite_api_catalogue.CALCULATION_LEGS legs, so a one-leg
  account or a book of more than 4 legs is read too; a tracked account is not asked). Unavailable stays unavailable;
  margin is the capital the broker blocks, never the loss;
* each protective hedge (trades.hedges.find, the pairs its monitoring judges): the stressed loss with and without the
  protection on the same grid, what it saves, and its cost (premium paid, worth now, decay per session).

Measures are named (``MEASURES``): the stress is a MODELLED change from now, not a drawdown; backtest certification's
max_dd_r (R, trades in ENTRY order) and research's rupee drawdown (rupees, trades booked at their EXIT minute) are
different measures and this read shows neither."""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
import yaml
from fastapi import APIRouter, HTTPException, Query

from config_cache import load_yaml
from shared.contracts import correlation
from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import contract_name, is_index, short_contract
from shared.contracts.kite_session import ACCOUNT_CHOICE_PATTERN, account_meta, account_scope
from shared.session import IST, SYSTEM_CLOCK
from shared.session import load as shared_session_load
from trades import hedges, portfolio_stress
from trades.at_open import leg_beta, underlying_name
from trades.day_range import recorded_day_rows
from trades.kite_calcs import BasketMargins
from trades.personal_config import contract_expired, tracked_tag
from trades.personal_rules import _fmt_rupees
from shared.contracts.numeric import parse_number
from trades.strategy_workbench import SECTOR_LIST, broker_base

# T-3204 (owner 7 Nov 2026: the sector should be held, not "not available"): a stock's sector is its industry in NSE's
# NIFTY 500 constituent file, the list the broker keeps for the Dashboard heatmap (GET /kite/dashboard/members; a
# primary-source file, refreshed by the broker, no Kite call). Read once a day.
SECTOR_SOURCE = "NSE NIFTY 500 constituent list (industry)"


def _no_sector(why: str) -> dict[str, Any]:
    return {"available": False, "why": why}


def sector_fact(underlying: str | None, members: dict[str, Any] | None) -> dict[str, Any]:
    """The stock's sector from the member list body ({members: [{symbol, sector}], status}), or why it is not held."""
    name = str(underlying or "").strip().upper()
    if not name or is_index(name):
        return _no_sector("an index has no sector")
    if not isinstance(members, dict) or not members.get("members"):
        return _no_sector(f"the {SECTOR_LIST} member list could not be read")
    sector = next((m.get("sector") for m in members["members"] if isinstance(m, dict)
                   and str(m.get("symbol") or "").upper() == name and m.get("sector")), None)
    if not sector:
        return _no_sector(f"{name} is not in the {SECTOR_LIST} list")
    return {"available": True, "name": str(sector), "source": SECTOR_SOURCE,
            **({"list_status": members["status"]} if members.get("status") else {})}

log = logging.getLogger(__name__)

ROUTE = "/api/trades/personal/portfolio-risk"
# The correlated move and the correlated gap are stated against this index: a method choice fixed by the measured gap
# betas, which are all against NIFTY (config/gap_beta.yaml); a name, not a number (the registry classifies numbers).
REFERENCE = "NIFTY"
CLOSES_CALENDAR_DAYS = 120     # recorded daily bars asked for: enough calendar days to hold 60 sessions and holidays
CLOSES_PARALLEL = 6             # UNCALIBRATED technical bound: the most underlyings' daily bars read together (T-4199)
KINDS = {"FUTURE": "FUT", "EQUITY": "EQ"}
INDEX_SECTOR = "index"
UNKNOWN = "unknown"
CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
MEASURES = {
    "stress": "The change of the open legs' Black-Scholes value from now in each scenario, gross of charges; "
              "a scenario, not a drawdown and not a forecast",
    "greeks": "MODELLED (Black-Scholes-Merton, European exercise) from each leg's price and the underlying's price",
    "margin": sm.MARGIN_NOTE,
    "drawdowns": "backtest certification max_dd_r = the deepest fall in R with trades in ENTRY order; research rupee "
                 "drawdown = the deepest fall in rupees with trades booked at their EXIT minute. Different measures; "
                 "this read shows neither",
}
RANKS = ("act", "watch", "info")


# ── legs ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _at(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def name_of(pos: dict) -> str:
    """T-4309 (live 20 Nov: 'Worst case driven most by NIFTY NOV 25400 CE' beside 'NIFTY Nov 25400 Call' elsewhere): the
    one contract name every page uses (shared.contracts.kite_names.contract_name), never the raw Kite style."""
    named = contract_name(pos.get("tradingsymbol"), None, pos.get("display_name") or pos.get("name"))
    return short_contract(str(named or pos.get("id") or "leg"))   # T-4309: drivers, hedges, strategy labels all read this name


def side_of(pos: dict) -> str:
    qty = parse_number(pos.get("quantity")) or 0.0
    return "SELL" if str(pos.get("side") or "").upper() == "SELL" or qty < 0 else "BUY"


def to_leg(pos: dict) -> tuple[sm.Leg | None, str | None]:
    """One stored personal leg as a strategy-math leg, or (None, the plain reason it cannot be valued)."""
    kind = str(pos.get("kind") or "").upper()
    kind = str(pos.get("option_type") or "").upper() if kind == "OPTION" else KINDS.get(kind, kind)
    qty, avg = abs(parse_number(pos.get("quantity")) or 0.0), parse_number(pos.get("avg_price"))
    if not qty:
        return None, "no open quantity"
    if avg is None:
        return None, "no entry price"
    lot = parse_number(pos.get("lot_size"))
    lot = int(lot) if lot and lot > 0 and float(lot).is_integer() and qty % lot == 0 else 1
    ltp = parse_number(pos.get("ltp"))
    try:
        return sm.Leg(kind=kind, side=side_of(pos), price=avg, lot_size=lot, lots=qty / lot,
                      strike=parse_number(pos.get("strike")), expiry=_day(pos.get("expiry")),
                      quote=sm.Quote(ltp, _at(pos.get("price_at"))) if ltp is not None else None,
                      exchange=pos.get("exchange"), tradingsymbol=pos.get("tradingsymbol"),
                      product=pos.get("product")), None
    except ValueError as exc:
        return None, str(exc)


NO_SPOT = "no price of the underlying is held"
OTHER_EXPIRY = "only a future of another expiry is held, and its price is not this option's underlying price"


LIVE_FROM = {"MARKET_DATA": "market-data's index list", "SIGNAL_ENGINE": "the data collector"}


def _live_words(quote: dict) -> str:
    """T-4014: the live underlying price's source and age in words ("the underlying's live quote (market-data's index
    list, 2 s old)"); a quote without either keeps the plain words."""
    where = LIVE_FROM.get(str(quote.get("source") or ""))
    age = parse_number(quote.get("age_seconds"))
    said = ", ".join(p for p in (where, f"{age:.0f} s old" if age is not None else None) if p)
    return f"the underlying's live quote ({said})" if said else "the underlying's live quote"


def spot_of(positions: list[dict], fallback: tuple[sm.Quote, str] | None = None) -> tuple[sm.Quote | None, str, str]:
    """The underlying's price for one underlying's legs: an option leg's underlying quote (the data collector), else a
    share leg's own price (the stock IS the underlying), else a future's price (options valued off it: Black-76) ONLY
    when every option leg expires with that future, else ``fallback`` (the underlying's last close from market-data's
    recorded bars, as the strategy workbench uses off-market). T-3811 (live 17 Nov 2026, Both accounts: the Jan NIFTY
    future, 25,605.70, priced the 17 Nov weekly call, which then read "under the no-arbitrage floor 405.68"): a future
    carries its own expiry's carry, so it is the underlying price of the options of that expiry only.
    (quote, SPOT | FUTURE, source words) or (None, SPOT, why not)."""
    for pos in positions:
        quote = pos.get("underlying_quote") or {}
        if parse_number(quote.get("ltp")) is not None:
            return sm.Quote(parse_number(quote["ltp"]), _at(quote.get("as_of"))), "SPOT", _live_words(quote)
    for pos in positions:
        if str(pos.get("kind") or "").upper() == "EQUITY" and parse_number(pos.get("ltp")) is not None:
            return sm.Quote(parse_number(pos["ltp"]), _at(pos.get("price_at"))), "SPOT", "the share's own price"
    option_expiries = {_day(p.get("expiry")) for p in positions if str(p.get("kind") or "").upper() == "OPTION"}
    futures = [p for p in positions if str(p.get("kind") or "").upper() == "FUTURE" and parse_number(p.get("ltp")) is not None]
    for pos in futures:
        if not option_expiries or option_expiries == {_day(pos.get("expiry"))}:
            return sm.Quote(parse_number(pos["ltp"]), _at(pos.get("price_at"))), "FUTURE", "the future's price"
    if fallback is not None:
        return fallback[0], "SPOT", fallback[1]
    return None, "SPOT", OTHER_EXPIRY if futures else NO_SPOT


# ── stress lookups ────────────────────────────────────────────────────────────────────────────────────────────────────
def _key(move: float) -> float:
    return round(float(move), 6)


def _stress_table(result: dict) -> tuple[dict, dict, float | None]:
    grid = {(_key(r["move_pct"]), _key(r["iv_shift_points"])): r["change"] for r in result.get("grid") or []}
    gaps = {_key(r["gap_pct"]): r["change"] for r in result.get("gaps") or []}
    return grid, gaps, (result.get("decay") or {}).get("change")


def _sum(parts: list[float | None]) -> float | None:
    return None if any(p is None for p in parts) else round(sum(parts), 2)


# ── the assessment (pure) ─────────────────────────────────────────────────────────────────────────────────────────────
def assess(positions: list[dict], groups: list[dict], now: datetime, *, closes: dict[str, list[tuple[date, float]]],
           sectors: dict[str, dict], margins: dict[str, dict], sessions: int, cfg: dict | None = None,
           schedule=None, gap_beta: Callable[[str], tuple] | None = None, reference: str = REFERENCE,
           event_inputs: dict | None = None, fallbacks: dict[str, tuple[sm.Quote, str]] | None = None) -> dict:
    """The portfolio risk read. ``positions`` = the OPEN stored legs; ``groups`` = [{id, label, origin, leg_ids}] (a
    leg in none is its own); ``closes`` = {underlying: [(session, close)]}; ``sectors`` = {underlying: sector_fact};
    ``margins`` = {account: margin block}; ``event_inputs`` = the ideas event read (None: not connected);
    ``fallbacks`` = {underlying: (quote, words)}: its last close, used only when no leg holds a usable price (spot_of).
    Pure: every input is passed in."""
    cfg = cfg or sm.load_config()
    gap_beta = gap_beta or (lambda u: leg_beta({"kind": "OPTION", "underlying": u}))
    grid_cfg = cfg["stress"]
    moves = [float(m) for m in grid_cfg["underlying_moves_pct"]]
    shifts = [0.0] + [float(s) for s in grid_cfg["iv_shift_points"]]
    gaps = [float(g) for g in grid_cfg["gap_pct"]]
    out: dict[str, Any] = {"information_only": True, "as_of": now.astimezone(timezone.utc).isoformat(),
                           "label": "Portfolio risk, modelled from your open legs. Information only: it never blocks "
                                    "an alert or a trade; no orders placed.",
                           "measures": MEASURES, "reference": reference, "unreadable_legs": []}
    by_id: dict[str, dict] = {}
    for pos in positions:
        leg, why = to_leg(pos)
        root = underlying_name(pos)
        if leg is None or not root:
            out["unreadable_legs"].append({"name": name_of(pos), "reason": why or "no underlying"})
            continue
        by_id[str(pos["id"])] = {"pos": pos, "leg": leg, "name": name_of(pos), "underlying": root}
    roots = sorted({v["underlying"] for v in by_id.values()})

    # ── per underlying: one mark and one stress over all its legs ──
    unders: dict[str, dict] = {}
    for root in roots:
        ids = [i for i, v in by_id.items() if v["underlying"] == root]
        legs = [by_id[i]["leg"] for i in ids]
        names = [by_id[i]["name"] for i in ids]
        quote, kind, source = spot_of([by_id[i]["pos"] for i in ids], (fallbacks or {}).get(root))
        row: dict[str, Any] = {"underlying": root, "legs": names, "ids": ids, "spot": quote.price if quote else None,
                               "spot_kind": kind, "spot_source": source, "quality": "MISSING", "incomplete": [],
                               "delta": None, "gamma": None, "theta_session": None, "vega": None,
                               "delta_rupees_1pct": None, "gamma_rupees_1pct": None, "stress": None,
                               "stress_reason": None, "leg_rows": {}}
        unders[root] = row
        if quote is None:
            row["incomplete"] = [f"{n}: {source}" for n in names]
            row["stress_reason"] = source
            continue
        marked = sm.mark(legs, quote, now, index=is_index(root), underlying_kind=kind, schedule=schedule, cfg=cfg)
        row["quality"] = marked["quality"]
        row["leg_rows"] = dict(zip(ids, marked["legs"]))
        for i, leg_row in zip(ids, marked["legs"]):
            if leg_row["delta"] is None:
                reason = leg_row.get("iv_reason") or "no price and no implied volatility"
                row["incomplete"].append(f"{by_id[i]['name']}: {reason}")
        totals = marked["totals"]
        for greek in ("delta", "gamma", "theta_session", "vega"):
            row[greek] = None if totals.get(greek) is None else round(totals[greek], 4)
        if totals.get("delta") is not None:   # from the unrounded sums
            row["delta_rupees_1pct"] = round(totals["delta"] * quote.price / 100.0, 2)
        if totals.get("gamma") is not None:
            row["gamma_rupees_1pct"] = round(0.5 * totals["gamma"] * (quote.price / 100.0) ** 2, 2)
        row["_quote"], row["_kind"], row["_legs"], row["_marked"] = quote, kind, legs, marked

    # ── betas: the correlated move (60-session daily) and the correlated gap (measured gap beta) ──
    ref_closes = closes.get(reference)
    betas: dict[str, dict] = {}
    for root in roots:
        gb = gap_beta(root)
        gap = {"beta": gb[0], "basis": gb[2] or ("measured gap beta to NIFTY (config/gap_beta.yaml, RESEARCH)"
                                                 if root != "NIFTY" else "NIFTY itself")}
        if root == reference:
            betas[root] = {"beta": 1.0, "rho": 1.0, "reason": None, "gap": gap}
            continue
        aligned = correlation.aligned_closes({root: closes.get(root) or [], reference: ref_closes or []}) \
            if closes.get(root) and ref_closes else {}
        b, why = correlation.beta(aligned.get(root), aligned.get(reference), sessions)
        r, _ = correlation.rho(aligned.get(root), aligned.get(reference), sessions)
        betas[root] = {"beta": b, "rho": r, "reason": why, "gap": gap}

    for root, row in unders.items():
        if "_quote" not in row:
            continue
        beta = betas[root]["beta"]
        gbeta = betas[root]["gap"]["beta"]
        need = {_key(m) for m in moves} | ({_key(beta * m) for m in moves} if beta is not None else set())
        gap_need = {_key(g) for g in gaps} | ({_key(gbeta * g) for g in gaps} if gbeta is not None else set())
        result = sm.stress(row["_legs"], row["_quote"], now, index=is_index(root), underlying_kind=row["_kind"],
                           moves_pct=sorted(need),
                           iv_shifts_points=shifts[1:], gaps_pct=sorted(gap_need), schedule=schedule, cfg=cfg)
        if result.get("unavailable"):
            no_iv = [by_id[i]["name"] for i, lr in row["leg_rows"].items()
                     if lr["kind"] in sm.OPTION_KINDS and lr["iv"] is None and (lr["years"] or 0) > 0]
            row["stress_reason"] = ("no implied volatility for " + ", ".join(no_iv)) if no_iv else \
                next(iter(result["unavailable"].values()))
            continue
        row["stress"] = _stress_table(result)
        grid = row["stress"][0]
        worst = min(grid.items(), key=lambda kv: kv[1])
        row["worst_alone"] = {"change": round(worst[1], 2), "move_pct": worst[0][0], "iv_shift_points": worst[0][1]}

    # ── strategies: each group's net Greeks from its legs' rows ──
    grouped, seen = [], set()
    for group in list(groups) + [{"id": f"one:{i}", "label": by_id[i]["name"], "origin": "IMPLICIT", "leg_ids": [i]}
                                 for i in by_id]:
        ids = [str(i) for i in group.get("leg_ids") or [] if str(i) in by_id and str(i) not in seen]
        if not ids:
            continue
        seen.update(ids)
        rows = [unders[by_id[i]["underlying"]]["leg_rows"].get(i) for i in ids]
        entry: dict[str, Any] = {"id": group["id"], "label": group.get("label"), "origin": group.get("origin"),
                                 "underlying": by_id[ids[0]]["underlying"], "legs": [by_id[i]["name"] for i in ids]}
        for greek in ("delta", "gamma", "theta_session", "vega"):
            entry[greek] = _sum([(r or {}).get(greek) for r in rows])
        entry["incomplete"] = [by_id[i]["name"] for i, r in zip(ids, rows) if (r or {}).get("delta") is None]
        grouped.append(entry)
    out["strategies"] = grouped

    # ── totals ──
    missing = [line for row in unders.values() for line in row["incomplete"]] + \
              [f"{u['name']}: {u['reason']}" for u in out["unreadable_legs"]]
    total = {}
    for greek in ("delta_rupees_1pct", "gamma_rupees_1pct", "theta_session", "vega"):
        total[greek] = None if missing else _sum([row[greek] for row in unders.values()])
    out["greeks"] = {"by_underlying": [{k: v for k, v in row.items() if not k.startswith("_") and k not in
                                        ("leg_rows", "stress", "ids")} for row in unders.values()],
                     "total": total, "incomplete": missing, "complete": not missing,
                     "basis": "delta, gamma per underlying point; rupees for a 1 % move; theta per session; vega per "
                              "volatility point (rupees)"}
    out["concentration"] = concentration(unders, sectors)
    out["stress"] = combined_stress(unders, betas, moves, shifts, gaps, reference, missing_legs=out["unreadable_legs"])
    out["betas"] = {u: {"beta": b["beta"], "rho": b["rho"], "reason": b["reason"], "gap_beta": b["gap"]["beta"],
                        "gap_basis": b["gap"]["basis"]} for u, b in betas.items()}
    out["betas_basis"] = (f"daily log returns over the last {sessions} completed sessions of market-data's recorded "
                          f"daily bars against {reference} (method choice, no Kite call)")
    out["hedges"] = hedge_effect(positions, now, moves, shifts, gaps, unders, cfg=cfg, schedule=schedule)
    out["margin"] = margins
    out.update(portfolio_stress.report(out, unders, by_id, betas, now, moves=moves, shifts=shifts,
                                       event_inputs=event_inputs, cfg=cfg, schedule=schedule))
    out["lines"] = lines(out)
    return out


def concentration(unders: dict[str, dict], sectors: dict[str, dict]) -> dict:
    """Each underlying's and sector's share of the book's rupee delta for a 1 % move (by size, sign kept)."""
    rows, unknown = [], []
    for root, row in unders.items():
        fact = sectors.get(root) or {}
        if fact.get("available"):
            sector = fact["name"]
        elif fact.get("why") == "an index has no sector":
            sector = INDEX_SECTOR
        else:
            sector = UNKNOWN
        rows.append({"underlying": root, "sector": sector, "legs": len(row["legs"]),
                     "delta_rupees_1pct": row["delta_rupees_1pct"],
                     "sector_reason": None if sector != UNKNOWN else fact.get("why") or "the sector list was not read"})
        if row["delta_rupees_1pct"] is None:
            unknown.append(root)
    gross = None if unknown else sum(abs(r["delta_rupees_1pct"]) for r in rows)
    for r in rows:
        r["share_pct"] = None if not gross else round(100.0 * abs(r["delta_rupees_1pct"]) / gross, 1)
    sectors_out: dict[str, dict] = {}
    for r in rows:
        s = sectors_out.setdefault(r["sector"], {"sector": r["sector"], "underlyings": [], "share_pct": 0.0})
        s["underlyings"].append(r["underlying"])
        s["share_pct"] = None if r["share_pct"] is None or s["share_pct"] is None else round(s["share_pct"] + r["share_pct"], 1)
    rows.sort(key=lambda r: -(r["share_pct"] or 0))
    return {"by_underlying": rows, "by_sector": sorted(sectors_out.values(), key=lambda s: -(s["share_pct"] or 0)),
            "unknown": unknown, "basis": "share of the book's rupee delta for a 1 % move (size; a long and a short on "
                                         "one underlying net first)",
            "reason": None if not unknown else "no delta for " + ", ".join(unknown) + ", so no shares"}


def combined_stress(unders: dict[str, dict], betas: dict[str, dict], moves: list[float], shifts: list[float],
                    gaps: list[float], reference: str, missing_legs: list[dict] | None = None) -> dict:
    """The book's change in each scenario: the sum over underlyings of each one's change at its own move (the legs
    of one underlying already netted by its one stress call). Unknown when an underlying cannot be stressed."""
    blocked = {root: row["stress_reason"] for root, row in unders.items() if row["stress"] is None}
    if missing_legs:
        blocked.update({m["name"]: m["reason"] for m in missing_legs})
    out: dict[str, Any] = {"label": "MODELLED", "scenarios": [], "decay": None, "gaps": [], "worst": None,
                           "incomplete": [f"{k}: {v}" for k, v in blocked.items()],
                           "per_underlying": [{"underlying": r, **(row.get("worst_alone") or {"change": None}),
                                               "reason": row["stress_reason"]} for r, row in unders.items()]}
    if not unders:
        out["reason"] = "no open leg"
        return out
    if blocked:
        out["reason"] = "not every underlying could be stressed, so no combined figure"
        return out

    def at(root: str, move: float, shift: float) -> float:
        return unders[root]["stress"][0][(_key(move), _key(shift))]

    for shift in shifts:
        for m in moves:
            together = round(sum(at(r, m, shift) for r in unders), 2)
            out["scenarios"].append({"kind": "together", "move_pct": m, "iv_shift_points": shift, "change": together,
                                     "what": f"every underlying {m:+g} %" + (f", IV {shift:+g} pts" if shift else "")})
            no_beta = [r for r in unders if betas[r]["beta"] is None]
            corr = None if no_beta else round(sum(at(r, betas[r]["beta"] * m, shift) for r in unders), 2)
            out["scenarios"].append({"kind": "correlated", "move_pct": m, "iv_shift_points": shift, "change": corr,
                                     "what": f"{reference} {m:+g} %, the others by their beta"
                                             + (f", IV {shift:+g} pts" if shift else ""),
                                     "reason": None if corr is not None else
                                     "no 60-session beta for " + ", ".join(no_beta)})
    out["decay"] = {"sessions": 1, "change": round(sum(row["stress"][2] for row in unders.values()), 2)}
    for g in gaps:
        no_gap = [r for r in unders if betas[r]["gap"]["beta"] is None]
        change = None if no_gap else round(sum(unders[r]["stress"][1][_key(betas[r]["gap"]["beta"] * g)]
                                               for r in unders), 2)
        out["gaps"].append({"kind": "gap", "gap_pct": g, "change": change, "what": f"{reference} gaps {g:+g} % after one session, "
                                                                   "the others by their gap beta"})
    known = [s for s in out["scenarios"] + out["gaps"] if s["change"] is not None]
    worst = min(known, key=lambda k: k["change"]) if known else None
    out["worst"] = None if worst is None else {"change": worst["change"], "what": worst["what"],
                                               "loss": max(0.0, -worst["change"]), "scenario": worst}
    return out


def hedge_effect(positions: list[dict], now: datetime, moves: list[float], shifts: list[float], gaps: list[float],
                 unders: dict[str, dict], *, cfg: dict, schedule=None) -> list[dict]:
    """Each protective hedge (trades.hedges.find per account): the worst stressed change with and without the
    protection legs on the same grid and gaps, what the protection saves, and its cost."""
    out = []
    for account in dict.fromkeys(p.get("account_id") for p in positions):
        mine = [{**p, "pnl": p.get("unrealised")} for p in positions if p.get("account_id") == account]
        for found in hedges.find(mine):
            group = hedges.group_of(found)
            row = unders.get(found["underlying"]) or {}
            entry: dict[str, Any] = {"id": group["id"], "underlying": found["underlying"], "what": group["what"],
                                     "premium_paid": group.get("premium_paid"),
                                     "protection_now": group.get("protection_now"), "decay_session": None,
                                     "worst_without": None, "worst_with": None, "saves": None, "rows": [],
                                     "reason": None}
            out.append(entry)
            base = [to_leg(p)[0] for p in found["base"]]
            cover = [to_leg(p)[0] for p in found["protection"]]
            quote = row.get("_quote")
            if quote is None or None in base or None in cover:
                entry["reason"] = row.get("stress_reason") or "a leg of the pair cannot be valued"
                continue
            kw = dict(index=is_index(found["underlying"]), underlying_kind=row["_kind"], moves_pct=moves, iv_shifts_points=shifts[1:], gaps_pct=gaps,
                      schedule=schedule, cfg=cfg)
            without, with_ = sm.stress(base, quote, now, **kw), sm.stress(base + cover, quote, now, **kw)
            if without.get("unavailable") or with_.get("unavailable"):
                entry["reason"] = next(iter((with_.get("unavailable") or without.get("unavailable")).values()))
                continue
            g0, gaps0, _ = _stress_table(without)
            g1, gaps1, _ = _stress_table(with_)
            entry["worst_without"] = round(min(list(g0.values()) + list(gaps0.values())), 2)
            entry["worst_with"] = round(min(list(g1.values()) + list(gaps1.values())), 2)
            entry["saves"] = round(entry["worst_with"] - entry["worst_without"], 2)
            entry["rows"] = [{"move_pct": m, "without": round(g0[(_key(m), 0.0)], 2), "with": round(g1[(_key(m), 0.0)], 2),
                              "saves": round(g1[(_key(m), 0.0)] - g0[(_key(m), 0.0)], 2)} for m in sorted(moves)]
            cover_marked = sm.mark(cover, quote, now, index=is_index(found["underlying"]), underlying_kind=row["_kind"],
                                   schedule=schedule, cfg=cfg)
            entry["decay_session"] = cover_marked["totals"].get("theta_session")
            entry["cost_basis"] = ("premium paid for the protection, what it is worth now and what one session of "
                                   "time costs it (MODELLED)")
    return out


def lines(view: dict) -> list[dict]:
    """The card's lines in plain words, act now first, then watch, then info (the page shows them in this order)."""
    found: list[dict] = []
    for h in view["hedges"]:
        if h["saves"] is not None and h["saves"] <= 0:
            found.append({"rank": "act", "text": f"Protection on {h['underlying']} does not lower the worst modelled "
                                                 f"loss ({_fmt_rupees(h['worst_with'])} with it)"})
    stress = view["stress"]
    if stress.get("worst"):
        found.append({"rank": "watch", "text": f"Worst modelled change {_fmt_rupees(stress['worst']['change'])} "
                                               f"({stress['worst']['what']})"})
    elif stress.get("incomplete"):
        found.append({"rank": "watch", "text": "Stress unknown: " + "; ".join(stress["incomplete"])})
    if view["greeks"]["incomplete"]:
        found.append({"rank": "watch", "text": "Greeks incomplete: " + "; ".join(view["greeks"]["incomplete"])})
    stale = [r["underlying"] for r in view["greeks"]["by_underlying"] if r["quality"] == "STALE"]
    if stale:
        found.append({"rank": "watch", "text": "Prices are stale for " + ", ".join(stale) + ": figures built on them "
                                               "are old"})
    total = view["greeks"]["total"]
    if total.get("theta_session") is not None:
        found.append({"rank": "info", "text": f"One session of time: {_fmt_rupees(total['theta_session'])}; "
                                              f"a 1 % move together: {_fmt_rupees(total['delta_rupees_1pct'])}"})
    if stress.get("decay") and stress["decay"].get("change") is not None and total.get("theta_session") is None:
        found.append({"rank": "info", "text": f"One session of time: {_fmt_rupees(stress['decay']['change'])}"})
    top = (view["concentration"]["by_underlying"] or [None])[0]
    if top and top.get("share_pct") is not None:
        found.append({"rank": "info", "text": f"Largest exposure: {top['underlying']} {top['share_pct']:g} % of the "
                                              "book's 1 % move"})
    for h in view["hedges"]:
        if h["saves"] is not None and h["saves"] > 0:
            found.append({"rank": "info", "text": f"Protection on {h['underlying']} saves {_fmt_rupees(h['saves'])} "
                                                  f"in the worst scenario; cost {_fmt_rupees(h['premium_paid'], signed=False)}"})
    found += portfolio_stress.lines(view)
    return sorted(found, key=lambda line: RANKS.index(line["rank"]))


# ── reading the inputs (I/O) ───────────────────────────────────────────────────────────────────────────────────────────
def correlation_sessions() -> int:
    """risk_budget.yaml exposure.correlation_sessions (the one window the entry card's correlation uses too)."""
    try:
        data = load_yaml(CONFIG_DIR / "risk_budget.yaml") or {}
    except (OSError, yaml.YAMLError):
        return 0
    return int((((data.get("risk_budget") or {}).get("exposure") or {}).get("correlation_sessions")) or 0)


def daily_closes(rows, today: date) -> list[tuple[date, float]]:
    """market-data's recorded day candles ([time, o, h, l, c, v]) -> [(session, close)] of completed sessions."""
    days = []
    for row in rows or []:
        try:
            when = datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
            local = when.astimezone(IST).date() if when.tzinfo else when.date()
            days.append((local, float(row[4])))
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(d for d in days if d[0] < today)


class PortfolioRisk:
    """The read behind ROUTE. Daily closes and the sector list are read once per IST day (a failed read is retried on
    the next read, never kept); the margin per account through kite_calcs.BasketMargins."""

    def __init__(self, tracker, book, clock=SYSTEM_CLOCK, transport: httpx.BaseTransport | None = None,
                 margins: BasketMargins | None = None, events: Callable[..., dict] | None = None,
                 last_close: Callable[[str | None, datetime, Any], dict] | None = None):
        self.tracker, self.book, self.clock, self.transport = tracker, book, clock, transport
        self.last_close = last_close   # T-3811: trades.day_range.LastCloses (None: no last-close fallback)
        self.events = events   # T-3517: trades.strategy_workbench.ideas_event_risk in the service (None: not connected)
        self.margins = margins or BasketMargins(transport=transport)
        self._closes: dict[tuple[str, date], list[tuple[date, float]]] = {}
        self._members: tuple[date, dict | None] | None = None
        self._lock = threading.Lock()

    def _client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport, timeout=httpx.Timeout(5.0, connect=1.0))

    def closes_for(self, roots: list[str], today: date) -> dict[str, list[tuple[date, float]]]:
        out = {}
        wanted = [r for r in roots if (r, today) not in self._closes]
        if wanted:
            with self._client() as client:
                # T-4199 (live 21 Nov 2026: the first Portfolio risk read of a day 1.4 s, the next 30 ms): one market-data read
                # per underlying, asked one after the other; they are independent, so they go out together
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=min(CLOSES_PARALLEL, len(wanted)), thread_name_prefix="risk-closes") as pool:
                    read = list(pool.map(lambda root: recorded_day_rows(client, root, today, CLOSES_CALENDAR_DAYS), wanted))
                for root, rows in zip(wanted, read):
                    if rows:
                        with self._lock:
                            self._closes = {k: v for k, v in self._closes.items() if k[1] == today}
                            self._closes[(root, today)] = daily_closes(rows, today)
        for root in roots:
            if (root, today) in self._closes:
                out[root] = self._closes[(root, today)]
        return out

    def sectors_for(self, roots: list[str], today: date) -> dict[str, dict]:
        if self._members is None or self._members[0] != today or self._members[1] is None:
            try:
                with self._client() as client:
                    got = client.get(f"{broker_base()}/kite/dashboard/members", params={"symbol": SECTOR_LIST})
                body = got.json() if got.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                body = None
            self._members = (today, body if isinstance(body, dict) else None)
        return {root: sector_fact(root, self._members[1]) for root in roots}

    def margins_for(self, positions: list[dict]) -> dict[str, dict]:
        out = {}
        for account in dict.fromkeys(p.get("account_id") or "primary" for p in positions):
            mine = [{**p, "account": tracked_tag(p.get("position_key"))} for p in positions
                    if (p.get("account_id") or "primary") == account]
            [block] = self.margins.annotate([{"legs": [str(p["id"]) for p in mine]}], mine)
            out[account] = {**block["margin"], "legs": len(mine), "account": account_meta(account),   # T-3811: its name
                            "basis": "Kite's basket margin calculation of this account's open legs at the market price now (a "
                                     "calculation; nothing is ordered). A strategy card prices each leg at its entry price "
                                     "instead, so a bought option's two figures differ by the premium's move since entry"}
        return out

    def open_positions(self, now: datetime, accounts: tuple[str, ...] | None = None) -> list[dict]:
        """The open stored legs the reads value (settled contracts left out), of the chosen accounts (None: all)."""
        return [p for p in self.tracker._stored_open().values()
                if contract_expired(p, now, self.tracker.cfg) is None
                and (accounts is None or (p.get("account_id") or "primary") in accounts)]

    def read(self, now: datetime | None = None, accounts: tuple[str, ...] | None = None) -> dict:
        """T-3811 (live 17 Nov: the card spoke of BANKNIFTY legs the Open list of account B did not show): with
        ``accounts`` (kite_session.account_scope of the page's A / B / Both choice) only those accounts' open legs are
        read, and the answer names them (``accounts``); None reads every account's (the old answer)."""
        now = now or self.clock.now()
        today = now.astimezone(IST).date()
        positions = self.open_positions(now, accounts)
        view = self.book.view(now)
        groups = [{"id": s["strategy_id"], "label": s.get("structure"), "origin": s.get("origin"),
                   "leg_ids": [leg["leg_ref"] for leg in s["legs"] if leg["ref_kind"] == "PERSONAL_LEG"]}
                  for s in view.get("strategies") or [] if s.get("legs_state") == "OPEN"]
        roots = sorted({underlying_name(p) for p in positions} - {""})
        closes, sectors, margins = {}, {}, {}
        events, fallbacks = None, {}
        if roots:
            # These reads do not depend on one another. The old route waited for daily closes,
            # the sector list, margin, event risk, and last-close fallbacks in sequence.
            with ThreadPoolExecutor(max_workers=5, thread_name_prefix="portfolio-risk") as pool:
                close_read = pool.submit(self.closes_for, sorted(set(roots) | {REFERENCE}), today)
                sector_read = pool.submit(self.sectors_for, roots, today)
                margin_read = pool.submit(self.margins_for, positions) if positions else None
                event_read = pool.submit(self.event_inputs, positions, roots, now)
                fallback_read = pool.submit(self.fallbacks, positions, roots, now)
                closes, sectors = close_read.result(), sector_read.result()
                margins = margin_read.result() if margin_read is not None else {}
                events, fallbacks = event_read.result(), fallback_read.result()
        legs = {str(p.get("id")) for p in positions}
        groups = [g for g in groups if accounts is None or any(str(i) in legs for i in g["leg_ids"])]
        out = assess(positions, groups, now, closes=closes, sectors=sectors, margins=margins,
                     sessions=correlation_sessions(), event_inputs=events, fallbacks=fallbacks)
        if accounts is not None:
            out["accounts"] = [account_meta(a) for a in accounts]
        return out

    def fallbacks(self, positions: list[dict], roots: list[str], now: datetime) -> dict[str, tuple[sm.Quote, str]]:
        """T-3811: each underlying whose legs hold no usable price (spot_of without a fallback): its last close from
        market-data's recorded bars (the workbench's reader), labelled with its close time. One read per such root."""
        if self.last_close is None:
            return {}
        out: dict[str, tuple[sm.Quote, str]] = {}
        schedule = None
        for root in roots:
            if spot_of([p for p in positions if underlying_name(p) == root])[0] is not None:
                continue
            if schedule is None:
                schedule = shared_session_load()
            close = self.last_close(root, now, schedule)
            if close.get("price") is not None:
                out[root] = (sm.Quote(float(close["price"]), close.get("at")), f"its last close ({close.get('label') or 'recorded bars'})")
        return out

    def event_inputs(self, positions: list[dict], roots: list[str], now: datetime) -> dict | None:
        """T-3517: one event read for the open legs: their underlyings, to the last expiry, since the first entry."""
        if self.events is None or not roots:
            return None
        expiries = [d for d in (_day(p.get("expiry")) for p in positions) if d is not None]
        opened = [t for t in (_at(p.get("opened_at") or p.get("first_seen")) for p in positions) if t is not None]
        if not expiries:
            return {"symbols": {}, "reason": "no expiry on these legs"}
        return self.events(roots, max(expiries), min(opened) if opened else now, now)


def portfolio_risk_router(engine: PortfolioRisk) -> APIRouter:
    """GET ROUTE: the portfolio risk read (owner-only: /api/trades/personal is the owner's prefix). Read only."""
    router = APIRouter()

    @router.get(ROUTE)
    async def portfolio_risk(account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict[str, Any]:
        """Net Greeks, concentration, one combined stress, margin now and hedge effect. Information only. T-3811:
        ``account`` (a | b | both, the page's selector) reads only the chosen accounts' open legs."""
        try:
            ids = account_scope(account) if account is not None else None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return await asyncio.to_thread(engine.read, None, ids)

    return router

