"""T-3362 (board review 12 Nov 2026, options trader F5-F8): what every lane alert is checked against and says when it fires.

* **F&O ban list (blocks, fails closed).** A stock option alert on a name in today's NSE F&O ban period, or while
  today's list is not loaded, is REFUSED with check ``fo_ban`` (ideas.ideas.ban_gate, the approval path's wording; an
  index never is). This is a data / safety check D-013 keeps fail-closed: no new position may be opened in the ban
  period (SEBI/HO/MRD/TPD-1/P/CIR/2025/79, cited in ban_gate). With no ban store configured (a replay, a test) the
  check is not judged, as ban_gate.status says.
* **Results before expiry (a label).** The contract's event window (ideas.ideas.event_check, kind OPTION: today to the
  contract expiry): a results date inside it is said with its date ("premiums usually fall after results"); a source
  that could not be read is said as unknown, never as "no results". Never a block (R-100, D-006).
* **Against the market (a label).** A put while NIFTY's regime (the lane's own router) is an uptrend, or a call in a
  downtrend, says so. Never a block (D-013: no backtest-based block).
* **Risk and decay in rupees (labels).** Risk to the stop per lot (entry - stop) x lot size; the entry's implied
  volatility; time decay per lot per calendar day at that volatility (Black-Scholes theta, shared.contracts.option_facts,
  the same model the lane's levels use). Facts, never a size: lots stay the owner's choice (D-006).

``check_all`` runs them on a close's decisions (the baseline runner and the scenarios alike); the reads (ban list, local
event files) run on worker threads. The rest is pure. Decision support only.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import date, datetime

from ideas.ideas.option_lane import check, record

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
FO_BAN = "fo_ban"
UPTREND, DOWNTREND = "uptrend", "downtrend"


def price_facts(spot: float | None, contract, entry: float, stop: float, at: datetime, params: dict) -> dict:
    """{risk_rs_per_lot, iv_pct, theta_rs_per_lot_day} of a priced alert (None where it cannot be said): the IV implied
    by the entry premium and the decay at it, with the model and rate the lane's levels use (options.premium_levels)."""
    import shared.session
    from shared.contracts.option_facts import bs_theta_per_day, implied_vol
    lot = float(getattr(contract, "lot_size", 0) or 0)
    out = {"risk_rs_per_lot": round((entry - stop) * lot, 2) if lot else None, "iv_pct": None,
           "theta_rs_per_lot_day": None}
    try:
        years = (shared.session.option_expiry_at(contract.expiry) - at).total_seconds() / (365 * 86400)
        rate = float(params["options"]["risk_free_rate"])
        vol = implied_vol(entry, float(spot), float(contract.strike), years, rate, contract.option_type) \
            if spot and years > 0 else None
        if vol:
            out["iv_pct"] = round(vol * 100, 1)
            theta = bs_theta_per_day(float(spot), float(contract.strike), years, vol, rate, contract.option_type)
            out["theta_rs_per_lot_day"] = round(theta * lot, 2) if lot else None
    except Exception:  # noqa: BLE001 - IV or decay unknown: the line says so, nothing else changes
        _log.warning("option_lane_context_unpriced contract=%s", getattr(contract, "tradingsymbol", None))
    return out


def ban_refusal(root: str, ban: dict | None) -> str | None:
    """Why no new option position on ``root`` today (ban_gate.new_entry_block), or None. Indices never; no store: None."""
    from ideas.ideas import ban_gate
    reason = ban_gate.new_entry_block(ban, root)
    return f"Not alerted: {reason}" if reason else None


def results_line(event: dict | None) -> str | None:
    """The results words of the contract's event window (event_check.for_card), None when there is nothing to say."""
    if not event:
        return "Results date unknown: the event check did not run"
    results = [e for e in event.get("events") or [] if str(e.get("kind")).upper() == "RESULTS"]
    if results:
        days = ", ".join(sorted({str(e.get("date")) for e in results}))
        return f"Results on {days}, before this contract's expiry: premiums usually fall after results"
    if event.get("state") == "UNAVAILABLE":
        return f"Results date unknown: {event.get('detail') or 'the event sources could not be read'}"
    return None


def against_market(option_type: str | None, regime: str | None) -> str | None:
    """A put in a NIFTY uptrend or a call in a downtrend, in words; None otherwise."""
    if option_type == "PE" and regime == UPTREND:
        return "A put while NIFTY is in an uptrend (the lane's regime)"
    if option_type == "CE" and regime == DOWNTREND:
        return "A call while NIFTY is in a downtrend (the lane's regime)"
    return None


