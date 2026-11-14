"""T-3447 (13 Nov 2026): futures trade prices from the DATED contract held on each session, never from a continuous series.

The adjusted continuous series (``backtest.core.continuous``, ``Cache.continuous_futures``) is ratio back-adjusted: its old
bars are not prices that traded, and a hold that crosses a roll reads the roll step (NIFTY: about +40 % over 10 years before
adjustment) or the adjustment's removal of it as if it were the trade's move. It may feed indicators (continuity) only. A
futures trade is priced here from the contract that was the near month on its entry session, and a hold that crosses that
contract's expiry is rolled: the old contract closes at its last bar, the next one opens at the next session's open, and each
leg is one round trip on the dated cost schedule (config/costs.yaml ``futures`` via ``fee_pct`` of the leg's entry day).

Contract bars (``book_from_continuous``): the store holds no per-contract futures day history (Kite serves none for an expired
contract), but Kite's continuous series AS STORED (``adjusted=False``) is the near-month contract's own traded bar on each
session (Kite docs: stitched, not adjusted; T-3411). Each raw bar is given to its dated contract by the modelled monthly expiry
calendar (``continuous.monthly_expiries``, holidays through shared.session) and the measured roll step (``continuous.step_days``,
the same detector the adjustment uses): bars from the previous roll step up to this one, never after the contract's expiry,
belong to it. A month whose roll step is not measured leaves ``ROLL_WINDOW_SESSIONS`` sessions each side of its modelled roll
unattributed, and so does any session after an expiry but before the measured step. ATTRIBUTION IS A HEURISTIC (UNCALIBRATED):
NSE's daily F&O bhavcopy (every contract's own OHLC) is the primary source that would replace it.

Exclusions (labelled, never priced from a continuous series): ``NO_CONTRACT_DATA`` (the contract has no bar on a session the
trade needs), ``ROLL_GAP`` (the next contract has no bar on the session after the old one's last), ``CORPORATE_ACTION_IN_HOLD``
(NSE adjusts open contracts on a split / bonus ex-date, so a raw price before it is not comparable with one after),
``NO_EXIT_DAY`` (the event carries no exit session).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta

LABEL = "DATED_CONTRACT: near-month contract of the entry session, rolled at expiry (last bar -> next session's open)"
SOURCE_KITE_RAW = ("KITE_CONTINUOUS raw bars attributed to the dated contract Kite held (modelled expiry calendar + measured "
                   "roll step; attribution UNCALIBRATED)")
NO_CONTRACT_DATA = "NO_CONTRACT_DATA"
ROLL_GAP = "ROLL_GAP"
CORPORATE_ACTION_IN_HOLD = "CORPORATE_ACTION_IN_HOLD"
NO_EXIT_DAY = "NO_EXIT_DAY"
NO_RATE = "NO_RATE"
DIFF_EPS_PCT = 1e-6        # a dated gross further than this from the series gross counts as priced differently


def empty_book(reason: str) -> dict:
    return {"contracts": {}, "expiries": [], "sessions": [], "actions": [], "unattributed": [], "label": SOURCE_KITE_RAW,
            "unavailable": reason}


def book_from_continuous(underlying: str, raw, cash, model: dict, holidays: dict | None = None) -> dict:
    """The dated contracts of ``underlying`` from its RAW continuous day bars ``raw`` and cash / index day bars ``cash``:
    {"contracts": {expiry: {session: Bar}}, "expiries", "sessions" (the cash calendar), "actions" (split / bonus days),
    "unattributed" (raw sessions given to no contract), "label"}. No cash bars: no contract (the roll steps are measured
    against them), ``unavailable`` says why."""
    from backtest.core import continuous as c
    if not raw:
        return empty_book("no continuous futures bars stored")
    if not cash:
        return empty_book("no cash day series to measure the roll steps against")
    days = [b.session for b in raw]
    ratios = c.step_ratios(raw, cash)
    steps = {d: (r - 1) * 100 for d, r in ratios.items()}
    links = {date.fromisoformat(g["resume"]) for g in c.gaps(raw, cash) if g["hole"]}
    from backtest.core import nse_adjustments
    actions, _ = nse_adjustments.check(underlying, c.corporate_actions(raw, cash, links))   # T-3429: NSE's record
    excluded = links | set(actions)
    expiries = c.monthly_expiries(underlying, days[0], days[-1] + timedelta(days=40), model, holidays)
    # (end of contract k exclusive, start of contract k + 1) per expiry
    bounds: list[tuple[date | None, date | None]] = []
    for e in expiries:
        i = bisect_right(days, e)
        if i >= len(days):
            bounds.append((None, None))         # the live contract: no roll inside the stored span
            continue
        modelled = days[i]
        if modelled in links:                   # the first bar after an F&O hole: the expiry rule alone decides
            bounds.append((modelled, modelled))
            continue
        found, _ = c.step_days(steps, [modelled], excluded)
        if found:
            bounds.append((found[0], found[0]))
        else:                                   # roll not measured: the window around it stays unattributed
            w = c.ROLL_WINDOW_SESSIONS
            bounds.append((days[max(0, i - w)], days[min(len(days) - 1, i + w)]))
    contracts: dict[date, dict] = {}
    unattributed = []
    for b in raw:
        s = b.session
        k = bisect_left(expiries, s)            # the first expiry on or after s: the calendar's near month
        owner = None
        if k < len(expiries):
            end, _ = bounds[k]
            prev_start = bounds[k - 1][1] if k > 0 else None
            if (end is None or s < end) and (prev_start is None or s >= prev_start):
                owner = expiries[k]
            elif end is not None and s >= bounds[k][1] and k + 1 < len(expiries):
                owner = expiries[k + 1]         # Kite rolled on or before the expiry day itself
        if owner is None:
            unattributed.append(s)
        else:
            contracts.setdefault(owner, {})[s] = b
    sessions = sorted({b.session for b in cash} | set(days))
    return {"contracts": contracts, "expiries": expiries, "sessions": sessions, "actions": sorted(actions),
            "unattributed": unattributed, "label": SOURCE_KITE_RAW}


def price_trade(ev: dict, book: dict, costs: dict, *, entry_at=None, exit_at=None, leg_cost=None, label: str = LABEL) -> dict:
    """``ev`` (a research_rules event with ``entry_day`` (open) and ``exit_day`` (close), ``side``) priced on the dated
    contracts of ``book``: entry_price / exit_price / gross_pct / cost_pct / net_pct, its ``legs`` and ``rolls``; the
    series' own figures kept as ``series_*``. A trade that cannot be priced gets ``excluded`` (a reason) and no figures.
    T-3454 hooks: ``entry_at(bar)`` / ``exit_at(bar)`` price the trade's FIRST entry and LAST exit on their contract bar (default
    its open / close; a roll is always last close -> next open), ``leg_cost(leg, side)`` one leg's round trip in % (default
    ``fee_pct`` of the leg's entry day); either may give None (no figure: excluded, never priced as free)."""
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    entry_at = entry_at or (lambda bar: bar.open)
    exit_at = exit_at or (lambda bar: bar.close)
    leg_cost = leg_cost or (lambda leg, side: fee_pct(costs, date.fromisoformat(leg["entry_day"])))
    kept = {"series_gross_pct": ev.get("gross_pct"), "series_net_pct": ev.get("net_pct"),
            "series_entry_price": ev.get("entry_price"), "series_exit_price": ev.get("exit_price"), "price_source": label}

    def out(reason: str, detail: str) -> dict:
        return {**ev, **kept, "gross_pct": None, "net_pct": None, "cost_pct": None, "entry_price": None, "exit_price": None,
                "excluded": reason, "excluded_detail": detail}

    if not ev.get("entry_day") or not ev.get("exit_day"):
        return out(NO_EXIT_DAY, "the event carries no entry or exit session")
    entry_day, exit_day = date.fromisoformat(ev["entry_day"]), date.fromisoformat(ev["exit_day"])
    hit = [d for d in book["actions"] if entry_day < d <= exit_day]
    if hit:
        return out(CORPORATE_ACTION_IN_HOLD, f"split / bonus on {hit[0].isoformat()}")
    expiries, sessions = book["expiries"], book["sessions"]
    k = bisect_left(expiries, entry_day)
    legs, start = [], entry_day
    while True:
        if k >= len(expiries):
            return out(NO_CONTRACT_DATA, f"no contract listed after {start.isoformat()}")
        expiry = expiries[k]
        bars = book["contracts"].get(expiry) or {}
        first = bars.get(start)
        if first is None:
            reason = NO_CONTRACT_DATA if not legs else ROLL_GAP
            return out(reason, f"contract {expiry.isoformat()} has no bar on {start.isoformat()}")
        if exit_day <= expiry:
            last = bars.get(exit_day)
            if last is None:
                return out(NO_CONTRACT_DATA, f"contract {expiry.isoformat()} has no bar on {exit_day.isoformat()}")
            legs.append(_leg(expiry, start, entry_at(first) if not legs else first.open, exit_day, exit_at(last)))
            break
        held = [s for s in bars if start <= s <= expiry]
        close_day = max(held)
        legs.append(_leg(expiry, start, entry_at(first) if not legs else first.open, close_day, bars[close_day].close))
        i = bisect_right(sessions, close_day)
        if i >= len(sessions):
            return out(ROLL_GAP, f"no session after {close_day.isoformat()}")
        start, k = sessions[i], k + 1
    side = int(ev["side"])
    if any(leg["entry"] is None or leg["exit"] is None for leg in legs):
        return out(NO_CONTRACT_DATA, "a leg's price is unknown on its contract bar")
    points = sum(side * (leg["exit"] - leg["entry"]) for leg in legs)
    gross = points / legs[0]["entry"] * 100
    each = [leg_cost(leg, side) for leg in legs]
    if any(c is None for c in each):
        return out(NO_RATE, "a futures rate the charges formula needs is missing on a leg's day")
    cost = sum(each)
    return {**ev, **kept, "entry_price": legs[0]["entry"], "exit_price": legs[-1]["exit"], "gross_pct": gross,
            "cost_pct": cost, "traded_cost_pct": cost, "net_pct": gross - cost, "legs": legs, "rolls": len(legs) - 1}


