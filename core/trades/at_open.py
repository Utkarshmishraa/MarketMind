"""T-2764 (owner 4 Nov 2026): each held position's expected value change at the implied NIFTY open.

ONE estimate: market-data's GIFT NIFTY implied open (GET /api/market/gift-nifty, market_data/gift_nifty.py), read here
and never recomputed. Per open leg, the underlying is moved by the implied gap (beta 1 to NIFTY: no stock beta is
computed in MarketMind) and the leg is re-valued:
  * option: delta and gamma at the last close (Black-Scholes, shared.contracts.option_facts, at the leg's entry implied
    volatility the rule levels were priced with; the Greeks are MODELLED, and a leg without that IV says so);
  * future: one point per point of the underlying; equity: the price moves by the gap.
The band is the same arithmetic at the two ends of the estimate's range. RESEARCH until the estimate is proven;
advisory only: nothing here sizes, approves or places anything.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime

import httpx

from shared.contracts import option_facts

PATH = "/api/market/gift-nifty"
CACHE_SECONDS = 60.0         # technical bound: the estimate changes at most every 5 min (loop.gift_nifty)
BASIS = {"OPTION": "delta + gamma at the last close (modelled, entry IV), underlying moved by the implied gap, beta 1",
         "FUTURE": "one point per point of the underlying, moved by the implied gap, beta 1",
         "EQUITY": "price moved by the implied gap, beta 1 to NIFTY"}


def _num(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


class EstimateReader:
    """market-data's estimate, at most one read per CACHE_SECONDS (a failed read is its reason, kept as long)."""

    def __init__(self, base: str | None = None, transport: httpx.BaseTransport | None = None, clock=time.monotonic):
        self.base = (base or os.getenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")).strip().rstrip("/")
        self.transport, self.clock = transport, clock
        self._kept: tuple[float, dict] | None = None
        self._lock = threading.Lock()

    def get(self) -> dict:
        with self._lock:
            if self._kept and self.clock() - self._kept[0] < CACHE_SECONDS:
                return self._kept[1]
            try:
                with httpx.Client(transport=self.transport, timeout=httpx.Timeout(3.0, connect=1.0)) as client:
                    response = client.get(f"{self.base}{PATH}", headers={"X-MarketMind-Caller": "trades-at-open"})
                body = response.json() if response.status_code == 200 else {
                    "status": "UNAVAILABLE", "reason": f"market-data answered HTTP {response.status_code}"}
            except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
                body = {"status": "UNAVAILABLE", "reason": f"GIFT NIFTY estimate not readable ({type(exc).__name__})"}
            self._kept = (self.clock(), body if isinstance(body, dict) else {"status": "UNAVAILABLE"})
            return self._kept[1]


def _direction(view: dict) -> tuple[float, float] | None:
    qty = _num(view.get("quantity"))
    if not qty:
        return None
    sold = str(view.get("side") or "").upper() == "SELL" or qty < 0
    return (-1.0 if sold else 1.0), abs(qty)


def _expiry(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def leg_change(view: dict, gap_pct: float, now: datetime, rate: float,
               vol: float | None = None) -> tuple[float | None, str | None]:
    """(rupees, None) for ONE open leg if the underlying gaps by ``gap_pct`` %, or (None, why not). ``vol``: the leg's
    entry implied volatility (a fraction; the rule levels' levels.inputs.implied_vol)."""
    held = _direction(view)
    if held is None:
        return None, "no open quantity"
    sign, units = held
    kind = str(view.get("kind") or "").upper()
    if kind == "EQUITY":
        price = _num(view.get("ltp"))
        return (None, "no last price") if not price else (round(sign * units * price * gap_pct / 100, 2), None)
    if kind == "FUTURE":
        price = _num(view.get("ltp"))
        return (None, "no last price") if not price else (round(sign * units * price * gap_pct / 100, 2), None)
    if kind != "OPTION":
        return None, f"{kind or 'this'} leg is not modelled"
    spot, strike = _num(view.get("underlying_ltp")), _num(view.get("strike"))
    side, expiry = view.get("option_type"), _expiry(view.get("expiry"))
    vol = _num(vol)
    if not (spot and strike and side in ("CE", "PE") and expiry):
        return None, "underlying price, strike or expiry unknown"
    if not vol or vol <= 0:
        return None, "no implied volatility for this leg (entry IV unknown): delta not modelled"
    years = option_facts.years_between(now, expiry)
    if years <= 0:
        return None, "the contract expires before the next open"
    delta = option_facts.bs_delta(spot, strike, years, vol, rate, side)
    gamma = option_facts.bs_gamma(spot, strike, years, vol, rate)
    move = spot * gap_pct / 100
    return round(sign * units * (delta * move + 0.5 * gamma * move * move), 2), None


def attach(items: list[dict], estimate: dict, now: datetime, vols: dict | None = None) -> dict:
    """Each OPEN item gains ``at_open`` {rupees, range_rupees, basis, label} or {unavailable}; the answer is the page's
    block: the estimate's line, label and the total of the legs that could be valued (with its band)."""
    label = estimate.get("label") or "RESEARCH"
    block = {"status": estimate.get("status") or "UNAVAILABLE", "label": label, "line": estimate.get("line"),
             "reason": estimate.get("reason"), "target_session": estimate.get("target_session"),
             "basis_source": estimate.get("basis_source"),
             "implied_gap_pct": estimate.get("implied_gap_pct"), "range_pct": estimate.get("range_pct"),
             "summary": estimate.get("summary"), "advisory": "advisory only, never an order",
             "rupees": None, "range_rupees": None, "legs_valued": 0, "legs_not_valued": 0}
    gap = _num(estimate.get("implied_gap_pct"))
    if block["status"] != "OK" or gap is None:
        return block
    rng = estimate.get("range_pct") if isinstance(estimate.get("range_pct"), list) else None
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    total, lo_sum, hi_sum, banded = 0.0, 0.0, 0.0, rng is not None
    for item in items:
        if item.get("status") != "OPEN":
            continue
        vol = (vols or {}).get(item.get("id"))
        rupees, why = leg_change(item, gap, now, rate, vol)
        if rupees is None:
            item["at_open"] = {"unavailable": why, "label": label}
            block["legs_not_valued"] += 1
            continue
        out = {"rupees": rupees, "range_rupees": None, "basis": BASIS.get(str(item.get("kind") or "").upper()),
               "label": label, "gap_pct": gap}
        if rng:
            ends = sorted(v for v in (leg_change(item, end, now, rate, vol)[0] for end in rng[:2]) if v is not None)
            if len(ends) == 2:
                out["range_rupees"] = ends
                lo_sum, hi_sum = lo_sum + ends[0], hi_sum + ends[1]
            else:
                banded = False
        item["at_open"] = out
        total += rupees
        block["legs_valued"] += 1
    if block["legs_valued"]:
        block["rupees"] = round(total, 2)
        block["range_rupees"] = [round(lo_sum, 2), round(hi_sum, 2)] if banded else None
    return block