def lines(facts: dict) -> list[str]:
    """The alert's context lines: risk, volatility and decay, then any results / market words."""
    from shared.contracts.money import rupees
    out = []
    risk, theta, iv = facts.get("risk_rs_per_lot"), facts.get("theta_rs_per_lot_day"), facts.get("iv_pct")
    if risk is not None:
        out.append(f"Risk to the stop {rupees(risk)} a lot")
    vol = f"IV {iv:g}%" if iv is not None else "IV not known"
    decay = (f"time decay about {rupees(abs(theta))} a lot a day at this IV" if theta is not None
             else "time decay not known")
    out.append(f"{vol} · {decay} (IV rank not compared yet)")
    out += [w for w in (facts.get("results"), facts.get("against_market")) if w]
    return out


def event_check_for(root: str, expiry, at: datetime, shared: dict | None) -> dict | None:
    """The contract's event window read (local files; the runner calls it on a worker thread)."""
    from ideas.ideas.event_check import for_card
    return for_card(underlying=root, kind="OPTION", expiry=expiry, horizon=None, now=at, shared=shared)


async def check_all(decisions: list, deps, day: date, at: datetime, regimes: dict | None = None) -> list:
    """Every ALERTED decision checked at fire time: an F&O-banned stock (or an unknown ban list) is REFUSED ``fo_ban``
    (fails closed); the others carry the results and against-the-market words beside their risk, IV and decay.
    ``deps.ban``: the day's ban status reader (None: not judged). ``regimes``: trigger id -> NIFTY's regime word."""
    if not any(d.state == record.ALERTED for d in decisions):
        return decisions
    reader = getattr(deps, "ban", None)
    ban = await asyncio.to_thread(reader, day) if reader is not None else None
    if reader is not None and ban is None and _live(deps):
        # T-3494 (review 13 Nov): a live lane whose ban reader has no store to read (ban_gate.status -> None) never
        # alerts a stock unjudged: the status is unknown, so new_entry_block refuses it (fails closed; indices never)
        _log.warning("option_lane_ban_store_missing day=%s", day.isoformat())
        ban = {"date": day.isoformat(), "loaded": False, "symbols": frozenset(), "basis": "NONE", "basis_date": None,
               "label": None, "information_only": False}
    try:
        from ideas.ideas.event_check import shared_inputs
        events_in = await asyncio.to_thread(shared_inputs)
    except Exception:  # noqa: BLE001 - each alert reads its own (or says unknown)
        _log.warning("option_lane_event_inputs_unreadable", exc_info=True)
        events_in = None
    params = getattr(deps, "params", {})
    return [d if d.state != record.ALERTED else
            await asyncio.to_thread(judge, d, ban, at, events_in, params, (regimes or {}).get(d.trigger.trigger_id))
            for d in decisions]


def _live(deps) -> bool:
    """The lane runs on a LIVE store (the service, or its sandbox copy); a store that names no mode counts as live."""
    mode = getattr(getattr(getattr(deps, "recorder", None), "store", None), "mode", None)
    return mode in (None, "LIVE")


def judge(d, ban: dict | None, at: datetime, events_in: dict | None, params: dict, regime: str | None):
    """One ALERTED decision at fire time (reads the risk config, the schedule and the event files: a worker thread)."""
    refusal = ban_refusal(d.trigger.root, ban)
    if refusal:
        banned = check.Verdict(False, FO_BAN, True, refusal, dict(d.verdict.facts) if d.verdict else {})
        return replace(d, state=record.REFUSED, words=refusal, verdict=banned, entry=None, stop=None, targets=())
    event = event_check_for(d.trigger.root, d.contract.expiry, at, events_in)
    priced = price_facts(getattr(d.trigger, "spot", None), d.contract, float(d.entry), float(d.stop), at, params)
    return replace(d, context={**priced, "results": results_line(event),
                               "against_market": against_market(getattr(d.contract, "option_type", None), regime)})


async def check_scored(scored: list, deps, day: date, at: datetime, regimes: dict | None = None) -> list:
    """``check_all`` on the runner's (decision, score) pairs; the scores stay with their decisions."""
    checked = await check_all([d for d, _ in scored], deps, day, at, regimes)
    return [(d, score) for d, (_, score) in zip(checked, scored)]
