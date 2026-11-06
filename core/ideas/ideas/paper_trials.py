"""Forward paper trials as live paper ideas (owner 5 Nov 2026 16:10: NO shadow mode).

A pre-registered research rule is run on the live index bars and every trade it would make is a real, stored idea of
its own family, shown on the Desk under "Being tested on paper" with its reason. The idea is stored with ``notify`` false,
reason ``paper_trial``. T-3110 (owner 6 Nov 2026): IdeaStore.save_ideas also raises an alert labelled PAPER TRIAL under the flow
rule of any idea, ALERT_ONLY: nothing to approve, never Ready to take. It is never Ready - verified: the one paper ledger records
its paper result (it reads the idea and its events, never the inbox, so the alert changes no measurement), and the owner's proof
rule (card_readiness.type_proof: >= 30 priced paper ideas with rupee AND R averages after costs positive, the backtest
supporting it, the new evidence verified) is the only way out of paper. Nothing here approves, certifies, sizes or
places anything.

The trials (each rule and every number is the pre-registration's, core/backtest/studies, read and checked against the
sha256 recorded below when the file was committed; a file that does not match runs nothing, fails closed):

* T-2960 ``TRIAL_NIFTY_ORB60``: NIFTY 50 opening range (60 min), first 15-minute close beyond it, with the NIFTY day
  (shared.contracts.nifty_day.with_day, the T-2952 live rule), the efficiency-ratio chop filter and a 1 R stepped trail
  (T-2954: the only variant of 100 that met the proof rule; thin edge).
* T-2965 ``TRIAL_NIFTY_GAPDOWN_GO``: a session opening below the previous session's low; PE on the first 5-minute close
  below the 30-minute opening range, stop at the range high, 2 R, flat by the plan exit (T-2882).
* T-2782 / T-2769 ``TRIAL_BANKNIFTY_ST30``: NIFTY BANK Supertrend(7,4) flip on 30-minute bars, ATM option the flip's
  way, stop at the line, exit on the opposite flip or the plan exit (T-2642 matrix: PROMISING).

Fixed rules (as the studies' walk, backtest.tools.strategy_matrix_study): signals on COMPLETED bars, entry at the next
5-minute bar's open, the structural stop clipped to a % of the entry, stop first on a bar touching stop and target, an
open through the stop fills at the open, one trade a session, signal bars from the close of the first 5-minute bar of
the continuous open (shared.session.grid_open) to ``entry_until_minutes_before_exit`` before the plan exit, flat at the
close of the 5-minute bar ending at the plan exit (ideas.yaml plan_exit through shared.session: lifecycle.plan_exit_time).
Every time is read through shared.session; a day it cannot answer for runs nothing (fail closed).

The option leg is the ATM contract of the nearest expiry at least ``min_days_to_expiry`` calendar days out, priced from
its own traded 1-minute bars (PAPER: the first price in the entry slot, the last in the exit slot). The card's premium
stop and target are the index levels times ``option_delta``: a MODELLED display approximation; the trial's exits are
decided on the index rules. Pure: the caller passes the bars, the contracts and the clock.

T-2981 (owner decision 6 Nov 2026): a trial earns evidence by recording its contract's real quotes. From the signal on the
pass leases the contract and tapes its live quote (IdeasService._tape_trial_quotes); the paper ledger's entry is then a
recorded price (TAPE) when a quote exists within 60 s of the entry, otherwise it stays FALLBACK = MODELLED, labelled, and
never counts. Evidence only: no gate reads it. The proof rule's backtest check still fails closed for a trial type: no
backtest family row tests it (type_lifecycle.backtest_evidence), and a pre-registration is not a certified backtest.
"""
from __future__ import annotations

import functools
import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from ideas.ideas.lifecycle import PLAN_EXIT_REASON, Idea, open_idea, plan_exit_time, stable_id
from ideas.ideas.options import Contract
from ideas.ideas.series import IST, Bar