def _leg(expiry: date, entry_day: date, entry: float | None, exit_day: date, exit_price: float | None) -> dict:
    return {"contract_expiry": expiry.isoformat(), "entry_day": entry_day.isoformat(), "entry": None if entry is None else float(entry),
            "exit_day": exit_day.isoformat(), "exit": None if exit_price is None else float(exit_price)}


def reprice(events: list[dict], book: dict, costs: dict) -> tuple[list[dict], list[dict]]:
    """(priced, excluded): every closed event (``gross_pct`` set) priced on the dated contracts."""
    priced, excluded = [], []
    for ev in events:
        if ev.get("gross_pct") is None:
            continue
        got = price_trade(ev, book, costs)
        (excluded if got.get("excluded") else priced).append(got)
    return priced, excluded


def audit(priced: list[dict], excluded: list[dict]) -> dict:
    """How the dated prices differ from the series' own: trades, priced differently, excluded by reason, rolled, the
    gross difference (series minus dated, % of entry) and both mean nets."""
    diffs = [t["series_gross_pct"] - t["gross_pct"] for t in priced if t.get("series_gross_pct") is not None]
    moved = [d for d in diffs if abs(d) > DIFF_EPS_PCT]
    reasons: dict[str, int] = {}
    for t in excluded:
        reasons[t["excluded"]] = reasons.get(t["excluded"], 0) + 1
    series_net = [t["series_net_pct"] for t in priced + excluded if t.get("series_net_pct") is not None]

    def mean(v):
        return round(sum(v) / len(v), 4) if v else None
    return {"trades": len(priced) + len(excluded), "dated_priced": len(priced), "priced_differently": len(moved),
            "rolled": sum(1 for t in priced if t.get("rolls")), "excluded": len(excluded), "excluded_by_reason": reasons,
            "mean_signed_diff_pct": mean(diffs), "mean_abs_diff_pct": mean([abs(d) for d in moved]),
            "max_abs_diff_pct": round(max((abs(d) for d in moved), default=0.0), 4),
            "sum_signed_diff_pct": round(sum(diffs), 4),
            "mean_net_series_pct": mean(series_net), "mean_net_dated_pct": mean([t["net_pct"] for t in priced])}
