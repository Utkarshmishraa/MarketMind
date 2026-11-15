"""T-3423 (12 Nov 2026): the one adjusted reader of Kite's continuous futures DAY series (``Cache.continuous_futures``).

T-3411 measured the series as stored: Kite stitches the near-month contract and switches to the next one around each monthly
expiry without any back-adjustment (Kite docs, shared.contracts.kite_history CONTINUOUS_ROLL_BASIS: no roll day stated, no
adjustment). So the stored NIFTY series carries a +0.34 % median step on each roll day (about +40 % over 10 years the index
never made) and a stock's futures bars keep the pre-split / pre-bonus prices that its cash day bars no longer show (RELIANCE
7 Sep 2017 bonus, a -104.7 % basis step). This module turns the stored bars into one series a rule may read.

Method (``ADJUSTED_METHOD``): SPOT-REFERENCED RATIO BACK-ADJUSTMENT. On each step day ``i`` (a roll, a split / bonus, or the
first bar after an F&O hole) every earlier bar is multiplied by

    ratio_i = (F_i / F_{i-1}) / (C_i / C_{i-1})

(F the futures close, C the cash / index close of the same two sessions), so the futures return of the step day becomes the
cash return of that day and the jump is gone; the newest bars stay exactly as Kite gave them.

* Why RATIO and not the difference (Panama) method: every backtest reading is a % of entry (net % after % costs), and a
  ratio keeps each bar-to-bar % move as Kite stored it, while a point shift distorts the % moves of old bars by the summed
  roll points (+40 % on NIFTY over 10 years) and can push an old stock price below zero after a big split. A split or a
  bonus is a ratio by nature, so one multiplicative pass removes rolls and corporate actions alike. Price: an old bar's
  absolute level is not the price that traded (points, tick sizes, lot values): such reads use ``adjusted=False``.
* Why SPOT-REFERENCED: the true roll gap is the next contract's close less the expiring one's on the same session, and
  Kite's continuous series holds only one contract per day. The cash series measures the gap instead; the day's genuine
  basis change (median 0.07 % on NIFTY) is removed with it. NSE's daily F&O files (T-3238) would give the true gap.
* Corporate actions: the cash day store holds Kite's own split- and bonus-adjusted candles (Kite re-adjusts past candles
  on the ex-date: shared.contracts.kite_history READJUST_*, the T-820 / T-2798 refetch keeps the store on Kite's latest
  adjustment). That adjusted cash series IS the corporate-action source here: no second table. A session where the futures
  close moved beyond ``CORPORATE_ACTION_STEP_PCT`` while the cash did not, and the basis level stayed shifted by that ratio
  (``corporate_actions``), is a split / bonus the futures bars missed; prices before it take its ratio and volumes before it
  the inverse (the same holding in the new share count). An ex-dividend day (the cash falls, the futures do not: VEDL Apr
  2017) and a one-day basis spike are not adjusted. Open interest is not part of a Bar and is not read.
* Roll days come from the repo's own contract calendar: the engine's modelled monthly expiries (``expiry_weekday`` with the
  dated per-index NSE history in config engine.modelled, holidays from shared.session through ``previous_trading_day``),
  never a fixed rule. Kite's roll session is undocumented (T-3411: usually the first session after the expiry, sometimes the
  expiry day or a later one), so each month's roll is the largest basis step within ``ROLL_WINDOW_SESSIONS`` of the first
  session after the modelled expiry. The store's meta records only the live token of each fetch (``live_tokens_seen``), not
  the stitched contracts, so it cannot date a roll.
* Holes: a run of ``HOLE_MIN_SESSIONS`` or more cash sessions with no futures bar is an F&O exit and re-entry (T-3411: 22
  stocks, 400-1,775 sessions). The series is split there into ``segments``: a rule runs per segment, so no bar is bridged.
  The first bar after a hole is still a ratio step (any split while the stock was out of F&O is in it), so the older
  segment's prices stay on the cash series' scale. Shorter runs (a day Kite lost, 19 May 2017) are listed in ``gaps``.

* T-3411 part 2 (15 Nov 2026): NSE's own contracts where the F&O store holds them (``dated``: ``fo_bhavcopy.Store.future_bars``, from
  2018). Each session's contract Kite held is matched on NSE's closes (``held_contracts``); on a session where it switched contract the
  ratio is the TRUE roll gap, (K_i / K_{i-1}) / (N_i / N_{i-1}) with N the new contract's own NSE closes, so the step day takes the
  contract's own move, not the cash move (the cash reference also removed the day's basis change and, near an ex-dividend day, the
  dividend: measured +0.09 % a roll left on NIFTY 2018-2024, ``backtest.tools.roll_bias_study``). A modelled roll on a matched session
  is not looked for again; sessions before the store, or unmatched, keep the spot-referenced step. Every NSE-confirmed adjustment day
  of the stock (``nse_adjustments.confirmed_days``) is a corporate-action step even where the detector missed it.

HEURISTICS (UNCALIBRATED, not market rules): ROLL_WINDOW_SESSIONS, CORPORATE_ACTION_STEP_PCT, PERSIST_SESSIONS,
HOLE_MIN_SESSIONS, MATCH_PCT.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date

ADJUSTED_LABEL = "KITE_CONTINUOUS adjusted"
RAW_LABEL = "KITE_CONTINUOUS raw: carry-cost reads only"
ADJUSTED_METHOD = ("RATIO_BACK_ADJUSTED: rolls on NSE's dated contract closes where the F&O store holds them (else spot-referenced), "
                   "splits / bonuses and F&O hole links; newest bars as Kite gave them")
RAW_METHOD = "none: prices as Kite stitched them (roll jumps and unadjusted splits / bonuses included)"
ROLL_WINDOW_SESSIONS = 3          # sessions each side of the first session after a modelled expiry where Kite's roll step is looked for
CORPORATE_ACTION_STEP_PCT = 4.0   # futures move and basis step both beyond this: a split / bonus (a 1:20 bonus is -4.8 %)
PERSIST_SESSIONS = 5              # bars each side whose median basis must show the same shift (a split persists, a spike reverts)
HOLE_MIN_SESSIONS = 15            # missing cash sessions in a row that mean an F&O exit: shorter than one monthly contract's life
MATCH_PCT = 0.25                  # Kite's close (times its own adjustment factor) within this % of a dated NSE close: Kite held that contract


def monthly_expiries(underlying: str, first: date, last: date, model: dict, holidays: dict | None = None) -> list[date]:
    """The modelled monthly expiries of ``underlying`` from ``first``'s month to ``last``'s month (holiday -> previous trading day)."""
    from backtest.core.engine import expiry_weekday, last_weekday, previous_trading_day
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        wd = expiry_weekday(date(y, m, 1), model, underlying, "monthly")
        out.append(previous_trading_day(last_weekday(y, m, wd), holidays))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def roll_days(sessions: list[date], expiries: list[date]) -> list[date]:
    """The first held session strictly after each expiry (Kite's continuous series has switched contract by then)."""
    out = []
    for e in expiries:
        nxt = next((s for s in sessions if s > e), None)
        if nxt is not None and (not out or out[-1] != nxt):
            out.append(nxt)
    return out


def step_ratios(fut, cash) -> dict[date, float]:
    """session -> ratio (F_i / F_{i-1}) / (C_i / C_{i-1}) of each futures bar after the previous one, both sessions with a cash close."""
    c = {b.session: b.close for b in cash}
    out = {}
    for prev, bar in zip(fut, fut[1:]):
        c0, c1 = c.get(prev.session), c.get(bar.session)
        if c0 and c1 and prev.close:
            out[bar.session] = (bar.close / prev.close) / (c1 / c0)
    return out


def basis_steps(fut, cash) -> dict[date, float]:
    """session -> the day's step of the futures-over-cash basis, in % (futures close-to-close move less the cash one)."""
    c = {b.session: b.close for b in cash}
    out, prev = {}, None
    for b in fut:
        close = c.get(b.session)
        if close is None or close <= 0:
            prev = None
            continue
        basis = b.close / close - 1
        if prev is not None:
            out[b.session] = (basis - prev) * 100
        prev = basis
    return out


def gaps(fut, cash) -> list[dict]:
    """Runs of cash sessions inside the futures span with no futures bar: {after, resume, missing_sessions, hole}."""
    if not fut:
        return []
    held = {b.session for b in fut}
    inside = [b.session for b in cash if fut[0].session <= b.session <= fut[-1].session]
    out, run = [], []
    for d in inside:
        if d in held:
            if run:
                after = max(s for s in held if s < run[0])
                out.append({"after": after.isoformat(), "resume": d.isoformat(), "missing_sessions": len(run),
                            "hole": len(run) >= HOLE_MIN_SESSIONS})
                run = []
        else:
            run.append(d)
    return out


def corporate_actions(fut, cash, excluded: set[date] | frozenset = frozenset()) -> list[date]:
    """The sessions where the futures bars carry a split / bonus the (Kite-adjusted) cash bars do not: the futures close moved
    beyond CORPORATE_ACTION_STEP_PCT, the step ratio did too (the cash did not follow), and the basis LEVEL stayed shifted by
    about that ratio (median of PERSIST_SESSIONS bars after against before). A one-day basis spike (COVID crash, an illiquid
    print) reverts and is left alone; an ex-dividend day moves the cash, not the futures, and is left alone too."""
    c = {b.session: b.close for b in cash}
    basis = [(b.close / c[b.session] - 1) if c.get(b.session) else None for b in fut]
    ratios = step_ratios(fut, cash)
    limit = CORPORATE_ACTION_STEP_PCT / 100
    out = []
    for i in range(1, len(fut)):
        d, r = fut[i].session, ratios.get(fut[i].session)
        if r is None or d in excluded or abs(r - 1) <= limit or abs(fut[i].close / fut[i - 1].close - 1) <= limit:
            continue
        pre = [v for v in basis[max(0, i - PERSIST_SESSIONS): i] if v is not None]
        post = [v for v in basis[i: i + PERSIST_SESSIONS] if v is not None]
        if not pre or not post:
            continue
        shift = (1 + _median(post)) / (1 + _median(pre)) - 1
        if abs(shift - (r - 1)) < abs(r - 1) / 2:
            out.append(d)
    return out


def _median(v: list[float]) -> float:
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def step_days(steps: dict[date, float], rolls: list[date],
              excluded: set[date] | frozenset = frozenset()) -> tuple[list[date], list[date]]:
    """(roll steps, modelled rolls with no measurable step): for each modelled roll day the session with the largest basis
    step within ROLL_WINDOW_SESSIONS measured steps of it, never an ``excluded`` (corporate-action, hole link) session."""
    from bisect import bisect_left
    days = sorted(steps)
    taken = set(excluded)
    found, missed = [], []
    for r in rolls:
        i = bisect_left(days, r)
        near = [d for d in days[max(0, i - ROLL_WINDOW_SESSIONS): i + ROLL_WINDOW_SESSIONS + 1]
                if d not in taken and abs((d - r).days) <= 2 * ROLL_WINDOW_SESSIONS + 4]   # never a step weeks away (a gap)
        if not near:
            missed.append(r)
            continue
        top = max(near, key=lambda d: abs(steps[d]))
        if not found or found[-1] != top:
            found.append(top)
    return found, missed


def back_adjusted(fut, ratios: dict[date, float], price_days: list[date], volume_days: list[date]) -> list:
    """``fut`` with every bar before each of ``price_days`` multiplied by that day's ratio, and every volume before each of
    ``volume_days`` (splits / bonuses) divided by it. The newest bars stay as Kite gave them."""
    pos = {b.session: i for i, b in enumerate(fut)}
    price, volume = [1.0] * len(fut), [1.0] * len(fut)
    for days, factor, invert in ((price_days, price, False), (volume_days, volume, True)):
        for d in days:
            i, r = pos.get(d), ratios.get(d)
            if not i or not r:
                continue
            for j in range(i):
                factor[j] *= (1 / r) if invert else r
    return [replace(b, open=b.open * p, high=b.high * p, low=b.low * p, close=b.close * p, volume=b.volume * v)
            for b, p, v in zip(fut, price, volume)]


def held_contracts(fut, dated: dict) -> dict:
    """session -> (expiry, NSE close, % off, scale break) of the dated contract Kite held (``dated``: {expiry: {session: bar}}).

    Kite's STOCK series carries its own adjustment factor, constant between corporate actions (15 Nov 2026, copied store: RELIANCE
    2019-2023 exactly half NSE's close, the 2024 bonus; INFY about 4.5 % under it), its index series none. The held contract is the one,
    never of an earlier expiry than the last held, whose NSE close over Kite's is nearest the previous session's factor within MATCH_PCT
    (on a roll the new contract keeps the factor, the expiring one does not). A session with none within it is a SCALE BREAK (Kite's
    factor changed): the front contract is taken and its factor carried on; no step touching it is read."""
    by_day: dict = {}
    for expiry, bars in dated.items():
        for d, bar in bars.items():
            by_day.setdefault(d, []).append((expiry, float(bar.close)))
    out, scale, last = {}, None, None
    for b in fut:
        rows = sorted(r for r in by_day.get(b.session, []) if r[0] >= b.session)
        if not rows or not b.close:
            scale = None
            continue
        later = [r for r in rows if last is None or r[0] >= last]   # Kite never rolls back to an earlier expiry
        if scale is not None and later:
            expiry, close = min(later, key=lambda r: abs(r[1] / b.close / scale - 1))
            off = (close / b.close / scale - 1) * 100
            if abs(off) <= MATCH_PCT:
                out[b.session], last = (expiry, close, off, False), expiry
                continue
        expiry, close = rows[0]
        scale, last = close / b.close, expiry
        out[b.session] = (expiry, close, 0.0, True)
    return out


def contract_returns(fut, held: dict, dated: dict, actions=frozenset()) -> dict:
    """session -> the held contract's own close-to-close return (both sessions matched, its bar on the session before); none on a scale
    break or on an NSE adjustment day (``actions``: the contract's own price steps by the split / bonus there, no market move)."""
    out = {}
    for prev, bar in zip(fut, fut[1:]):
        if prev.session not in held or bar.session not in held or held[bar.session][3] or bar.session in actions:
            continue
        before = dated.get(held[bar.session][0], {}).get(prev.session)
        if before is not None and before.close:
            out[bar.session] = held[bar.session][1] / float(before.close) - 1
    return out


def dated_rolls(fut, held: dict, truth: dict) -> dict[date, float]:
    """session -> the true roll ratio (1 + Kite's step) / (1 + the new contract's own return) of every session Kite switched contract."""
    out = {}
    for prev, bar in zip(fut, fut[1:]):
        p, d = prev.session, bar.session
        if p in held and d in held and held[p][0] != held[d][0] and d in truth and prev.close:
            out[d] = (bar.close / prev.close) / (1 + truth[d])
    return out


def segments(fut, found_gaps: list[dict]) -> list[list]:
    """``fut`` split at every hole (an F&O exit and re-entry): no bar of one segment follows a bar of another."""
    resumes = {date.fromisoformat(g["resume"]) for g in found_gaps if g["hole"]}
    out: list[list] = []
    for b in fut:
        if not out or b.session in resumes:
            out.append([])
        out[-1].append(b)
    return out


def adjust(underlying: str, fut, cash, model: dict, holidays: dict | None = None, dated: dict | None = None) -> dict:
    """The adjusted series of ``fut`` against its cash / index day bars ``cash`` and, where held, NSE's dated contracts ``dated``
    ({expiry: {session: bar}}, T-3411): {bars, segments, gaps, adjustment}."""
    found_gaps = gaps(fut, cash)
    if not fut:
        return {"bars": [], "segments": [], "gaps": [], "adjustment": None}
    ratios = step_ratios(fut, cash)
    steps = {d: (r - 1) * 100 for d, r in ratios.items()}
    links = {date.fromisoformat(g["resume"]) for g in found_gaps if g["hole"]}
    expiries = [e for e in monthly_expiries(underlying, fut[0].session, fut[-1].session, model, holidays) if e < fut[-1].session]
    modelled = [d for d in roll_days([b.session for b in fut], expiries) if d not in links]   # a hole link carries its roll
    from backtest.core import nse_adjustments
    record = nse_adjustments.load()
    detected, checks = nse_adjustments.check(underlying, corporate_actions(fut, cash, links), record)   # T-3429: NSE's record
    added = sorted(d for d in nse_adjustments.confirmed_days(underlying, record)   # T-3411: NSE days the detector missed
                   if d in ratios and d not in links and d not in detected)
    actions = sorted(set(detected) | set(added))
    switch, covered = {}, set()
    if dated:
        held = held_contracts(fut, dated)
        covered = {d for d, h in held.items() if not h[3]}
        switch = {d: r for d, r in dated_rolls(fut, held, contract_returns(fut, held, dated, set(actions))).items()
                  if d not in links and d not in actions}
    rolls, missed = step_days(steps, [d for d in modelled if d not in covered], links | set(actions) | set(switch))
    linked = sorted(d for d in links if d in ratios)
    split_links = [d for d in linked if abs(steps[d]) > CORPORATE_ACTION_STEP_PCT]   # a split while out of F&O
    big_added = [d for d in added if abs(steps[d]) > CORPORATE_ACTION_STEP_PCT]
    bars = back_adjusted(fut, {**ratios, **switch}, sorted(rolls + list(switch) + actions + linked),
                         sorted(detected + big_added + split_links))
    report = {"roll_steps": len(rolls) + len(switch), "roll_steps_dated": len(switch), "roll_steps_spot": len(rolls),
              "modelled_rolls": len(modelled), "rolls_unmeasured": [d.isoformat() for d in missed],
              "roll_steps_removed_pct": round(sum(steps[d] for d in rolls) + sum((r - 1) * 100 for r in switch.values()), 3),
              "corporate_actions": [{"day": d.isoformat(), "ratio": round(ratios[d], 5)} for d in actions],
              "corporate_action_checks": checks, "nse_days_added": [d.isoformat() for d in added],
              "hole_links": [d.isoformat() for d in linked],
              "holes_unlinked": sorted(d.isoformat() for d in links - set(linked)),
              "heuristics": {"roll_window_sessions": ROLL_WINDOW_SESSIONS,
                             "corporate_action_step_pct": CORPORATE_ACTION_STEP_PCT, "persist_sessions": PERSIST_SESSIONS,
                             "hole_min_sessions": HOLE_MIN_SESSIONS, "match_pct": MATCH_PCT, "status": "UNCALIBRATED"}}
    return {"bars": bars, "segments": segments(bars, found_gaps), "gaps": found_gaps, "adjustment": report}