STUDIES = Path(__file__).resolve().parents[2] / "backtest" / "studies"
LABEL = "PAPER TRIAL"
SILENT_REASON = "paper_trial"   # the notify reason of every trial idea (policy.apply_notification_budget keeps it)
STEP = timedelta(minutes=5)
WAITING_ENTRY = "waiting for the entry bar"   # plan()'s answer between the signal and the entry bar's first minute


@dataclass(frozen=True)
class Trial:
    ticket: str
    family: str
    kind: str        # orb | gap_down | supertrend
    symbol: str      # the index the rule reads (the staged lane's index target name)
    root: str        # its option root (the stored idea's symbol, as the staged index ideas)
    prereg: str      # the pre-registration file in core/backtest/studies
    sha256: str      # of that file as committed (LF line endings), recorded here when it was committed
    words: str       # the rule in one plain line (the card's reason)


TRIALS = (
    Trial("T-2960", "TRIAL_NIFTY_ORB60", "orb", "NIFTY 50", "NIFTY",
          "t2960_nifty_orb60_forward_trial_preregistration.json",
          "46a4b3656eddd0ed69ad90cf04772bba305f88d6f2d2cf7926f7a141abcc0963",
          "NIFTY 60-minute opening range break on a 15-minute close, with the NIFTY day, not choppy, 1 R trail"),
    Trial("T-2965", "TRIAL_NIFTY_GAPDOWN_GO", "gap_down", "NIFTY 50", "NIFTY",
          "t2965_nifty_gap_down_go_forward_trial_preregistration.json",
          "d8f00ed6974c82b71710d5dcd04c99e76e82c6980f787b65dd9743a423359fee",
          "NIFTY gap-down day: PE on the first 5-minute close below the 30-minute opening range, 2 R"),
    Trial("T-2782", "TRIAL_BANKNIFTY_ST30", "supertrend", "NIFTY BANK", "BANKNIFTY",
          "t2782_banknifty_st30_forward_trial_preregistration.json",
          "db0d1ab7f4793d6c06214f97ed0a19a1f39117f102f839c3ee1e8765efc3136d",
          "NIFTY BANK Supertrend(7,4) flip on 30-minute bars, out on the opposite flip"),
)
FAMILIES = frozenset(t.family for t in TRIALS)
BY_FAMILY = {t.family: t for t in TRIALS}
# T-3021 (owner 6 Nov 2026, T-2953: visible, never an alert until verified): the signal engine's 44 EMA signals are stored
# as paper ideas the same way (ideas/signal_router.py); their rule is signal_engine.yaml, so no Trial row here.
ENGINE_PAPER = {"INTRADAY_44EMA_PULLBACK": "T-3021"}
PAPER_FAMILIES = FAMILIES | frozenset(ENGINE_PAPER)


def is_trial(family: str | None) -> bool:
    return family in PAPER_FAMILIES


def silent_reason(family: str) -> dict:
    """The notify reason a paper idea is stored with (the Desk says it in words: Being tested on paper)."""
    ticket = ENGINE_PAPER[family] if family in ENGINE_PAPER else BY_FAMILY[family].ticket
    return {"reason": SILENT_REASON, "cap": None, "ticket": ticket}


@functools.lru_cache(maxsize=8)
def _read(path: str, sha: str) -> dict:
    raw = Path(path).read_bytes().replace(b"\r\n", b"\n")   # a Windows checkout may hold CRLF: hash as committed
    got = hashlib.sha256(raw).hexdigest()
    if got != sha:
        raise ValueError(f"{Path(path).name}: sha256 {got[:12]} is not the pre-registered {sha[:12]}: the trial runs "
                         "nothing until the file is the registered one (a change is a new pre-registration)")
    return json.loads(raw.decode("utf-8"))


def params_of(trial: Trial, root: Path | None = None) -> dict:
    """The trial's ``live_params`` from its pre-registration; raises (ValueError / OSError / KeyError) when the file is
    missing, changed or incomplete: the caller runs nothing for it (fail closed)."""
    return dict(_read(str((root or STUDIES) / trial.prereg), trial.sha256)["live_params"])


# ── bars ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def five_minute(bars: list[Bar], now: datetime) -> list[Bar]:
    """The complete 5-minute bars of closed 1-minute bars (Kite's 5-minute grid: minute // 5), in time order. A slot
    counts once its end has passed ``now`` and it holds a bar; a forming slot is never a bar."""
    slots: dict[datetime, list[Bar]] = defaultdict(list)
    for b in bars:
        if b.ts + timedelta(minutes=1) <= now:
            slots[b.ts.replace(minute=b.ts.minute // 5 * 5, second=0, microsecond=0)].append(b)
    out = []
    for start in sorted(slots):
        if start + STEP > now:
            continue
        g = sorted(slots[start], key=lambda b: b.ts)
        out.append(Bar(start, g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close,
                       sum(b.volume or 0 for b in g)))
    return out


def resample(day: list[Bar], n: int) -> list[tuple[int, Bar]]:
    """(index in ``day`` of its last 5-minute bar, bar) of the complete n x 5-minute bars counted from the session's
    first 5-minute bar (the studies' ``series``): a bucket needs n consecutive 5-minute bars."""
    if not day:
        return []
    t0 = day[0].ts
    buckets: dict[int, list[int]] = defaultdict(list)
    for i, b in enumerate(day):
        buckets[int((b.ts - t0) / STEP) // n].append(i)
    out = []
    for key in sorted(buckets):
        idx = buckets[key]
        if len(idx) != n or idx != list(range(idx[0], idx[0] + n)):
            continue
        g = [day[i] for i in idx]
        out.append((idx[-1], Bar(g[0].ts, g[0].open, max(b.high for b in g), min(b.low for b in g), g[-1].close, 0)))
    return out


def slot_price(option: list[Bar], start: datetime, first: bool) -> float | None:
    """The option's first (``first``: its open) or last (its close) traded price in the 5-minute slot from ``start``;
    for the last, the latest close before the slot's end when the slot itself has no trade. None when unknown."""
    inside = [b for b in option if start <= b.ts < start + STEP]
    if inside:
        return float(min(inside, key=lambda b: b.ts).open if first else max(inside, key=lambda b: b.ts).close)
    if first:
        return None
    before = [b for b in option if b.ts < start + STEP]
    return float(max(before, key=lambda b: b.ts).close) if before else None


# ── the session's times (shared.session through the ideas params) ──────────────────────────────────────────────
def times_of(day: date, p: dict, params: dict) -> tuple[datetime, datetime, datetime] | None:
    """(earliest signal close, last signal close, plan exit) of ``day``; None when the schedule cannot say."""
    import shared.session
    try:
        cut = plan_exit_time(params, day)
        opened = shared.session.grid_open(day)
    except (KeyError, TypeError, ValueError):
        return None
    if cut is None:
        return None
    exit_at = datetime.combine(day, cut, IST)
    until = exit_at - timedelta(minutes=float(p["entry_until_minutes_before_exit"]))
    return datetime.combine(day, opened, IST) + STEP, until, exit_at


def in_window(close: datetime, times) -> bool:
    return times[0] <= close <= times[1]


# ── the signals ─────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Signal:
    i: int                 # index in the day's 5-minute bars of the signal's last 5-minute bar (its close decides)
    side: int              # +1 CE, -1 PE
    stop: float            # the structural stop on the index (clipped by the walk)
    facts: tuple = ()      # plain lines for the card
    exits: frozenset = frozenset()   # 5-minute indices after whose close the position exits at the next open


def efficiency_ratio(day: list[Bar], i: int) -> float | None:
    """The session efficiency ratio at 5-minute bar ``i`` (studies' session_er): |close - session open| / the sum of
    |close changes| since the first bar; None with fewer than 4 bars or no path."""
    if i < 3:
        return None
    path = sum(abs(day[x].close - day[x - 1].close) for x in range(1, i + 1))
    return abs(day[i].close - day[0].open) / path if path > 0 else None


def with_the_day(side: int, nifty: list[Bar], close_at: datetime, p: dict) -> dict | None:
    """The T-2952 rule on NIFTY 50 at ``close_at`` (bars closed by then only); None when NIFTY has no bar there."""
    from shared.contracts.nifty_day import with_day
    k = next((n for n, b in enumerate(nifty) if b.ts + STEP == close_at), None)
    if k is None or not nifty:
        return None
    back = int(p["with_day_lookback_bars"])
    ref = nifty[k - back].close if k - back >= 0 else None
    return with_day(side, nifty[0].open, nifty[k].close, ref, float(p["with_day_since_open_pct"]),
                    float(p["with_day_m60_against_max_pct"]))


def orb_signal(day: list[Bar], nifty: list[Bar], p: dict, times) -> tuple[Signal | None, str]:
    n = int(p["or_minutes"]) // 5
    if len(day) <= n:
        return None, "opening range not complete"
    hi, lo = max(b.high for b in day[:n]), min(b.low for b in day[:n])
    for end, bar in resample(day, int(p["signal_minutes"]) // 5):
        if end <= n - 1:
            continue
        side = 1 if bar.close > hi else -1 if bar.close < lo else 0
        if not side:
            continue
        close = day[end].ts + STEP
        if not in_window(close, times):
            return None, "first close beyond the range outside the entry window"
        day_fact = with_the_day(side, nifty, close, p)
        if day_fact is None or not day_fact["ok"]:
            return None, "first close beyond the range not with the NIFTY day"
        er = efficiency_ratio(day, end)
        if er is None or er < float(p["chop_er_min"]):
            return None, "first close beyond the range on a choppy session"
        return Signal(end, side, lo if side == 1 else hi, (
            f"opening range {lo:,.2f} - {hi:,.2f} (first {p['or_minutes']} min); 15-minute close {bar.close:,.2f} "
            f"{'above' if side == 1 else 'below'} it at {close.astimezone(IST):%H:%M}",
            f"with the NIFTY day: since open {day_fact['since_open_pct']:+.2f} %, last 60 min {day_fact['m60_pct']:+.2f} %",
            f"efficiency ratio {er:.2f} (not choppy: at least {p['chop_er_min']})")), ""
    return None, "no close beyond the opening range yet"


def gap_down_signal(day: list[Bar], prev_low: float | None, p: dict, times) -> tuple[Signal | None, str]:
    if not day or prev_low is None:
        return None, "no previous session low"
    if not day[0].open < prev_low:
        return None, "not a gap-down session"
    n = int(p["or_minutes"]) // 5
    if len(day) <= n:
        return None, "opening range not complete"
    hi, lo = max(b.high for b in day[:n]), min(b.low for b in day[:n])
    for i in range(n, len(day)):
        if day[i].close < lo:
            close = day[i].ts + STEP
            if not in_window(close, times):
                return None, "first close below the range outside the entry window"
            return Signal(i, -1, hi, (
                f"gap down: opened {day[0].open:,.2f} below the previous low {prev_low:,.2f}",
                f"opening range {lo:,.2f} - {hi:,.2f} (first {p['or_minutes']} min); 5-minute close {day[i].close:,.2f} "
                f"below it at {close.astimezone(IST):%H:%M}")), ""
    return None, "no close below the opening range yet"


def supertrend_signal(history: list[list[Bar]], day: list[Bar], p: dict, times) -> tuple[Signal | None, str]:
    """``history``: earlier sessions' complete 5-minute bars (one list each, oldest first) for the warm-up."""
    from shared.contracts.indicators import supertrend
    n = int(p["signal_minutes"]) // 5
    bars: list[Bar] = []
    today: list[tuple[int, int]] = []        # (position in ``bars``, index in ``day`` of its last 5-minute bar)
    for session in history:
        bars += [b for _, b in resample(session, n)]
    for end, b in resample(day, n):
        today.append((len(bars), end))
        bars.append(b)
    if not today:
        return None, "no 30-minute bar yet"
    line, direction, cross = supertrend([b.high for b in bars], [b.low for b in bars], [b.close for b in bars],
                                        int(p["st_period"]), float(p["st_multiplier"]))
    for k, (m, end) in enumerate(today):
        if not cross[m] or direction[m] is None:
            continue
        close = day[end].ts + STEP
        if not in_window(close, times):
            continue
        side = int(direction[m])
        exits = frozenset(e for m2, e in today[k + 1:] if cross[m2] and direction[m2] == -side)
        return Signal(end, side, float(line[m]), (
            f"Supertrend({p['st_period']},{p['st_multiplier']}) on 30-minute bars flipped "
            f"{'up' if side == 1 else 'down'} at {close.astimezone(IST):%H:%M} (line {line[m]:,.2f})",), exits), ""
    return None, "no Supertrend flip inside the entry window yet"


# ── the walk on the index ────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Walk:
    entry: float
    entry_at: datetime
    side: int
    risk: float
    stop: float
    target: float | None
    steps: list = field(default_factory=list)   # (type, at, index level, at_open) in order; the last may be the exit
    closed: bool = False


def walk(day: list[Bar], sig: Signal, entry: float, p: dict, exit_at: datetime) -> Walk:
    """The studies' walk from the next 5-minute open (``entry``) over the complete bars held."""
    j, side = sig.i + 1, sig.side
    lo_pct, hi_pct = (float(x) for x in p["risk_clip_pct"])
    raw = abs(entry - sig.stop) if (entry - sig.stop) * side > 0 else 0.0
    risk = min(max(raw, entry * lo_pct / 100), entry * hi_pct / 100)
    stop = entry - side * risk
    target_r = p.get("target_r")
    target = entry + side * float(target_r) * risk if target_r else None
    step = p.get("trail_step_r")
    w = Walk(entry, day[sig.i].ts + STEP, side, risk, stop, target)
    legs_stop, best_close = stop, 0.0
    for i in range(j, len(day)):
        b = day[i]
        end = b.ts + STEP
        trailed = legs_stop != stop
        if i > j and (b.open - legs_stop) * side <= 0:
            w.steps.append(("TRAILING_STOP_HIT" if trailed else "STOP_HIT", b.ts, b.open, True))
            w.closed = True
            return w
        if (b.low <= legs_stop) if side == 1 else (b.high >= legs_stop):
            w.steps.append(("TRAILING_STOP_HIT" if trailed else "STOP_HIT", end, legs_stop, False))
            w.closed = True
            return w
        if step:
            best_close = max(best_close, side * (b.close - entry) / risk)
            k = math.floor(best_close / float(step) + 1e-9)
            if k >= 1:
                level = entry + side * (k - 1) * float(step) * risk
                if (level - legs_stop) * side > 0:
                    legs_stop = level
                    w.steps.append(("STOP_TRAILED", end, level, False))
        if target is not None and ((b.high >= target) if side == 1 else (b.low <= target)):
            w.steps.append(("TARGET_1_HIT", end, max(target, b.open) if side == 1 else min(target, b.open), False))
            w.closed = True
            return w
        if i in sig.exits and end < exit_at:
            w.steps.append(("SIGNAL_EXIT", end, None, True))   # out at the next 5-minute open (priced from the option)
            w.closed = True
            return w
        if end >= exit_at:
            w.steps.append(("TIME_EXIT", end, b.close, False))
            w.closed = True
            return w
    return w


# ── the idea ─────────────────────────────────────────────────────────────────────────────────────────────────────
def choose_atm(contracts: list[Contract], spot: float, side: int, session: date, min_days: int) -> Contract | None:
    """The ATM CE / PE (strike nearest ``spot``) of the nearest expiry at least ``min_days`` calendar days out."""
    kind = "CE" if side == 1 else "PE"
    eligible = [c for c in contracts if c.option_type == kind and (c.expiry - session).days >= min_days]
    if not eligible:
        return None
    expiry = min(c.expiry for c in eligible)
    return min((c for c in eligible if c.expiry == expiry), key=lambda c: (abs(c.strike - spot), c.strike))


@dataclass(frozen=True)
class Plan:
    """A trial's decision of this pass: its signal and the contract whose 1-minute bars the idea needs."""
    trial: Trial
    signal: Signal
    entry: float
    contract: Contract


def plan(trial: Trial, p: dict, params: dict, day: list[Bar], first_open, contracts: list[Contract],
         now: datetime, *, nifty: list[Bar] | None = None, prev_low: float | None = None,
         history: list[list[Bar]] | None = None) -> tuple[Plan | None, str]:
    """The trial's plan for the session of ``day`` (its complete 5-minute bars at ``now``): its first signal, the entry
    (``first_open(slot start)``: the index's first traded price in the next 5-minute slot, None while it has none) and
    the ATM contract. (None, why) when there is no trade (yet)."""
    if not day:
        return None, "no bars yet"
    session = day[0].session
    sig, why = _signal(trial, p, params, day, nifty, prev_low, history)
    if sig is None:
        return None, why
    entry = first_open(day[sig.i].ts + STEP)
    if entry is None:
        return None, WAITING_ENTRY
    contract = choose_atm(contracts, entry, sig.side, session, int(p["min_days_to_expiry"]))
    if contract is None:
        return None, "no eligible contract"
    return Plan(trial, sig, entry, contract), ""


def _signal(trial: Trial, p: dict, params: dict, day: list[Bar], nifty: list[Bar] | None, prev_low: float | None,
            history: list[list[Bar]] | None) -> tuple[Signal | None, str]:
    """The trial's first signal of the session of ``day``, or (None, why)."""
    times = times_of(day[0].session, p, params)
    if times is None:
        return None, "the session schedule is unknown (fails closed)"
    if trial.kind == "orb":
        return orb_signal(day, nifty or [], p, times)
    if trial.kind == "gap_down":
        return gap_down_signal(day, prev_low, p, times)
    return supertrend_signal(history or [], day, p, times)


def waiting_contract(trial: Trial, p: dict, params: dict, day: list[Bar], contracts: list[Contract], *,
                     nifty: list[Bar] | None = None, prev_low: float | None = None,
                     history: list[list[Bar]] | None = None) -> Contract | None:
    """T-2981: the contract a signal is about to enter, while plan() says WAITING_ENTRY. plan() needs the entry slot's
    first CLOSED index minute, so it answers at least 60 s after the idea's entry time, and the paper ledger takes a
    recorded quote only within 60 s of that time (paper_ledger.TAPE_WINDOW_S): a quote read from plan() on can never
    price the entry. Here the ATM is taken at the signal bar's close, the last price known. If the first open then
    picks another strike, that contract has no quote at the entry and its fill stays MODELLED, labelled."""
    sig, _ = _signal(trial, p, params, day, nifty, prev_low, history)
    if sig is None:
        return None
    return choose_atm(contracts, day[sig.i].close, sig.side, day[0].session, int(p["min_days_to_expiry"]))


def idea_of(pl: Plan, p: dict, params: dict, day: list[Bar], option: list[Bar],
            contract_payload) -> tuple[Idea | None, str]:
    """The trial's stored idea from its plan, the day's complete 5-minute index bars and the contract's 1-minute bars:
    NEW_IDEA at the entry, STOP_TRAILED on each trail step, then its exit. (None, why) while the option has no price."""
    t, sig = pl.trial, pl.signal
    session = day[0].session
    times = times_of(session, p, params)
    if times is None:
        return None, "the session schedule is unknown (fails closed)"
    w = walk(day, sig, pl.entry, p, times[2])
    p0 = slot_price(option, w.entry_at, True)
    if p0 is None or p0 <= 0:
        return None, "the option has no traded price in the entry slot yet"
    delta = float(p["option_delta"])
    tick = pl.contract.tick_size or 0.05
    stop_p = round(max(p0 - delta * w.risk, tick), 2)
    target_p = round(p0 + delta * float(p.get("target_r") or p["reference_target_r"]) * w.risk, 2)
    side = "CE" if sig.side == 1 else "PE"
    kept = [f"{LABEL} {t.ticket}: {t.words} (pre-registered {t.prereg}, sha256 {t.sha256[:12]}). Being tested on "
            "paper: nothing to approve, never Ready to take; judged by the owner's proof rule after 30 paper ideas",
            *sig.facts,
            f"index entry {w.entry:,.2f}, index stop {w.stop:,.2f} (risk {w.risk:,.2f})"
            + (f", index target {w.target:,.2f}" if w.target is not None else ""),
            "card stop / target = index levels x ATM delta "
            f"{delta:g} (MODELLED display); exits follow the index rule"
            + ("" if p.get("target_r") else "; no fixed target: the target shown is a 2 R reference only")]
    idea = open_idea(idea_id=stable_id("TRIAL", t.family, t.root, side, session), kind="OPTION", symbol=t.root,
                     side="BUY", family=t.family, horizon="OPTION", entry=round(p0, 2), entry_at=w.entry_at,
                     stop=stop_p, targets=[target_p], reasons=kept, opened_session=session,
                     contract=contract_payload(pl.contract), underlying_invalidation=round(w.stop, 2))
    idea.notify = False
    idea.silent_reasons["*"] = silent_reason(t.family)
    idea.events[0].detail.update(paper_trial={"ticket": t.ticket, "label": LABEL, "prereg": t.prereg,
                                              "sha256": t.sha256, "index_entry": round(w.entry, 2),
                                              "index_stop": round(w.stop, 2), "index_risk": round(w.risk, 2),
                                              "index_target": None if w.target is None else round(w.target, 2)})
    for kind, at, level, at_open in w.steps:
        slot = at if at_open else at - STEP
        price = slot_price(option, slot, at_open)
        if price is None:
            break   # the option price is not held yet: the idea stays open until a pass holds it (ids stay in order)
        index_level = None if level is None else round(level, 2)
        if kind == "STOP_TRAILED":
            # the premium stop follows the index stop by the same ATM delta as the card's levels (MODELLED display)
            previous = idea.stop
            idea.stop = round(max(idea.entry + delta * sig.side * (level - w.entry), previous), 2)
            idea.emit(kind, at, price, new_stop=idea.stop, previous_stop=previous, reason="TRAILING", peak=price,
                      return_pct=idea.move_pct(price), next_target_number=1, next_target=target_p,
                      final_target=target_p, locked_pct=idea.move_pct(idea.stop), index_stop=index_level,
                      basis="the index 1 R stepped trail (pre-registered); premium stop = index stop x ATM delta")
            continue
        idea.status = "CLOSED"
        name = "TIME_EXIT" if kind == "SIGNAL_EXIT" else kind
        reason = "OPPOSITE_FLIP" if kind == "SIGNAL_EXIT" else PLAN_EXIT_REASON if kind == "TIME_EXIT" else None
        extra = {"final": True} if kind == "TARGET_1_HIT" else {}
        if kind == "TARGET_1_HIT":
            idea.targets_hit = 1
        if kind == "TIME_EXIT":
            extra["plan_exit_at"] = at.isoformat()
        idea.emit(name, at, price, return_pct=idea.move_pct(price), index_level=index_level, reason=reason,
                  targets_hit=idea.targets_hit,
                  basis=("the option's first price in the exit slot" if at_open
                         else "the option's last price in the slot the index rule exited in"), **extra)
        break
    return idea, ""
