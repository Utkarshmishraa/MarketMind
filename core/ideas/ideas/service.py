"""Live idea scanning: official universe, cached daily bars, ranking and intraday idea generation.

Intraday passes re-run the same deterministic simulation used by historical replay over the
session's closed bars so far; stable IDs make repeated passes idempotent.
"""
from __future__ import annotations

import asyncio
import contextvars
import csv
import io
import json
import logging
import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import fields
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx

import shared.session
from shared import memory_trim

from shared.contracts.kite_history import close_moved
from shared.contracts.kite_names import INDEX_DAILY_KEYS, INDEX_SPOT_NAMES, index_root
from shared.observability.incidents import IncidentLog
from ideas import bar_source, risk_budget, runtime_switches
from ideas.candles import KiteHistoryError, fetch_zerodha_batch_quotes
from ideas.ideas import backtest_gate, ban_gate, first_sight, index_plan, liquidity, loss_filters, ports, risk_gate
from ideas.ideas.barcache import BarCache, BarCacheStore
from ideas.ideas.equity import daily_contexts, find_setups
from ideas.ideas.evidence import compute_outcome, entry_event
from ideas.ideas.index_targets import NIFTY as NIFTY_TARGET, IndexTarget, index_targets
from ideas.ideas.lifecycle import STAGED_FAMILIES, TRACKING_ENDED, Idea, IdeaEvent, stable_id
from ideas.ideas import my_strategies, paper_trials
from ideas.ideas import own_levels
from ideas.ideas.option_lane import runner as option_lane_runner
from ideas.ideas.options import Contract, option_bias
from ideas.ideas.messages import render_index_levels
from ideas.ideas.params import QuoteAgeNotConfigured, load_params, quote_max_age_seconds, staged_time
from ideas.ideas.picks import OPEN_STATUSES
from ideas.ideas.stream_leases import StreamLeases, lease_targets, scan_stock_targets
from ideas.ideas.stream_leases import enabled as stream_leases_enabled
from ideas.ideas.stream_leases import pick_lease_max
from ideas.ideas.policy import apply_notification_budget, apply_staged_budget
from ideas.ideas.scan import rank_universe
from ideas.ideas.pacing import LimiterDeadline, RateLimiter, next_bar_close, seconds_to_next_pass, PassTuning
from ideas.ideas.stop_watch import STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE, stop_quote_state
from ideas.ideas.entries import IDEA_ENTRY_EVENTS, label_late_entries, log_late_entries, max_entry_age_s
from ideas.ideas.ranking import bias_level_distance, equity_shortfall
from ideas.ideas.staged import (spread_key, approach_spot, choose_staged_contract, find_breakout_at, find_watch,  # noqa: F401
                                       first_stage, index_levels, is_index_symbol, simulate_staged,
                                       special_session_skip,
                                       NO_LIQUID_STRIKE, QUOTE_PENDING, QUOTE_PENDING_TEXT, StrikeLiquidity,
                                       watch_near_miss)
from ideas.ideas.series import IST, Bar
from ideas.ideas.simulate import contract_payload, session_close_at, simulate_equity, simulate_options
from ideas.ideas.equity import set_instrument_ticks
from ideas.watch_market import OPTION_EXCHANGES
from ideas.ideas.rvol import PriorProfiles
from ideas.ideas.store import ABSENT_REASON, WITHDRAWN, IdeaStore
from ideas import clock as clk
from ideas import stage_timing
from ideas.ideas import pass_record

UNIVERSE_SOURCE = "https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
LIVE_SESSIONS = {"ACTIVE", "LATE_SESSION", "CLOSING"}
CREDENTIAL_RETRY_S = float(__import__("os").environ.get("IDEAS_CREDENTIAL_RETRY_SECONDS") or 60)   # R-095: was 300; a login at 08:50 is noticed within a minute


_log = logging.getLogger(__name__)
STAGED_SIDES = {"STAGED_BREAKOUT": "CE", "STAGED_BREAKDOWN": "PE"}   # staged family -> option side (T-361)
ARMED_STATUSES = {"APPROACHING", "WATCH", "PENDING", "ACTIVE"}   # an idea that can still produce an event
# T-267: a staged idea on the WATCHLIST that has no plan yet is stored as WATCH_ONLY (ideas/staged.py) and can still
# post its IDEA until staged.idea_expiry; the fast loop treats it as entry-pending (it used to fall to the screen lane,
# sorted by distance then name, so a budget-bound pass reached the P..S tail of watched contracts a minute or more late)
ENTRY_PENDING_STATUSES = {"APPROACHING", "WATCH", "WATCH_ONLY", "PENDING"}
# T-1249: an entry stamped more than PassTuning.latency_target_s after its bar CLOSED (the T-267 timeliness target,
# the same reading _note_latency reports as within_target_pct) carries this detail key: shown and labelled LATE,
# never suppressed and never re-timed. (``late`` alone is taken: the T-514 square-off flag on TIME_EXIT.)
EQUITY_COMMIT_CHUNK = 16   # T-568: equity symbols per save in the slow pass (~8 s of history requests at 2/s)
OPTION_LANE_CHUNK = 4      # T-1312: option underlyings fetched together (= PassTuning.concurrency); each one's ideas
                           # are saved as soon as simulated
# the families simulate_options opens (ideas/simulate.py); one per symbol, side and session
INTRADAY_OPTION_FAMILIES = frozenset({"INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"})
# T-2960 / T-2965 / T-2782: the forward paper trial families (ideas/ideas/paper_trials.py): same-session option ideas
# T-3021: the engine's 44 EMA paper ideas are followed the same way (one session, flat by the plan exit)
TRIAL_FAMILIES = paper_trials.PAPER_FAMILIES
OPTION_LANE_SESSIONS = 5       # sessions of the 5-minute series the slow option lane re-simulates (simulate_options)
OPTION_CARRY_MAX_SESSIONS = 10  # T-1887 UNCALIBRATED: sessions a carried intraday option idea is followed (opening incl.)
FIVE_MINUTE_WINDOW_DAYS = 7    # calendar days of 5-minute bars the slow lane and the volume profile share (five_minute_start)
UNTRACKED_SWEEP_S = 900.0      # T-1886: the worker ends untracked ideas at most this often (also off-market, no Kite)
UNTRACKED_END_EVENTS = frozenset({"IDEA_EXPIRED", TRACKING_ENDED})
STAGED_TRACKING_ENDED_REASON = ("tracking ended at its session close: the live staged pass follows a staged idea only in "
                                "the session that opened it, so no later stop, target or exit is known")
OPTION_TRACKING_ENDED_REASON = ("tracking ended at the {last} close: later live passes no longer re-derive this idea from "
                                "its opening session's 5-minute bars, so no later stop, target or exit is known")
# T-2694: the label of a plan exit the bar engine did not record in time (ideas still ACTIVE past the plan exit)
PLAN_EXIT_LATE_REASON = ("recorded late by the plan-exit sweep: the idea was still open after its plan exit, so the "
                         "exit is stated at the plan exit time and price, not when it was seen")
PLAN_EXIT_NO_PRICE_REASON = ("the plan exit passed while the idea was still open and no premium bar by the plan exit is "
                             "held, so the exit price is not known")
# T-1429: which pass a history read belongs to (set at the start of each pass; the tasks it starts inherit it), so each
# pass reports its own history calls (the engine reader's counters are process-wide)
_PASS_LANE: contextvars.ContextVar[str] = contextvars.ContextVar("ideas_pass_lane", default="other")
# T-2166: when the current task's last history read was sent (its limiter grant, service clock); None = no history read
# (an engine or sandbox answer). Set by _history's slot, read by _bars in the same task (each prefetch read is its own
# task, so concurrent reads never see each other's time)
HISTORY_SENT: contextvars.ContextVar[datetime | None] = contextvars.ContextVar("ideas_history_sent", default=None)
# G7 / time-awareness audit #21: in the closing auction (INDEX close .. F&O close, CAS era 15:15-15:40) F&O still trades,
# but no live pass ran, so ACTIVE ideas got no stop / target / trail / expiry-week FO.close exit until the next session
# (and a past-session event is never routed as a live alert). An EXITS-ONLY pass now runs then: this pass's open idea
# ids (picks.OPEN_STATUSES); _commit saves nothing else, so no new entry is ever made outside LIVE_SESSIONS.
_EXITS_ONLY: contextvars.ContextVar[frozenset | None] = contextvars.ContextVar("ideas_exits_only", default=None)
# T-3013: (today, ids of the stored ideas opened before today that have not ended) for the current slow pass; None = no
# filtering (the fast pass, tests, other callers). _commit drops the past-session derivations no save can change.
_SETTLED_PAST: contextvars.ContextVar[tuple[date, frozenset] | None] = contextvars.ContextVar("ideas_settled_past",
                                                                                              default=None)
# T-2402: longest a fast-pass lane's second look waits for the strike probe's background quote batch. Technical bound, no
# trading value: the ideas client's option-quote timeout (liquidity._load_batch, at most 3 s) plus a margin.
SECOND_LOOK_WAIT_S = 3.5
# T-3007: oldest fast-pass batch quote row (every F&O underlying, read each minute) the slow option lane orders its
# candidates on when the slow pass's equity screen did not price them. Ordering aid only, no trading value: about two
# fast cycles, so a stopped fast pass never orders the lane on an old price.
FAST_QUOTE_MAX_AGE_S = 120.0
# T-3266: technical bounds of the options alert lane, no trading value: how long its evening-list read is reused (a
# morning rebuild is seen within it) and how long one close's bar reads may take (inside the 10 s alert target)
LANE_LIST_TTL_S = 120.0
LANE_BARS_S = 4.0


def quote_pending_strike(strike_liq: StrikeLiquidity | None, chain: list[Contract] | None, side: str) -> str | None:
    """T-2402: the contract whose quote is still coming when ``side`` of this underlying got no strike in this chunk
    (its StrikeLiquidity refusal is QUOTE_PENDING: choose_staged_contract wrote or kept it in this call), else None."""
    if strike_liq is None or not chain:
        return None
    row = strike_liq.refused.get(f"{chain[0].underlying} {side}")
    if not isinstance(row, dict) or row.get("reason") != QUOTE_PENDING or not row.get("tried"):
        return None
    return str(row["tried"][-1].get("tradingsymbol") or "") or None


# T-3003: what the judge answers for a strike of a side whose stored idea holds another contract (never recorded: the
# walk goes on to the stored contract, which passes)
KEPT_ELSEWHERE = "another strike is this side's stored idea"


def stored_spreads(ideas_today: list[dict]) -> dict:
    """T-3132: {spread_key: the live spread a stored activation verdict read, None for the table}, so a re-derived stored
    idea reads the same figure and keeps its stored verdict, also after a restart."""
    out: dict = {}
    for item in ideas_today:
        symbol = (item.get("contract") or {}).get("tradingsymbol")
        for event in item.get("events") or []:
            verdict = ((event.get("detail") or {}).get(loss_filters.DETAIL_KEY) or {}).get("checks") or {}
            read = (verdict.get("cost_share") or {}).get("cost_read")
            at = event.get("at")
            if symbol and read and at:
                moment = at if isinstance(at, datetime) else datetime.fromisoformat(str(at).replace("Z", "+00:00"))
                out[spread_key(symbol, moment)] = read.get("spread_pct")
    return out


def _kept_contracts(plans: list, stored: Mapping[str, Mapping[str, str]], contracts: Mapping[str, list[Contract]],
                    today: date, staged_params: dict, index_syms: frozenset, max_strikes: int) -> dict:
    """T-3003: {(root, side): stored tradingsymbol} for each stored side whose stored contract is on the chooser's walk
    from this pass's spot (the strikes it tries, in order, at most ``max_strikes``); a side whose contract is not on it
    is left out and keeps the strike rule alone (the behaviour before T-3003)."""
    out: dict = {}
    for symbol, root, prev, _bars, spots, _profile in plans:
        for side, spot in spots:
            own = str((stored.get(root) or {}).get(side) or "").upper()
            if not own:
                continue
            walk: list[str] = []

            def probe(contract: Contract, walk=walk) -> str:
                walk.append(contract.tradingsymbol.upper())
                return "probe"
            choose_staged_contract(contracts.get(root, []), spot, side, today, prev.atr, staged_params,
                                   symbol in index_syms, StrikeLiquidity(probe, max_strikes))
            if own in walk:
                out[(root, side)] = own
    return out


def note_first_refusals(first: dict, refused: Mapping[str, dict], session: date, at: datetime) -> None:
    """T-3003 (5 Nov: HAVELLS's setup seen from 09:49, every strike refused until 14:34; the refusal was overwritten
    each pass and dropped once a strike passed, so the late entry could not say why): keep the FIRST strike refusal of
    ``session`` per "<underlying> <side>" (StrikeLiquidity.refused of this pass, with the pass time ``at``); never
    overwritten by a later pass, never dropped when a strike later passes. Pure on the dicts."""
    day = session.isoformat()
    for key, record in refused.items():
        if not isinstance(record, dict) or record.get("session") != day:
            continue
        if (first.get(key) or {}).get("session") != day:
            first[key] = {**record, "tried": list(record.get("tried") or []), "at": at.isoformat()}


def drop_settled_past(fresh: list[Idea], today: date, open_past: frozenset) -> list[Idea]:
    """T-3013 (live 5 Nov: the slow pass 50 s -> 170 s through the session). The slow lanes re-simulate 5 (option) / 15
    (equity) sessions of every symbol each pass, and each symbol's ideas (option lane) or 16-symbol chunk (equity) went
    to ``_commit``, which reads ALL of today's stored ideas with their full events, rebuilds them, stamps and labels the
    batch and calls save_ideas, which then skips every past-session idea that is not stored (T-365) or already ended
    (TERMINAL). So the work per pass grew with (symbols with any idea in those sessions) x (ideas stored today), and
    most of it saved nothing. Dropped here: the ideas of a past session in which no idea of the batch is still open in
    the store (``open_past``). A session is kept or dropped WHOLE, because the notification budget groups by
    opened_session and the duplicate rule keys on it (policy.py), so what a kept idea is budgeted against is unchanged;
    today's ideas are always kept. Every dropped idea is one save_ideas would have skipped: the saved result is the same."""
    keep = {i.opened_session for i in fresh if i.opened_session < today and i.idea_id in open_past}
    return [i for i in fresh if i.opened_session >= today or i.opened_session in keep]


def exits_only(fresh: list[Idea], open_ids: frozenset | None) -> list[Idea]:
    """The ideas an exits-only pass may save: those already stored with an open status (their exit events); every
    other derivation (a new watchlist, idea or entry) is dropped. ``open_ids`` None = a normal live pass (unchanged)."""
    return fresh if open_ids is None else [i for i in fresh if i.idea_id in open_ids]
BAR_CACHE_FILE = "ideas-bar-cache.sqlite3"   # T-1429: next to the decisions database (decisions state volume)
STOP_WATCH_REPORT_S = 900.0   # T-1464: an open stop-watch incident is summarised (info) at most this often
# T-1990: an open stop-watch incident ends only after every watched idea stayed fresh this long. Live 26 Oct 10:33-11:05:
# 9 WARN + 8 'recovered' lines in ~30 min, because ONE clean pass closed the incident and the next degraded pass a minute
# or two later opened a new one (stock option quotes cross the 60 s limit and back all session, T-1464). Ops logging
# value, not a trading rule: the view (state.timeliness.stop_watch) still shows every pass's verdicts as they are.
STOP_WATCH_RECOVER_S = 300.0


def stop_watch_incidents() -> IncidentLog:
    """T-1464 / T-1834: the stop watch's one incident (one WARN, one more when quotes go missing inside it, an info
    summary at most every STOP_WATCH_REPORT_S, one recovery line), through the shared shared.observability IncidentLog."""
    return IncidentLog(_log, "idea_stop_watch_degraded", summary_every_s=STOP_WATCH_REPORT_S)


def bar_minutes(family: str | None, kind: str | None) -> int:
    """Length of the bar an entry event of this family is decided on: staged option families use 1-minute bars, the
    intraday option families 5-minute and the equity families 15-minute bars (fast_pass / slow_pass)."""
    if family in STAGED_FAMILIES:
        return 1
    return 5 if kind == "OPTION" else 15


def idea_from_stored(data: dict) -> Idea:
    """A stored idea (``IdeaStore.ideas`` dict) as an engine ``Idea``, so the notification budget and duplicate
    silencing see the whole day, not only the symbols this pass re-simulated."""
    names = {f.name for f in fields(Idea)}
    skip = {"events", "silent_events", "opened_session", "entry_at"}
    events = [IdeaEvent(e["event_id"], data["idea_id"], e["type"], datetime.fromisoformat(e["at"]), e["price"],
                        e.get("detail") or {}) for e in data.get("events") or []]
    return Idea(**{k: v for k, v in data.items() if k in names and k not in skip},
                opened_session=date.fromisoformat(data["opened_session"]),
                entry_at=datetime.fromisoformat(data["entry_at"]), events=events,
                silent_events=set(data.get("silent_events") or []))


def five_minute_start(day: date) -> datetime:
    """Start of the 7-day 5-minute series the slow option lane and the volume profile share for ``day`` (one cached
    series): that day's CM_CAS open from the session schedule (shared.session.fetch_start, T-492)."""
    return shared.session.fetch_start(day - timedelta(days=FIVE_MINUTE_WINDOW_DAYS))


def option_lane_tracks(opened: date, session: date, schedule: shared.session.Schedule) -> bool | None:
    """T-1886 / T-1887: whether a live slow pass on ``session`` still re-derives (and so advances: stop, target, trail,
    expiry exit) an intraday option idea opened on ``opened``: while ``session`` is at most OPTION_CARRY_MAX_SESSIONS
    trading sessions from ``opened`` (both counted). The lane then reads that symbol's 5-minute series from
    ``five_minute_start(opened)`` (carry_starts), the same 7-day history the idea's own opening pass derived it from, and
    re-simulates every session since ``opened``. None when a day of that span is UNKNOWN to the schedule (fail closed:
    nothing is ended on a guess)."""
    count, day = 0, opened
    while day <= session:
        state = schedule.is_trading_day(day)
        if state is None:
            return None
        count += 1 if state else 0
        if count > OPTION_CARRY_MAX_SESSIONS:
            return False
        day += timedelta(days=1)
    return True


def carry_starts(active_ideas: list[dict], today: date, schedule: shared.session.Schedule,
                 five_start: datetime) -> dict[str, tuple[datetime, date, frozenset[str]]]:
    """T-1887 (live 25 Oct: carried intraday option ideas were followed only 1-2 sessions): per underlying with an
    ACTIVE intraday option idea opened before the standard 7-day window that the lane still tracks, the earlier start
    of its 5-minute series, the oldest such opening session and the ids of those ideas (only they are kept from the
    sessions before the standard window; nothing new is opened there)."""
    out: dict[str, tuple[datetime, date, frozenset[str]]] = {}
    for item in active_ideas:
        if item.get("family") not in INTRADAY_OPTION_FAMILIES:
            continue
        try:
            opened = date.fromisoformat(item["opened_session"])
        except (KeyError, TypeError, ValueError):
            continue
        start = five_minute_start(opened)
        if start >= five_start or option_lane_tracks(opened, today, schedule) is not True:
            continue
        old = out.get(item["symbol"])
        ids = (old[2] if old else frozenset()) | {item["idea_id"]}
        out[item["symbol"]] = (min(start, old[0]) if old else start, min(opened, old[1]) if old else opened, ids)
    return out


def _index_spots(params: dict) -> dict[str, IndexTarget]:
    """Root name -> index target. An index card is named by its F&O root ("NIFTY"); its bars live under the target's spot
    name and token ("NIFTY 50"), which the instrument catalogue does not hold (T-3148, T-3160)."""
    spots = {NIFTY_TARGET.root: NIFTY_TARGET}
    try:
        spots.update({t.root: t for t in index_targets(params.get("staged"))[0]})
    except Exception:  # noqa: BLE001 - instruments.yaml unreadable: NIFTY 50 only
        _log.warning("index_targets_unreadable", exc_info=True)
    return spots


def _pass_session(now: datetime, schedule: shared.session.Schedule) -> date | None:
    """The session the next live pass observes: today on a trading day, else the next session; None = unknown."""
    today = now.astimezone(IST).date()
    trading = schedule.is_trading_day(today)
    if trading is None:
        return None
    return today if trading else shared.session.next_session(today, schedule=schedule)


def _last_tracked_session(opened: date, session: date, schedule: shared.session.Schedule) -> date | None:
    """The last session before ``session`` whose live pass still advanced the idea (``opened`` itself at least)."""
    last, day = opened, shared.session.next_session(opened, schedule=schedule)
    while day < session:
        tracked = option_lane_tracks(opened, day, schedule)
        if tracked is None:
            return None
        if not tracked:
            break
        last, day = day, shared.session.next_session(day, schedule=schedule)
    return last


def _plan_exit_price(bars: list[Bar], minutes: int, after: datetime, cut: datetime) -> float | None:
    """T-2694: the premium at the plan exit, as the bar engine takes it (lifecycle.plan_exit): the close of the last
    bar that ended by ``cut`` and after the entry ``after``. None when no such bar is held (never invented)."""
    held = [b for b in bars if after < b.ts + timedelta(minutes=minutes) <= cut]
    return float(max(held, key=lambda b: b.ts).close) if held else None


def overdue_plan_exit(row: dict, now: datetime, params: dict, premium_bars) -> Idea | None:
    """T-2694 (live 2 Nov: 5 staged ideas, 4 of them 'levels corrected' replacements, still ACTIVE at 16:20 while 32
    others closed at 15:15): an ACTIVE option idea whose plan is flat by the close and whose entry session's plan exit
    has passed, once that session's exit window is over (F&O close + UNTRACKED_SWEEP_S), is closed here with a
    LABELLED LATE TIME_EXIT (reason PLAN_EXIT, ``late_close``) at the plan exit, at the close of the last premium bar
    that ended by it. The bar engine never appends it to a stored idea whose re-derivations the store keeps frozen
    (IdeaStore.save_ideas: a replacement's later conflict, or a pass without the volume profile, is only logged), so
    without this the idea stayed ACTIVE. No premium bar held: TRACKING_ENDED at the plan exit, no price invented.
    None when the rule does not apply (yet)."""
    from ideas.ideas.lifecycle import PLAN_EXIT_REASON, plan_exit_time
    from ideas.ideas.simulate import fo_close_at
    if row.get("kind") != "OPTION" or row.get("family") not in STAGED_FAMILIES | INTRADAY_OPTION_FAMILIES | TRIAL_FAMILIES:
        return None
    try:
        idea = idea_from_stored(row)
        day = idea.entry_at.astimezone(IST).date()
        cut_t = plan_exit_time(params, day)
        window_end = fo_close_at(day) + timedelta(seconds=UNTRACKED_SWEEP_S)
    except (KeyError, TypeError, ValueError):
        return None   # unknown schedule or record: nothing is ended on a guess
    if cut_t is None or now.astimezone(IST) < window_end:
        return None
    cut = datetime.combine(day, cut_t, IST)
    if idea.events and cut < idea.events[-1].at:
        return None   # never end an idea before its own last event
    bars, minutes = premium_bars(row) if premium_bars else ([], 1)
    price = _plan_exit_price(bars, minutes, idea.entry_at, cut)
    idea.status = "CLOSED"
    late = {"reason": PLAN_EXIT_LATE_REASON, "closed_at": now.astimezone(IST).isoformat()}
    if price is None:
        idea.emit(TRACKING_ENDED, cut, None, reason=PLAN_EXIT_NO_PRICE_REASON, plan_exit_at=cut.isoformat(),
                  late_close=late)
    else:
        idea.emit("TIME_EXIT", cut, price, return_pct=idea.move_pct(price), horizon=idea.horizon,
                  reason=PLAN_EXIT_REASON, targets_hit=idea.targets_hit, plan_exit_at=cut.isoformat(),
                  basis="the close of the last premium bar that ended by the plan exit (late: plan-exit sweep)",
                  late_close=late)
    return idea


def ended_untracked_ideas(store: IdeaStore, now: datetime,
                          schedule: shared.session.Schedule | None = None, params: dict | None = None,
                          premium_bars=None) -> list[Idea]:
    """The stored ideas no live pass will ever simulate again, made terminal with an honest reason (T-1113, T-1886).

    * A staged idea still waiting for its entry expires (IDEA_EXPIRED) at the close of the session that created it.
    * A staged idea that ENTERED (ACTIVE) ends (CLOSED, TRACKING_ENDED, no price) at that close once a later session
      starts: the live staged pass reads today's ideas only (staged_pass ``ideas_today``), so it never saw a later stop,
      target or exit (live 25 Oct: 58 staged ideas of 15-23 Oct still ACTIVE).
    * An intraday option idea that ENTERED ends (CLOSED, TRACKING_ENDED, no price) at the close of the last session
      whose slow pass still re-derived it (``option_lane_tracks``: OPTION_CARRY_MAX_SESSIONS sessions, T-1887; D-001
      lets it be carried, but after that session no exit could be seen: live 25 Oct, TITAN of 19 Oct had no event
      after 19 Oct 13:20).
    * T-2694: with ``params`` (the live worker passes them), an ACTIVE option idea past its plan exit gets a labelled
      late TIME_EXIT first (``overdue_plan_exit``; ``premium_bars(row) -> (bars, minutes)`` gives its premium bars).
    Nothing is ended when the schedule cannot answer for a day (fail closed). No exit price is invented: the result
    stays unknown, and the trader's own position is never touched."""
    schedule = schedule or shared.session.load()
    local = now.astimezone(IST)
    session = _pass_session(now, schedule)
    ended: list[Idea] = []

    def end(row: dict, status: str, kind: str, at: datetime, reason: str) -> None:
        try:
            idea = idea_from_stored(row)
        except (KeyError, TypeError, ValueError):
            return
        if idea.events and at < idea.events[-1].at:
            return   # never end an idea before its own last event
        idea.status = status
        idea.emit(kind, at, None, reason=reason)
        first_sight.silence_not_taken(idea)   # finding 2: its end is as unshown as its IDEA was
        ended.append(idea)

    for status in sorted(ENTRY_PENDING_STATUSES | {"ACTIVE"}):
        for row in store.ideas(status=status, limit=5000, events="full"):
            family = row.get("family")
            if (family not in STAGED_FAMILIES | TRIAL_FAMILIES
                    and (status != "ACTIVE" or family not in INTRADAY_OPTION_FAMILIES)):
                continue
            if status == "ACTIVE" and params is not None:
                closed = overdue_plan_exit(row, now, params, premium_bars)
                if closed is not None:
                    ended.append(closed)
                    continue
            try:
                opened = date.fromisoformat(row["opened_session"])
                close = session_close_at(opened)
            except (KeyError, TypeError, ValueError):
                continue  # an unknown session schedule cannot safely invent an end time
            if local < close or any(e.get("type") in UNTRACKED_END_EVENTS for e in row.get("events") or []):
                continue
            if status != "ACTIVE":
                end(row, "EXPIRED", "IDEA_EXPIRED", close, "session ended before the staged setup triggered")
            elif session is None or opened >= session:
                continue
            elif family in STAGED_FAMILIES | TRIAL_FAMILIES:   # T-2960: followed its own session only
                end(row, "CLOSED", TRACKING_ENDED, close, STAGED_TRACKING_ENDED_REASON)
            elif option_lane_tracks(opened, session, schedule) is False:
                last = _last_tracked_session(opened, session, schedule)
                if last is not None:
                    end(row, "CLOSED", TRACKING_ENDED, session_close_at(last),
                        OPTION_TRACKING_ENDED_REASON.format(last=last.isoformat()))
    return ended


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))], 1)


def parse_members(text: str) -> dict[str, dict]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    members = {r["Symbol"].strip(): {"symbol": r["Symbol"].strip(), "isin": r["ISIN Code"].strip(),
                                     "industry": r["Industry"].strip(), "company": r["Company Name"].strip()}
               for r in rows if r.get("Symbol")}
    if len(members) < 500:
        raise ValueError("Official NIFTY Total Market list looks incomplete")
    return members


def to_bars(candles) -> list[Bar]:
    return [Bar(c.open_time.astimezone(IST), c.open, c.high, c.low, c.close, c.volume) for c in candles if c.is_closed]


class IdeasService:
    def __init__(self, settings, manager, watch_market, store: IdeaStore, session_engine=None,
                 ban_list=None, bar_cache_path=None) -> None:
        from ideas.session import MarketSessionEngine
        self.settings, self.manager, self.watch_market, self.store = settings, manager, watch_market, store
        self.sessions = session_engine or MarketSessionEngine()
        self.ban_list = ban_list  # BanListStore | None; None disables the gate (safe default)
        import os
        try:
            rps = max(0.5, float(os.getenv("IDEAS_KITE_HISTORY_RPS", "2.0")))
        except ValueError:
            rps = 2.0
        self.limiter = RateLimiter(rps)
        self.quote_limiter = RateLimiter(1.0)    # Kite quote endpoint: separate budget from history
        self.tuning = PassTuning.from_env()
        # T-1429: the day's closed bars on disk, so a restart starts warm (None = memory only: tests, replay)
        self.bar_store = BarCacheStore(bar_cache_path) if bar_cache_path is not None else None
        # T-3013 / T-2943: one line per pass (stage seconds + heap gauge) next to the decisions database; None = off
        self.pass_log_dir = (Path(bar_cache_path).parent / pass_record.PASS_TIMINGS_DIR
                             if bar_cache_path is not None else None)
        self.cache = BarCache(record=self.bar_store is not None)
        self._bars_restored: date | None = None
        self._restore_lock = asyncio.Lock()
        self.history_calls: dict[str, int] = defaultdict(int)   # T-1429: history (Kite) reads per pass lane
        self.engine_bars = bar_source.default_engine()   # T-1176: underlying bars per ORCHESTRATOR_UNDERLYING_BARS
        self.my_strategy_sink = None   # T-3144: api.py sets the gateway's route; none (a Test-a-day sandbox): no pass
        self._my_seen: dict[tuple[str, str], datetime] = {}   # (family, symbol) -> last candle close judged today
        self._my_warm: set[tuple[date, int]] = set()          # (day, token) whose closed sessions' bars are held
        self._my_task: asyncio.Future | None = None
        self._my_warmed_day: date | None = None
        self._lane_task: asyncio.Future | None = None   # T-3266: the options alert lane's run of the current close
        self._lane_pending: dict = {}                     # trigger id -> trigger whose price read is retried
        self._lane_list: tuple | None = None              # (day, read at, the evening list body)
        self._lane_prev: tuple | None = None              # ((day, roots), {root: (high, low)})
        # T-1552 stage 3: where option contracts' intraday bars come from (ideas.option_bars_source, read per pass;
        # default kite_history = the behaviour before stage 3) and the leases that record their stream
        self.option_bars = bar_source.KITE_HISTORY
        self._option_tokens: set[int] = set()
        self._entry_spots: dict = {}   # T-3024: levels._spot_at_entry's settled answers (today's)
        self.stream_leases = StreamLeases()
        self.cache_day: date | None = None
        self.save_lock = asyncio.Lock()          # policy + save of one pass at a time (fetches overlap freely)
        self.lock = asyncio.Lock()
        self.members_cache: tuple[float, dict] | None = None
        self._prev: dict[tuple[str, date], object] = {}
        self._earlier_read: set[tuple[int, date]] = set()   # T-3148: (token, day) whose earlier sessions were read
        self._daily_rechecked: dict[str, date] = {}   # T-2638: symbol -> session its overlap was re-read fresh
        self._slow_seen: dict[str, float] = {}
        self._equity_triggers: dict[str, list[tuple[str, float, float]]] = {}   # symbol -> (side, trigger, ATR), today
        self._screen_prices: dict[str, float] = {}   # T-1312: last prices of this slow pass's equity quote screen
        self._staged_seen: dict[str, float] = {}
        self._level_told: set[tuple] = set()   # finding 3: (session, root, side) whose level notice this process raised
        self._screen_quotes: dict[str, dict] = {}   # T-2686: this fast pass's batch quote rows (symbol -> row)
        self._screen_quotes_at = float("-inf")       # T-3007: when those rows were read (clk.monotonic)
        self._shortlist: tuple[str, ...] = ()       # T-2686: the scanner shortlist of the last fast pass, best first
        self._stop_crossed: dict[str, str] = {}   # T-939: ACTIVE idea id -> time of the fresh quote that crossed its stop
        # T-1464 / T-1834: one stop-watch incident (one WARN, a summary every STOP_WATCH_REPORT_S, one recovery line)
        self._stop_watch_incidents = stop_watch_incidents()
        self._stop_watch_clean_since: float | None = None   # T-1990: start of the current clean spell (epoch s)
        self._profiles = PriorProfiles()   # T-1753: one volume profile per underlying while its earlier bars hold
        self._profile_fetched: set[int] = set()   # T-1339: underlyings whose 7-day 5m series the staged lane fetched today
        self._started_at = clk.monotonic()
        self.clock = clk.now   # per-instance override for tests; default = the process clock (T-1388)
        self._latencies: list[dict] = []         # entry-event latencies of the current session
        self._latency_day: date | None = None
        self.last_late: list[dict] = []          # T-1249: entries the last save labelled LATE
        self.state = {"state": "IDLE", "phase": None, "done": 0, "total": 0, "error": None,
                      "started_at": None, "finished_at": None, "last_intraday_pass": None,
                      "timeliness": {"target_seconds": self.tuning.latency_target_s, "events": 0},
                      "card_errors": {}, "card_errors_total": 0, "fast_pass_failures": 0}
        # P3: (symbol, stage, error class) already logged today, so a card failing every pass is logged once
        self._card_error_logged: set[tuple[str, str, str]] = set()
        self._card_error_day: date | None = None
        # P4: fast-pass health (worker loop): failures in a row and the time the last pass completed
        self._fast_failures = 0
        self._last_fast_done: datetime | None = None
        self._watch_since: datetime | None = None
        self._sweep_due = 0.0   # T-1886: monotonic time of the next untracked-ideas sweep (worker loop)

    def params(self) -> dict:
        """config/ideas.yaml (load_params). T-1568/T-1719: called on the event loop by every pass and signal; load_params
        parses the YAML once per content (config_cache.parse_yaml, T-1669) and hands each caller its own copy, so
        an edit applies on the next call without a restart. T-2430: the owner's live switches (option_bars_source,
        option_bars_lease_picks; ideas.runtime_switches) are laid over the file's values."""
        return runtime_switches.apply(load_params())

    def last_completed_session(self, now: datetime | None = None) -> date:
        """The newest session whose DAY bar is final. G7 / time-awareness audit #15: today counts only once
        shared.session.bars_final_at(now, day_bars=True) has passed (end of the day's last trading phase, the CM
        post-close 15:50-16:00 in the CAS era, plus the bar settle), not at the official close (15:35): the daily scan
        fired at 15:35 and stored a day bar the post-close session still changed, and refresh_daily then skipped
        today, so ranking and volume used a partial day bar all evening and at the next pre-open. An unverified day
        gives no final time (fail closed: the previous session)."""
        now_ist = (now or clk.now()).astimezone(IST)
        day = now_ist.date()
        schedule = getattr(self.sessions, "schedule", None)
        final = shared.session.bars_final_at(now_ist, schedule, day_bars=True)
        if final is not None and final.astimezone(IST).date() == day and now_ist >= final:
            return day
        day -= timedelta(days=1)
        # T-1641: the previous session from the one schedule reader (a served special session counts; a day the
        # calendar cannot verify counts when it may be a session)
        return shared.session.previous_session(day, schedule=getattr(self.sessions, "schedule", None), inclusive=True)

    async def members(self) -> dict[str, dict]:
        if self.members_cache and clk.monotonic() - self.members_cache[0] < 86400:
            return self.members_cache[1]
        try:
            response = await self.manager.client.get(UNIVERSE_SOURCE, timeout=15, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*", "Referer": "https://niftyindices.com/"})
            response.raise_for_status()
            members = parse_members(response.text)
        except (httpx.HTTPError, ValueError, KeyError):
            cached = await asyncio.to_thread(self.store.latest_scan)   # T-564: SQLite off the event loop
            if cached and cached.get("members"):
                return cached["members"]
            raise
        self.members_cache = (clk.monotonic(), members)
        return members

    async def catalogue(self) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        """Tokens and option contracts of the Kite catalogue. T-1568 (23 Oct: 'ideas/service.py:471 catalogue' blocked
        the decisions loop for 3.2 s): this was rebuilt from all ~90k catalogue rows on the event loop for every signal
        and every pass, although WatchMarket keeps the same row list for an hour. It is now built once per row list,
        in a worker thread, and reused while WatchMarket returns that same list."""
        rows = await self.watch_market.catalogue()
        memo = getattr(self, "_catalogue_memo", None)
        if memo is not None and memo[0] is rows:
            return memo[1]
        built = await asyncio.to_thread(self._build_catalogue, rows)
        self._catalogue_memo = (rows, built)
        return built

    def _build_catalogue(self, rows: list[dict]) -> tuple[dict[str, int], dict[str, list[Contract]]]:
        tokens = {r["symbol"]: r["instrument_token"] for r in rows if r["exchange"] == "NSE" and r["segment"] == "NSE"}
        self.token_names = {r["instrument_token"]: r["symbol"] for r in rows}   # E-008: warnings name the symbol
        # T-876: each stock's own price tick from the same Kite catalogue (no extra request); unknown = 0.05 fallback
        set_instrument_ticks({r["symbol"]: r.get("tick_size") for r in rows
                              if r["exchange"] == "NSE" and r["segment"] == "NSE" and r.get("tick_size")})
        contracts: dict[str, list[Contract]] = defaultdict(list)
        self._option_tokens = {r["instrument_token"] for r in rows if r["exchange"] in OPTION_EXCHANGES}   # T-1552
        for r in rows:
            if r["exchange"] in OPTION_EXCHANGES:   # T-1256: the contract keeps its master exchange (NFO / BFO)
                contracts[r["underlying"]].append(Contract(r["symbol"], r["instrument_token"], r["underlying"],
                                                           date.fromisoformat(r["expiry"]), r["strike"],
                                                           r["option_type"], r["lot_size"], r.get("tick_size"),
                                                           r["exchange"]))
        return tokens, contracts

    def _volume_profile(self, token: int, today: date, params: dict):
        """T-876: the time-of-day volume profile of an underlying from the 5-minute bars the slow pass already cached
        (7 calendar days back; no new request here). None = not available: no immediate staged entry this pass.
        T-900: the window starts at that day's CM_CAS open from config/session_schedule.yaml (T-492), not a literal;
        the cache filters ts >= start, so these are the bars the slow pass stored from its own 7-day start."""
        return self._profiles.profile(token, self.cache.bars(token, "5m", five_minute_start(today)), today,
                                      params.get("staged") or params)   # T-1753: reused while those bars are unchanged

    async def _prefetch_profiles(self, batch: list[tuple[str, int, str]], ready: list[bool], today: date,
                                 session_start: datetime, now: datetime, urgent: bool, deadline: float | None,
                                 params: dict) -> int:
        """T-1339 (live 22 Oct PRESTIGE: one setup derived two ways, 6 ideas): the immediate "at" entry needs the
        time-of-day volume profile, which came only from the 5-minute bars the slow option lane happened to cache, so a
        restart (empty cache) or a symbol outside that lane decided the same closed bars differently from a later pass.
        Now a staged target with a closed 1-minute bar beyond its prior-day level (the immediate path's precondition)
        and no profile gets its 7-day 5-minute series here, through the shared limiter, once per day (the slow lane
        then extends the same cached series instead of fetching it). Returns how many series were fetched."""
        need = []
        for (symbol, token, _), ok in zip(batch, ready):
            if not ok or token in self._profile_fetched or is_index_symbol(symbol):
                continue
            if self._volume_profile(token, today, params) is not None:
                continue
            prev = self._prev_context(symbol, today)
            bars = self.cache.bars(token, "1m", session_start)
            if prev is None or not any(b.close > prev.high or b.close < prev.low for b in bars):
                continue
            need.append(token)
        if not need:
            return 0
        done = await self._prefetch([(token, "5m", five_minute_start(today)) for token in need], now, urgent, deadline)
        self._profile_fetched.update(token for token, ok in zip(need, done) if ok)
        return sum(done)

    def _symbol_for(self, token: int) -> str:
        return str((getattr(self, "token_names", None) or {}).get(token, "?"))

    async def _history(self, token: int, interval: str, start: datetime, end: datetime,
                       urgent: bool = True, deadline: float | None = None,
                       recheck: Callable[[bool], None] | None = None, close_reread: bool = False) -> list[Bar]:
        """T-1176: the one bar path (ideas.bar_source): the signal engine's completed 1m bars (resampled) when
        the engine holds the token and covers the window, else the market_data history endpoint. Only the history
        read takes a limiter slot; its typed failures (PermissionError, KiteHistoryError) are unchanged.
        T-1389: with a bars port installed (a Test-a-day sandbox run, ideas.ideas.ports) the recorded day answers
        instead, on the clock seam (no bar after the clock; nothing recorded = ports.DataGap, a KiteHistoryError).
        T-2638 ``recheck``: market_data's re-adjust read (``bar_source.insight_history``); a recorded day ignores it.
        T-3186 ``close_reread``: market_data's settled read of the newest day candles; a recorded day ignores it."""
        port = ports.bars()
        if port is not None:
            return to_bars(await port.candles(token, interval, start, end))

        async def slot() -> None:
            await self.limiter.wait(urgent, deadline)
            self.history_calls[_PASS_LANE.get()] += 1
            HISTORY_SENT.set(self.clock())     # T-2166: the read goes out now (read back by _bars, same task)

        # T-1552: an option contract's read carries the switch; an underlying's call is exactly as before
        option = ({"option_contract": True, "option_source": getattr(self, "option_bars", bar_source.KITE_HISTORY)}
                  if token in getattr(self, "_option_tokens", ()) else {})
        candles = await bar_source.read_candles(token, interval, start, end,
                                                history=bar_source.insight_history(self.manager.client, before=slot,
                                                                                  recheck=recheck,
                                                                                  close_reread=close_reread),
                                                engine=self.engine_bars, client=self.manager.client, caller="ideas",
                                                **option)
        return to_bars(candles)

    async def _bars(self, token: int, interval: str, start: datetime, now: datetime, urgent: bool = True,
                    deadline: float | None = None) -> list[Bar]:
        """Closed bars from ``start`` to ``now``: from the cache, asking Kite only for bars that can have closed since
        the last cached one (nothing at all when none can have). ADR-10: a pass no longer re-downloads a session.
        E-008: a failed Kite request raises KiteHistoryError from ``_history`` BEFORE the merge, so the cache keeps its
        bars (an empty "replace" merge would have wiped them) and the caller skips the symbol for this pass."""
        window = self.cache.fetch_window(token, interval, start, now)
        if window is not None:
            HISTORY_SENT.set(None)
            fresh = await self._history(token, interval, window[0], window[1], urgent, deadline)
            self.cache.merge(token, interval, start, fresh, replace=window[0] == start)
            # T-1976: closed bars are asked for once; T-2166: counted from when the read was sent, not the pass start
            self.cache.answered(token, interval, start, window, now, HISTORY_SENT.get())
        return self.cache.bars(token, interval, start)

    async def _warm_earlier_sessions(self, tokens: list[int], today: date, deadline: float | None) -> None:
        """The 5-minute bars of the sessions before ``today`` for ``tokens`` that hold none: final bars, one read per
        series per day through the shared limiter, never per pass. The read ends at the previous session's close (asked
        as of today's midnight), so market-data serves it from its stored days. T-3148: an index underlying has no
        slow-lane series, so its card's trend (EMA 50, 50 bars) stayed no data until mid-afternoon on today's bars alone."""
        start = five_minute_start(today)
        need = [t for t in tokens if (t, today) not in self._earlier_read
                and not any(b.session < today for b in self.cache.bars(t, "5m", start))]
        if need:
            midnight = datetime(today.year, today.month, today.day, tzinfo=IST)
            done = await self._prefetch([(t, "5m", start) for t in need], midnight, False, deadline)
            self._earlier_read.update((t, today) for t, ok in zip(need, done) if ok)

    async def _prefetch(self, requests: list[tuple[int, str, datetime]], now: datetime, urgent: bool,
                        deadline: float | None = None) -> list[bool]:
        """Fetch many (token, interval, start) series with bounded concurrency. Returns per request whether its bars
        are now in the cache; a failed or not-attempted (deadline) request is False and the pass skips that symbol.
        The shared limiter spaces every request, so this only overlaps round-trip time. A rejected Kite token aborts."""
        done = [False] * len(requests)
        gate = asyncio.Semaphore(self.tuning.concurrency)
        fatal: list[BaseException] = []

        async def one(index: int) -> None:
            token, interval, start = requests[index]
            async with gate:
                if deadline is not None and clk.monotonic() > deadline:
                    return
                try:
                    await self._bars(token, interval, start, now, urgent, deadline)
                    done[index] = True
                except LimiterDeadline:
                    return          # not reached within the budget: first in line next pass (least recently seen)
                except PermissionError as exc:
                    fatal.append(exc)
                except KiteHistoryError as exc:   # E-008: not "no new bars"; cache kept, symbol skipped this pass
                    _log.warning("idea_history_failed symbol=%s token=%s interval=%s error=%s",
                                 self._symbol_for(token), token, interval, exc)
                except Exception as exc:   # one bad symbol never stops the pass
                    _log.warning("idea_history_failed token=%s interval=%s error=%s", token, interval,
                                 type(exc).__name__)

        await asyncio.gather(*(one(i) for i in range(len(requests))))
        if fatal:
            raise fatal[0]
        return done

    # T-498 (corporate actions): Kite adjusts its historical candles for splits, bonuses, rights, spin-offs and
    # extraordinary dividends, retroactively, so a past date can return different prices later (the Zerodha support
    # citation, retrieved 2026-11-01, is in shared.contracts.kite_history; WHEN Kite applies it is UNVERIFIED; there is
    # no corporate-actions API). Appending only new days would leave our stored pre-event bars unadjusted next to
    # adjusted new ones: a fake jump in every level built on them. So each refresh re-reads the last DAILY_OVERLAP_DAYS
    # of days we already hold; if any overlapping close moved (shared.contracts.kite_history close_moved, the one
    # re-adjust rule) or market_data reports the re-adjustment, the symbol's whole series is refetched and replaced in
    # one transaction.
    # T-2638 (found 1 Nov 2026): the overlap went through market_data's plain read, which serves held completed days
    # without asking Kite, so the check compared the cache with itself. The overlap is now market_data's re-adjust read
    # (``recheck``, T-2636: fresh from Kite) once per symbol and trading session (shared.session.session_of; a weekend,
    # holiday or pre-open morning belongs to the last session; an unverified day = the plain read, nothing recorded).
    DAILY_OVERLAP_DAYS = 10
    DAILY_HISTORY_DAYS = 450

    @staticmethod
    def readjusted(stored: list[Bar], fetched: list[Bar]) -> list[str]:
        """Sessions present in both whose close moved (shared close_moved); [] = consistent."""
        mine = {b.session: b.close for b in stored}
        return [f"{b.session.isoformat()} {mine[b.session]:g}->{b.close:g}" for b in fetched
                if b.session in mine and close_moved(mine[b.session], b.close)]

    @staticmethod
    def close_corrected_only(moved: list[str], last: date) -> bool:
        """T-2053: True when the ONLY overlap session that moved is the newest one we stored. A corporate action makes
        Kite re-adjust every bar before the ex-date, so the whole overlap moves; one moved newest bar is that day's
        close being corrected after we stored it (e.g. a bar stored before the official close was final: 16-23 Oct
        the 15:35 scan stored a provisional close and the next scan refetched ~710 whole series, 1,460 history calls
        in 12 min on 26 Oct). Upserting the overlap fixes that bar; no 450-day refetch."""
        return len(moved) == 1 and moved[0].split(" ", 1)[0] == last.isoformat()

    @staticmethod
    def overlap_readjusted(stored: list[Bar], fetched: list[Bar]) -> bool:
        """T-3186: a bar whose open moved with its close is a re-adjustment (the T-2053 rule, ``candle_readjusted``): the
        evening's day candle is later corrected in close and volume alone."""
        mine = {b.session: b for b in stored}
        return any(close_moved(mine[b.session].close, b.close) and close_moved(mine[b.session].open, b.open)
                   for b in fetched if b.session in mine)

    def closes_reread_due(self, latest: dict | None) -> bool:
        """T-3186: the newest day candles are read once more after the morning login and before the pre-open, because the
        evening's read can hold the pre-auction close. Due while no scan of that session was made from the settled
        instant on (a saved scan is the record, so a restart does not read again)."""
        session = shared.session.day_close_reread_due(self.clock())
        if session is None:
            return False
        if not latest or latest.get("as_of") != session.isoformat():
            return True
        return shared.session.day_close_provisional(session, datetime.fromisoformat(str(latest.get("created_at"))))

    async def _daily_overlap(self, symbol: str, token: int, start: datetime, end: datetime,
                             close_reread: bool = False) -> tuple[list[Bar], bool]:
        """T-2638: (day bars of [start, end], market_data re-adjusted the token). Once per symbol and trading session
        the read is market_data's re-adjust check (fresh from Kite; it drops the token's held days on a moved close);
        otherwise, and on an unverified day (session None, nothing recorded), the plain read. T-3186 ``close_reread``:
        market_data's settled read, which keeps its own once-per-session mark."""
        if close_reread:
            settled_read: list[bool] = []
            bars = await self._history(token, "day", start, end, recheck=settled_read.append, close_reread=True)
            return bars, any(settled_read)
        session = shared.session.session_of(clk.now())
        if session is None or self._daily_rechecked.get(symbol) == session:
            return await self._history(token, "day", start, end), False
        seen: list[bool] = []
        bars = await self._history(token, "day", start, end, recheck=seen.append)
        self._daily_rechecked[symbol] = session   # only after a read that succeeded: a failure re-reads next scan
        return bars, any(seen)

    def _drop_daily_contexts(self, symbol: str) -> None:
        """T-2638: the previous-session contexts held in memory for ``symbol`` were built on the replaced series."""
        for key in [k for k in self._prev if k[0] == symbol]:
            self._prev.pop(key, None)

    async def refresh_daily(self, symbols: list[str], tokens: dict[str, int], target: date,
                            recheck: set[str] | None = None, reread_closes: bool = False) -> None:
        """Daily bars of ``symbols`` through ``target``. ``recheck`` names the symbols whose overlap is read fresh
        once per session (the equities: an index is never re-adjusted); None = every symbol.
        T-3186 ``reread_closes``: the morning pass (``closes_reread_due``). A symbol that already holds ``target`` is read
        again as well, indices too, until the pre-open; the symbols not reached wait for the next evening's overlap read.
        A corrected close replaces that bar alone and drops the contexts built on it, never the series."""
        self.state.update(phase="DAILY_BARS", done=0, total=len(symbols))
        end = session_close_at(target)          # T-360: schedule-driven (official close known)
        readjusted: dict[str, str] = {}
        corrected: dict[str, str] = {}
        not_reached = 0
        for symbol in symbols:
            if reread_closes and shared.session.day_close_reread_due(clk.now()) is None:
                not_reached += 1
                self.state["done"] += 1
                continue
            last = await asyncio.to_thread(self.store.last_daily_session, symbol)   # T-564: off the loop
            if not last or last < target or reread_closes:
                start = shared.session.fetch_start(last - timedelta(days=self.DAILY_OVERLAP_DAYS) if last
                                                   else target - timedelta(days=self.DAILY_HISTORY_DAYS))
                dropped = False
                try:
                    if last and (recheck is None or symbol in recheck or reread_closes):
                        bars, dropped = await self._daily_overlap(symbol, tokens[symbol], start, end, reread_closes)
                    else:
                        bars = await self._history(tokens[symbol], "day", start, end)
                except KiteHistoryError as exc:   # E-008: keep the stored daily bars; retried on the next scan
                    _log.warning("idea_daily_history_failed symbol=%s error=%s", symbol, exc)
                    bars = []
                bars = [b for b in bars if b.session <= target]
                held = await asyncio.to_thread(self.store.daily_bars, symbol) if last else []
                moved = self.readjusted(held, bars)
                if moved and not dropped and (self.close_corrected_only(moved, last) or (
                        reread_closes and not self.overlap_readjusted(held, bars))):
                    corrected[symbol] = moved[-1]   # the upsert below replaces that bar
                    if reread_closes:
                        self._drop_daily_contexts(symbol)
                elif moved or dropped:
                    try:
                        full = await self._history(tokens[symbol], "day", shared.session.fetch_start(
                            target - timedelta(days=self.DAILY_HISTORY_DAYS)), end)
                    except KiteHistoryError as exc:   # keep the old series; the next scan tries again (overlap still moved)
                        _log.warning("idea_daily_readjust_failed symbol=%s error=%s", symbol, exc)
                        full = []
                    full = [b for b in full if b.session <= target]
                    if full:
                        await asyncio.to_thread(self.store.replace_daily_bars, symbol, full)
                        self._drop_daily_contexts(symbol)
                        readjusted[symbol] = "; ".join(moved[:3]) or "market-data re-adjusted"
                        _log.warning("idea_daily_readjusted symbol=%s sessions=%d first_moved=%s market_data=%s",
                                     symbol, len(full), moved[0] if moved else "-", dropped)
                    self.state["done"] += 1
                    continue
                await asyncio.to_thread(self.store.upsert_daily_bars, symbol, bars)
            self.state["done"] += 1
        self.state["daily_readjusted"] = {"session": target.isoformat(), "symbols": readjusted}
        self.state["daily_close_corrected"] = {"session": target.isoformat(), "count": len(corrected),
                                               "sample": dict(sorted(corrected.items())[:5])}
        if reread_closes:
            self.state["daily_close_reread"] = {"session": target.isoformat(), "at": clk.now().isoformat(),
                                                "read": len(symbols) - not_reached, "not_reached": not_reached,
                                                "corrected": len(corrected)}
        if corrected:
            _log.info("idea_daily_close_corrected symbols=%d session=%s", len(corrected),
                      next(iter(corrected.values())).split(" ", 1)[0])

    async def scan(self, reread_closes: bool = False) -> dict:
        """The daily ranking. T-3186 ``reread_closes``: the morning pass; the F&O names are read first, the pre-open ends it."""
        async with self.lock:
            self.state.update(state="RUNNING", error=None, started_at=clk.now().isoformat())
            try:
                params = self.params()
                members = await self.members()
                tokens, contracts = await self.catalogue()
                target = self.last_completed_session()
                symbols = sorted(s for s in members if s in tokens)
                # T-591: daily bars of every staged index target (NIFTY as NIFTY_50, others under their option root)
                index_daily = {t.daily_key: t.token for t in index_targets(params.get("staged"))[0]}
                index_daily.setdefault("NIFTY_50", 256265)   # NIFTY daily also feeds the regime / backtest gate
                from ideas.ideas import vix_context
                index_daily.setdefault(vix_context.DAILY_KEY, vix_context.KITE_TOKEN)   # T-495: card VIX context
                order = symbols + list(index_daily)
                if reread_closes:   # the indices and the names ideas act on first: the pre-open may cut the pass short
                    order = list(index_daily) + sorted(symbols, key=lambda s: (not contracts.get(s), s))
                await self.refresh_daily(order, {**tokens, **index_daily}, target, recheck=set(symbols),
                                         reread_closes=reread_closes)
                self.state.update(phase="RANKING")
                contexts = await asyncio.to_thread(self._scan_contexts, symbols, target)   # T-564: off the loop
                ranked = await asyncio.to_thread(rank_universe, contexts, members, params,
                                                 lambda s: contracts.get(s, []))
                scan = {"scan_id": uuid4().hex, "created_at": clk.now().isoformat(),
                        "as_of": target.isoformat(), "mode": "LIVE", "config_version": params["config_version"],
                        # T-3186: a same-evening day close may still be the pre-auction price; said, not hidden
                        "day_close": ("PROVISIONAL" if shared.session.day_close_provisional(target, clk.now())
                                      else "SETTLED"),
                        "algorithm_version": params["algorithm_version"],
                        "universe": {"name": "NIFTY TOTAL MARKET", "source": UNIVERSE_SOURCE, "members": len(members),
                                     "with_current_bars": len(contexts), "missing_tokens": len(members) - len(symbols)},
                        "members": members, **ranked}
                await asyncio.to_thread(self.store.save_scan, scan)
                self.state.update(state="IDLE", phase=None, finished_at=clk.now().isoformat())
                return scan
            except Exception as exc:
                self.state.update(state="FAILED", phase=None, error=f"{type(exc).__name__}: {exc}"[:300],
                                  finished_at=clk.now().isoformat())
                raise

    def _scan_contexts(self, symbols: list[str], target: date) -> dict:
        contexts = {}
        for symbol in symbols:
            bars = self.store.daily_bars(symbol)
            if bars and bars[-1].session == target:
                contexts[symbol] = daily_contexts(symbol, bars)[-1]
        return contexts

    def alert_filter_market(self, symbol: str, direction: int, at: datetime) -> dict:
        """T-3200: the bar and day facts the alert filter reads, from what this service already holds; no network. Anything not held is unknown, and an unknown fails its switch. Only asked when the chosen option needs it."""
        from ideas.alerts import filter_facts
        try:
            params = self.params()
            targets = _index_spots(params)
            spot_names = {root: t.symbol for root, t in targets.items()}
            tokens = dict((getattr(self, "_catalogue_memo", None) or (None, ({}, {})))[1][0])
            tokens.update({t.symbol: t.token for t in targets.values()})
            day = at.astimezone(IST).date()

            def bars_of(name: str) -> list[Bar]:
                token = tokens.get(name)
                if not token:
                    return []
                five = self.cache.bars(token, "5m", five_minute_start(day))
                fifteen = self.cache.bars(token, "15m", shared.session.fetch_start(day - timedelta(days=filter_facts.USUAL_HISTORY_DAYS)))
                today = [b for b in self.cache.bars(token, "1m", shared.session.fetch_start(day)) if b.ts < at]
                return filter_facts.earlier_bars(five, fifteen, day) + today

            def daily_of(name: str) -> list[tuple]:
                return [(b.session, b.open, b.high, b.low, b.close) for b in self.store.daily_bars(name) if b.session < day]

            memo = self.__dict__.setdefault("_filter_views", {})
            return filter_facts.market_facts(symbol, spot_names.get(index_root(symbol), symbol), direction, at, bars_of, daily_of, memo)
        except Exception:   # never a failed pass: the facts stay unknown and the switch fails closed
            _log.warning("alert_filter_market_unread symbol=%s", symbol, exc_info=True)
            return {}

    def _daily_many(self, symbols) -> dict[str, list[Bar]]:
        """T-564: {symbol: stored daily bars} in ONE worker-thread call (was one synchronous read per symbol on the
        event loop; with another writer holding the lock each read could freeze the loop for the 30 s busy wait)."""
        return {symbol: self.store.daily_bars(symbol) for symbol in symbols}

    # ── live passes (T-252 / WS-C) ───────────────────────────────────────────────────────────────────────────
    # Why a pass took ~14 minutes (06-trade-analysis 3.7, 03-performance F17): every pass downloaded 15m / 5m / 1m
    # history again for ~235 symbols plus option series, one request at a time through a 2/s limiter (a Kite round
    # trip of 0.5-1 s each, so ~0.9 s per request), then slept 300 s. Now: bars are cached and fetched incrementally;
    # a one-request quote screen decides which symbols can have triggered; armed ideas and near-trigger symbols go
    # first; round trips overlap (the limiter still spaces every request); the slow families run in their own task.

    def _reset_day(self, today: date) -> None:
        if self.cache_day != today:
            self.cache.clear()
            self._prev.clear()
            self._slow_seen.clear()
            self._equity_triggers.clear()
            self._staged_seen.clear()
            self._level_told.clear()
            self._profile_fetched.clear()
            self._started_at = clk.monotonic()
            self.cache_day = today

    async def _day_ready(self, today: date) -> None:
        """``_reset_day`` and, once per trading day, the T-1429 warm start: the bars this day's earlier process merged
        are put back into the cache before any pass asks Kite for anything, so a restart asks only for the bars closed
        since (the same incremental reads a warm process makes). Off in a sandbox run (bars port) and without a store.
        A file that cannot be read starts cold, exactly as before."""
        self._reset_day(today)
        if self.bar_store is None or ports.bars() is not None or self._bars_restored == today:
            return
        async with self._restore_lock:
            if self._bars_restored == today:
                return
            began = clk.monotonic()
            try:
                series = await asyncio.to_thread(self.bar_store.load, today)
            except Exception as exc:   # noqa: BLE001 - a broken file means a cold start, never a failed pass
                _log.warning("idea_bar_cache_restore_failed error=%s", type(exc).__name__)
                series = {}
            count, bars = self.cache.install(series) if self.cache_day == today else (0, 0)
            self._bars_restored = today
            self.state["bar_cache"] = {"restored_series": count, "restored_bars": bars,
                                       "restore_seconds": round(clk.monotonic() - began, 2), "written_bars": 0,
                                       "write_failures": 0}
            if count:
                _log.info("idea_bar_cache_restored series=%d bars=%d seconds=%.2f", count, bars,
                          clk.monotonic() - began)

    async def _persist_bars(self, today: date) -> None:
        """T-1429: write this pass's merges to the day's store (in a worker thread). A failed write is put back in
        front of the queue and retried with the next pass, so the file never skips a merge.
        Code review 23 Oct #5: the fast and slow passes both write; one asyncio lock spans take + write + requeue, so
        batches reach the file in the order they were taken (a later reset can never be overwritten by older bars, and a
        failed batch is back in front before the next one is taken)."""
        if self.bar_store is None or ports.bars() is not None or self.cache_day != today:
            return
        loop = asyncio.get_running_loop()
        held = getattr(self, "_bar_write_lock", None)
        if held is None or held[0] is not loop:   # one lock per event loop (tests run several loops)
            held = self._bar_write_lock = (loop, asyncio.Lock())
        async with held[1]:
            ops = self.cache.take_pending()
            if not ops:
                return
            view = self.state.setdefault("bar_cache", {"written_bars": 0, "write_failures": 0})
            try:
                written = await asyncio.to_thread(self.bar_store.write, today, ops)
                view["written_bars"] = view.get("written_bars", 0) + written
            except Exception as exc:   # noqa: BLE001 - persistence never fails a pass
                if self.cache_day == today:
                    self.cache.requeue(ops)
                view["write_failures"] = view.get("write_failures", 0) + 1
                _log.warning("idea_bar_cache_write_failed error=%s pending_ops=%d", type(exc).__name__, len(ops))

    def _live(self, now: datetime) -> bool:
        return self.sessions.current_session(now).value in LIVE_SESSIONS

    def _exit_window(self, now: datetime) -> bool:
        """G7 #21: exit tracking only, outside LIVE_SESSIONS: the CLOSING_AUCTION phase (F&O still trades) and, after
        the F&O close (schedule FO.close), one slow interval more so the bar ending at the close is read once. A day
        the schedule cannot answer has no CLOSING_AUCTION phase (session engine UNKNOWN): no pass (fail closed)."""
        session = self.sessions.current_session(now).value
        if session == "CLOSING_AUCTION":
            return True
        if session != "POST_MARKET":
            return False
        ist = now.astimezone(IST)
        close = shared.session.resolve_time("FO.close", ist.date(), getattr(self.sessions, "schedule", None))
        if close is None:
            return False
        end = datetime.combine(ist.date(), close, IST) + timedelta(seconds=self.tuning.slow_interval_s)
        return ist < end

    async def _open_idea_ids(self) -> frozenset:
        rows = [row for status in OPEN_STATUSES
                for row in await asyncio.to_thread(self.store.ideas, status, 5000, None, False, 0, "none")]
        return frozenset(r["idea_id"] for r in rows)

    async def _pass_mode(self, now: datetime) -> tuple[str | None, frozenset | None]:
        """('live', None): entries and exits; ('exits', open idea ids): G7 #21, exits of open ideas only; (None, None):
        no pass."""
        if self._live(now):
            return "live", None
        if self._exit_window(now):
            return "exits", await self._open_idea_ids()
        return None, None

    def _ban_today(self, today: date) -> dict | None:
        """Today's F&O ban status (ideas/ban_gate.py: unloaded = unknown, never "not banned"); shown in state."""
        ban = ban_gate.status(self.ban_list, today)
        if ban is not None:
            unknown = None if ban["loaded"] else ban_gate.unknown_reason(ban["date"])
            if unknown and (self.state.get("ban_list") or {}).get("unknown") != unknown:
                _log.warning("idea_ban_list_unknown date=%s: no new stock-option ideas until it is loaded", ban["date"])
            # user 9 Oct 2026: today's missing -> the previous trading day's list, labelled (basis PREVIOUS_DAY)
            self.state["ban_list"] = {"date": ban["date"], "loaded": ban["loaded"], "unknown": unknown}
            if ban.get("basis") == ban_gate.BASIS_PREVIOUS_DAY:
                self.state["ban_list"].update(basis=ban["basis"], basis_date=ban["basis_date"], label=ban["label"])
        return ban

    def _load_prev(self, symbol: str, today: date):
        # Require the immediately preceding verified session, not the newest row
        # that happens to exist. Missing history must never reuse older levels.
        if not self.sessions.calendar_verified(today):
            return None
        expected = today - timedelta(days=1)
        for _ in range(20):
            if not self.sessions.calendar_verified(expected):
                return None
            if self.sessions.is_market_open_today(expected):
                break
            expected -= timedelta(days=1)
        else:
            return None
        daily = self.store.daily_bars("NIFTY_50" if symbol == "NIFTY 50" else symbol)
        # T-369: only contexts with a warmed-up ATR (14 sessions) can size anything; earlier ones are unusable
        prev = [c for c in daily_contexts(symbol, daily) if c.session == expected and c.atr is not None] if daily else []
        return prev[-1] if prev else None

    def _prev_context(self, symbol: str, today: date):
        key = (symbol, today)
        if key not in self._prev:
            self._prev[key] = self._load_prev(symbol, today)
        return self._prev[key]

    async def _warm_prev(self, symbols, today: date) -> None:
        """T-564: load the missing previous-session contexts in ONE worker-thread call. 9 Oct 14:04 the watchdog named
        _hot_symbols -> _prev_context -> store.daily_bars: a synchronous read per symbol on the event loop, re-run
        after every restart (the cache is per day, in memory). _prev_context then answers from the cache."""
        missing = [s for s in dict.fromkeys(symbols) if self._prev.get((s, today)) is None]
        if not missing:
            return
        loaded = await asyncio.to_thread(lambda: {s: self._load_prev(s, today) for s in missing})
        for symbol, prev in loaded.items():
            self._prev[(symbol, today)] = prev

    async def _commit(self, fresh_slow: list[Idea], fresh_staged: list[Idea], now: datetime, params: dict,
                      sectors: dict[str, str], bars_for) -> int:
        """Budget, duplicate silencing and save for one pass. The budget and the duplicate rule are decided over the
        whole day (stored ideas this pass did not re-simulate join as read-only context), exactly as when every pass
        re-simulated everything, so a partial pass cannot hand out a slot twice. Only the fresh ideas are saved."""
        open_ids = _EXITS_ONLY.get()   # G7 #21: an exits-only pass saves the exits of open ideas only
        fresh_slow = exits_only(fresh_slow, open_ids)
        settled = _SETTLED_PAST.get()   # T-3013: past-session derivations no save can change never reach the save
        if settled is not None and fresh_slow:
            fresh_slow = drop_settled_past(fresh_slow, *settled)
        if not fresh_slow + fresh_staged:
            stage_timing.add("commits_skipped", 1)
            return 0
        began = stage_timing.clock()
        try:
            return await self._commit_locked(fresh_slow, fresh_staged, now, params, sectors, bars_for, open_ids)
        finally:
            stage_timing.lap("commit_s", began)
            stage_timing.add("commits", 1)

    async def _commit_locked(self, fresh_slow: list[Idea], fresh_staged: list[Idea], now: datetime, params: dict,
                             sectors: dict[str, str], bars_for, open_ids: frozenset | None) -> int:
        async with self.save_lock:
            today = now.astimezone(IST).date()
            stored = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "full")
            # T-361 (H-002): a withdrawn staged idea takes no budget slot and never silences the genuine setup; a fresh
            # derivation of a withdrawn id is budgeted under the successor id it is saved with. T-1339: the store owns
            # that walk (IdeaStore._chain); this used to re-key here too, so save_ideas never knew the idea had
            # already replaced one and withdrew it again on every disagreement.
            if any(i.get("status") == WITHDRAWN for i in stored):
                fresh_staged = await asyncio.to_thread(self.store.resolve_successors, fresh_staged)
            # T-2402 late TIME_EXIT (live 3-4 Nov: all 12 'levels corrected' replacements still ACTIVE at 15:15 got
            # their plan exit only from the 16:00 sweep, 0 of 77 other staged ideas): the exits-only filter keeps the
            # STORED open ids, but a replacement's derivation carries its withdrawn original's id until the successor
            # walk above re-keys it, so filtering before the walk dropped every closing-auction exit of a replacement
            fresh_staged = exits_only(fresh_staged, open_ids)
            if not fresh_slow + fresh_staged:
                return 0
            # T-1491: events stored before the bar-time key keep their stored ids, so the budget, the silencing and
            # the backtest gate below see them as stored (save_ideas does the same; this keeps their ids in step)
            fresh_staged = await asyncio.to_thread(self.store.adopt_stored, fresh_staged)
            fresh = fresh_slow + fresh_staged
            # T-1352: an idea the store attached to another idea's contract is never created; it takes no budget slot
            # and no part in the duplicate rule. It is still handed to save_ideas, which records its new events on the
            # attachment (and never creates it).
            attached_ids = await asyncio.to_thread(self.store.attached_ids, today)
            attached = [i for i in fresh if i.idea_id in attached_ids]
            if attached:
                fresh_slow = [i for i in fresh_slow if i.idea_id not in attached_ids]
                fresh_staged = [i for i in fresh_staged if i.idea_id not in attached_ids]
                fresh = fresh_slow + fresh_staged
            fresh_ids = {i.idea_id for i in fresh}
            ghosts = []
            for item in stored:
                if item["idea_id"] in fresh_ids or not item.get("events") or item.get("status") == WITHDRAWN:
                    continue
                try:
                    ghosts.append(idea_from_stored(item))
                except (KeyError, TypeError, ValueError):
                    continue
            ghost_slow = [g for g in ghosts if g.family not in STAGED_FAMILIES]
            ghost_staged = [g for g in ghosts if g.family in STAGED_FAMILIES]
            held_events = {e.event_id for g in ghosts for e in g.events if "backtest_hold" in e.detail}
            held_ideas = {g.idea_id for g in ghosts if any("backtest_hold" in e.detail for e in g.events)}
            universe_slow, universe_staged = ghost_slow + fresh_slow, ghost_staged + fresh_staged
            # T-564: the risk.yaml read in a thread, never on the loop (T-878: no capital snapshot read any more).
            # An unreadable risk.yaml gives True (fail closed, T-878) unless the last mode read was off / advisory.
            if not await asyncio.to_thread(backtest_gate.enforce_mode):
                # off / advisory (the committed config): exactly the Batch 2 path; save_ideas stores the verdicts.
                apply_notification_budget(universe_slow, params)
                apply_staged_budget(universe_staged, params, sectors)
                screen = None
            else:
                # T-225 Batch 3 enforce: gate -> budget (held ideas take no slot) -> duplicate silencing -> save.
                screen = await asyncio.to_thread(self.store.backtest_screen, fresh_slow)
                apply_notification_budget(universe_slow, params, set(screen.held_ideas) | held_ideas)
                staged_screen = await asyncio.to_thread(self.store.backtest_screen, fresh_staged)
                apply_staged_budget(universe_staged, params, sectors, set(staged_screen.holds) | held_events)
                screen = screen.merge(staged_screen)
            detected = self.clock()
            # T-1249: a new entry seen after the timeliness target is labelled LATE (shown, never suppressed)
            known = {e.get("event_id") for item in stored for e in (item.get("events") or [])}
            # T-1339: beyond monitoring.max_entry_age_minutes it is MISSED: never approvable, one alert saying how late (T-3110)
            # T-2007: an entry whose live price is already past its entry by more than the one chase limit (risk.yaml
            # entry.max_premium_chase_percent) is LATE too, with the price now against the entry in its reason
            # T-2689: every new entry carries which way NIFTY is going now (slope, side of its average, 5-min swing
            # structure); against it, or unknown, the card states it and is never Ready (T-3110)
            self._stamp_market_now(fresh, known, detected, params)
            # T-2642 (mandate Part 4.1-4.2): every new entry carries its confirmation block (one vote per independent
            # indicator group); a trend that contradicts it keeps it Watch only (desk_action), the rest is information
            await asyncio.to_thread(self._stamp_confirmation, fresh, known, detected, params)
            chase_limit = (risk_gate.load_config()[0].get("entry") or {}).get("max_premium_chase_percent")
            self.last_late = label_late_entries(fresh, known, detected, self.tuning.latency_target_s,
                                                max_entry_age_s(params), self._live_price,
                                                chase_limit if isinstance(chase_limit, (int, float)) else None,
                                                self._held_back)
            log_late_entries(self.last_late, self.state.get("timeliness") or {}, _PASS_LANE.get())
            # T-225: saving also reads the backtest gate cache (file + SQLite I/O); keep it off the event loop.
            # T-365 (K-003): a live pass observes today only; past-session ideas it re-simulates are context, never
            # new live records (they belong to the replay store) and past-dated events are never routed as alerts.
            # T-3260: the alert filter's entry quote of every new option entry the cache holds no fresh quote for, read
            # here on the loop (the save runs in a thread and the quote reads are async), handed to the filter
            quote_reads = await self._alert_filter_reads(fresh, known, detected)
            created = len(await asyncio.to_thread(self.store.save_ideas, fresh + attached, None, screen, detected,
                                                  live_session=today, quote_reads=quote_reads))
            self._note_latency(self.store.last_save, detected)
            await asyncio.to_thread(self._record_outcomes, fresh, bars_for)
        return created

    async def _alert_filter_reads(self, fresh: list[Idea], known: set, detected: datetime) -> dict:
        """T-3260 (Muhurat 8 Nov: SIEMENS and UJJIVANSFB held 'quote could not be read' while market-data quoted both):
        an INTRADAY option's contract is chosen by rule with no quote read, so the filter's held quote was empty at the
        save. With the filter on, one waiting read (filter_facts.entry_quotes) of the new option entries' contracts the
        cache holds no fresh quote for; nothing when the filter is off, in a replay, or for a paper trial."""
        if self.store.mode == "REPLAY":
            return {}
        from ideas.alerts import alert_filter, filter_facts, service as alert_service
        from ideas.ideas import paper_trials
        if not (await asyncio.to_thread(alert_service.inbox_tiers) or {}).get("alert_filter"):
            return {}
        judged = [i for i in fresh if i.family not in paper_trials.FAMILIES]
        return await filter_facts.entry_quotes(judged, known, detected, alert_filter.QUOTE_MAX_AGE_S)

    def _stamp_market_now(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2689: stamp ideas/ideas/market_now on this pass's new entry events from the session's NIFTY 50 1-minute
        bars this process already holds (the fast pass reads NIFTY 50 every minute as an index target and as the loss
        filter's market index; no read of its own here, so a pass's Kite requests are unchanged). An unreadable config,
        or no NIFTY bar closed within market_now.max_bar_age_minutes of the entry's bar, makes the entry UNKNOWN: a card
        that says so and is never Ready (fails closed for Ready)."""
        from ideas.ideas import market_now
        try:
            cfg, unreadable = market_now.settings(params), None
        except (KeyError, TypeError, ValueError) as exc:
            cfg, unreadable = None, f"the market-now settings could not be read ({type(exc).__name__})"
        if cfg is None and unreadable is None:
            return
        start = shared.session.fetch_start(detected.astimezone(IST).date())
        bars = self.cache.bars(NIFTY_TARGET.token, "1m", start) if cfg is not None else []
        market_now.stamp(fresh, known, bars, cfg, unreadable)

    def _stamp_confirmation(self, fresh: list[Idea], known: set, detected: datetime, params: dict) -> None:
        """T-2642: stamp ideas/ideas/confirmation on this pass's new entry events from what this process already holds:
        the underlying's 5-minute bars (slow pass) and today's 1-minute bars (fast pass) in the bar cache, the previous
        session's levels already loaded (_prev), the contract's last live quote (liquidity), India VIX's stored daily
        closes (one read per call) and risk.yaml option_quality. No Kite request. An unreadable config/confirmation.yaml
        stamps every new entry as not checked: held (fails closed)."""
        from ideas.ideas import confirmation, direction_arbiter, options, vix_context
        try:
            cfg, why = confirmation.settings(), None
        except (OSError, KeyError, TypeError, ValueError) as exc:
            cfg, why = None, f"config/confirmation.yaml could not be read ({type(exc).__name__})"
        if cfg is None and why is None:
            return
        if not any(e.type in confirmation.ENTRY_EVENTS and e.event_id not in known for i in fresh for e in i.events):
            return
        tokens = dict((getattr(self, "_catalogue_memo", None) or (None, ({}, {})))[1][0])
        # T-3148: an index card is named by its F&O root (idea.symbol "NIFTY"), its bars and levels are held under the
        # target's spot name ("NIFTY 50"): every NIFTY card read no bars. index_root is the one alias owner.
        targets = _index_spots(params)
        spot_names = {root: t.symbol for root, t in targets.items()}
        tokens.update({t.symbol: t.token for t in targets.values()})
        try:
            vix = vix_context.vix_context(self.store.daily_bars(vix_context.DAILY_KEY), detected)
        except Exception as exc:  # noqa: BLE001 - VIX is one reading of the volatility group: no data, never a stop
            vix = {"state": "UNAVAILABLE", "reason": f"India VIX not read ({type(exc).__name__})"}
        limits = (risk_gate.load_config()[0].get("option_quality") or {}) if cfg is not None else {}
        rate = (params.get("options") or {}).get("risk_free_rate")
        try:
            age_limit = quote_max_age_seconds()
        except QuoteAgeNotConfigured:
            age_limit = None
        minutes = f"{cfg['bar_minutes']}m" if cfg is not None else "5m"

        def quote_of(idea: Idea) -> tuple[dict | None, str | None, float | None]:
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            if idea.kind != "OPTION" or not symbol:
                return None, None, None
            entry = liquidity.CACHE.get(liquidity._live_key(symbol))
            raw = entry[1] if entry and isinstance(entry[1], dict) else None
            if raw is None:
                return None, None, None
            try:
                age = (detected - datetime.fromisoformat(str(raw.get("timestamp")).replace("Z", "+00:00"))).total_seconds()
            except (TypeError, ValueError):
                return None, None, None
            if age_limit is None or age > age_limit:
                return None, "stale", max(age, 0.0)
            chain = liquidity.chain_from_contract_quote(raw, str((idea.contract or {}).get("underlying") or idea.symbol))
            return liquidity.build_quote(chain, idea.contract, limits, detected), "fresh", max(age, 0.0)

        def inputs_for(idea: Idea, event: IdeaEvent) -> confirmation.Inputs:
            day = event.at.astimezone(IST).date()
            spot = spot_names.get(index_root(idea.symbol), idea.symbol)
            token = tokens.get(spot)
            history = self.cache.bars(token, minutes, five_minute_start(day)) if token else []
            session = self.cache.bars(token, "1m", shared.session.fetch_start(day)) if token else []
            quote, state, age = quote_of(idea)
            return confirmation.Inputs(
                direction=direction_arbiter.direction(idea.kind, idea.side, idea.contract), at=event.at,
                bars=confirmation.merge_bars(history, session, event.at, cfg["bar_minutes"], cfg["history_bars"]),
                prev=self._prev.get((spot, day)), kind=idea.kind, contract=idea.contract, quote=quote,
                quote_state=state, quote_age_s=age, vix=vix, rate=rate if isinstance(rate, (int, float)) else None,
                sessions_to_expiry=options.sessions_to_expiry)
        confirmation.stamp(fresh, known, cfg, inputs_for, why)

    def _held_back(self, idea: Idea) -> dict | None:
        """T-3003: the first strike refusal of the session of a staged idea's side (state.strike_liquidity
        .first_refused, kept by note_first_refusals), so a late entry says why it was not offered on its bar."""
        if idea.family not in STAGED_FAMILIES or not isinstance(idea.contract, dict):
            return None
        key = f"{idea.contract.get('underlying')} {str(idea.contract.get('option_type') or '').upper()}"
        record = ((self.state.get("strike_liquidity") or {}).get("first_refused") or {}).get(key)
        if not isinstance(record, dict) or record.get("session") != idea.opened_session.isoformat():
            return None
        return record

    def _live_price(self, idea: Idea) -> float | None:
        """T-1339: the live price a 'missed' row quotes, read from what this process already holds (no request): an
        option contract's last live quote within the gate's age limit (liquidity), a stock's price from this slow
        pass's quote screen. None = no live quote."""
        if idea.kind == "OPTION":
            symbol = str((idea.contract or {}).get("tradingsymbol") or "").upper()
            quote = liquidity._last_live(symbol) if symbol else None
            leg = quote.get("leg") if isinstance(quote, dict) else None
            try:
                price = float((leg or {}).get("lastPrice"))
            except (TypeError, ValueError):
                return None
            return price if price > 0 else None
        return self._screen_prices.get(idea.symbol)

    def _note_latency(self, report: dict, detected: datetime) -> None:
        """Entry-event latency of the session (T-267 reference point, checked in code): ``seconds`` = detected_at -
        bar_time, and bar_time (= event.at) is already the trigger bar's CLOSE for every family: staged
        ``watch_at`` / ``posted_at`` / ``activated_at`` are ``bar.ts + 1 min`` (ideas/staged.py), equity / intraday
        option ``entry_at`` is ``bar.ts + bar length`` (ideas/simulate.py), exits use ``_bar_end`` (lifecycle.py).
        So ``p50_seconds`` / ``within_target_pct`` are FROM THE CLOSE, the point ``latency_target_s`` is defined from.
        ``*_from_bar_start_seconds`` (+ the bar length) are recorded too, for comparison with readings that took
        bar_time for a bar start."""
        today = detected.astimezone(IST).date()
        if self._latency_day != today:
            self._latencies, self._latency_day = [], today
        for x in report.get("latencies", []):
            if x["type"] in IDEA_ENTRY_EVENTS:
                x.setdefault("bar_minutes", bar_minutes(x.get("family"), x.get("kind")))
                x.setdefault("seconds_from_bar_start", round(x["seconds"] + 60 * x["bar_minutes"], 1))
                self._latencies.append(x)
        seconds = [x["seconds"] for x in self._latencies]
        from_start = [x["seconds_from_bar_start"] for x in self._latencies]
        target = self.tuning.latency_target_s
        view = self.state.setdefault("timeliness", {})
        view.update(reference={"seconds": "detected_at - bar_time; bar_time is the trigger bar's CLOSE",
                               "from_bar_start_seconds": "detected_at - the trigger bar's START (close - bar length)"},
                    p50_from_bar_start_seconds=percentile(from_start, 0.5),
                    p90_from_bar_start_seconds=percentile(from_start, 0.9))
        view.update(target_seconds=target, events=len(seconds), p50_seconds=percentile(seconds, 0.5),
                    p90_seconds=percentile(seconds, 0.9), max_seconds=max(seconds) if seconds else None,
                    within_target_pct=round(100 * sum(s <= target for s in seconds) / len(seconds), 1)
                    if seconds else None, last=self._latencies[-1] if self._latencies else None,
                    history_conflicts=view.get("history_conflicts", 0) + len(report.get("conflicts", [])),
                    frozen_terminal=view.get("frozen_terminal", 0) + report.get("terminal", 0))
        # T-568 (T-523 acceptance): the same reading per kind, so equity (15m) and option entries are told apart
        by_kind: dict[str, list[float]] = defaultdict(list)
        for x in self._latencies:
            by_kind[str(x.get("kind") or "UNKNOWN")].append(x["seconds"])
        view["by_kind"] = {kind: {"events": len(values), "p50_seconds": percentile(values, 0.5),
                                  "p90_seconds": percentile(values, 0.9), "max_seconds": max(values),
                                  "within_target_pct": round(100 * sum(s <= target for s in values) / len(values), 1)}
                           for kind, values in sorted(by_kind.items())}

    def _outcome_bars(self, idea_payload_: dict):
        contract = idea_payload_.get("contract") or {}
        token = contract.get("instrument_token")
        if token is None:
            return [], 1
        for interval, minutes in (("1m", 1), ("5m", 5)):
            bars = self.cache.bars(token, interval, datetime.min.replace(tzinfo=IST))
            if bars:
                return bars, minutes
        return [], 1

    def _record_outcomes(self, fresh: list[Idea], bars_for=None) -> None:
        """Outcome and entry-evidence rows for the ideas this pass touched, computed from what is STORED (a frozen or
        conflicting idea is measured as recorded, never as re-simulated)."""
        ids = sorted({i.idea_id for i in fresh if any(e.type in ("ACTIVATED", "NEW_IDEA") for e in i.events)})
        if not ids:
            return
        stored = self.store.ideas(limit=len(ids), idea_ids=ids, events="full")
        rows = []
        for idea in stored:
            events = [e for e in idea["events"]]
            entry = entry_event(events)
            if entry is None:
                continue
            bars, minutes = (bars_for or self._outcome_bars)(idea)
            outcome = compute_outcome(idea, events, bars, minutes)
            if outcome is None:
                continue
            evidence = (entry.get("detail") or {}).get("evidence") or {}
            detected, bar_time = entry.get("detected_at"), entry.get("bar_time") or entry["at"]
            latency = None
            if detected:
                latency = round((datetime.fromisoformat(detected) - datetime.fromisoformat(bar_time)).total_seconds(), 1)
            rows.append({**outcome, "session": idea.get("opened_session"), "family": idea.get("family"),
                         "symbol": idea.get("symbol"), "tradingsymbol": (idea.get("contract") or {}).get("tradingsymbol"),
                         "entry_detected_at": detected, "entry_latency_s": latency,
                         "risk_per_lot": evidence.get("risk_per_lot"), "reward_risk_t1": evidence.get("reward_risk_t1"),
                         "underlying_price": evidence.get("underlying_price"), "regime": evidence.get("regime"),
                         "rule_version": entry.get("rule_version"),   # T-828: the entry event's family rule version
                         "gates": {"risk_gate_at_entry": evidence.get("risk_gate_at_entry"),
                                   "backtest_gate": (entry.get("detail") or {}).get("backtest_gate")}})
        self.store.record_outcomes(rows)


    async def slow_pass(self, now: datetime | None = None) -> int:
        """Equity ideas (15m bars of watchlist / active symbols) and intraday option ideas (5m bars of F&O symbols
        with a daily bias). Same simulation as before, on cached incremental bars, in priority order within a
        time budget; symbols not reached this time go first next time."""
        now = now or self.clock()
        mode, open_ids = await self._pass_mode(now)
        if mode is None:
            return 0
        token = _EXITS_ONLY.set(open_ids)   # this pass only (reset below, never left on the caller's context)
        try:
            with stage_timing.scope() as stages:   # T-3013: this pass's stage seconds (pass_record line)
                return await self._slow_pass(now, mode, stages)
        finally:
            _EXITS_ONLY.reset(token)

    async def _slow_pass(self, now: datetime, mode: str, stages: dict | None = None) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        _PASS_LANE.set("slow")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the budget starts
        open_past = await asyncio.to_thread(self.store.open_ids_before, today)   # T-3013 (drop_settled_past)
        settled = _SETTLED_PAST.set((today, open_past))
        try:
            return await self._slow_pass_body(now, mode, scan, today, stages if stages is not None else {})
        finally:
            _SETTLED_PAST.reset(settled)

    async def _slow_pass_body(self, now: datetime, mode: str, scan: dict, today: date, stages: dict) -> int:
        history_before = self.history_calls["slow"]
        began = clk.monotonic()
        mark = stage_timing.clock()
        deadline = began + self.tuning.slow_budget_s
        # T-1249: the urgent equity sweep may not start requests in the option lane's reserved slice of the budget
        equity_deadline = began + self.tuning.slow_budget_s * (1.0 - self.tuning.option_budget_share)
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = self.params()
        self.option_bars = bar_source.option_bars_source(params)   # T-1552
        tokens, contracts = await self.catalogue()
        start = shared.session.fetch_start(today - timedelta(days=21))
        five_start = five_minute_start(today)
        active_ideas = await asyncio.to_thread(self.store.ideas, "ACTIVE", 5000, None, False, 0, "none")
        stage_timing.lap("setup_s", mark)
        active = {i["symbol"] for i in active_ideas}
        active_options = {i["symbol"] for i in active_ideas if i["kind"] == "OPTION"}
        # T-1340: the contracts of ACTIVE intraday option ideas (their exits are decided on these 5m premium bars) and
        # the underlyings whose such idea a fresh live quote showed at / through its stop (the fast pass's stop watch)
        held_contracts: dict[str, set[int]] = defaultdict(set)
        for item in active_ideas:
            token = (item.get("contract") or {}).get("instrument_token") if isinstance(item.get("contract"), dict) else None
            if item.get("family") in INTRADAY_OPTION_FAMILIES and token is not None:
                held_contracts[item["symbol"]].add(int(token))
        stop_first = {i["symbol"] for i in active_ideas
                      if i.get("family") in INTRADAY_OPTION_FAMILIES and i.get("idea_id") in self._stop_crossed}
        # T-1887: carried intraday option ideas opened before the 7-day window are followed from their own history
        carry = carry_starts(active_ideas, today, getattr(self.sessions, "schedule", None) or shared.session.load(),
                             five_start)
        seen = self._slow_seen
        # G7 #21: an exits-only pass visits the symbols of open ideas only (their exits); nothing else can be saved
        watch_set = ((set() if mode == "exits" else set(scan.get("watchlist") or [])) | active) & set(tokens)
        sectors = {s: m.get("industry", s) for s, m in (scan.get("members") or {}).items()}
        option_lane = first_lane = None
        try:
            # alert-flow audit 9 Oct 2026: symbols trading at / beyond a setup trigger go right after the active ones (live
            # 8 Oct: equity NEW_IDEA p50 2 h after its bar close, max 5.7 h, because the least recently seen symbol went
            # first in a budget-bound pass that the fast lane starves). Order only; every symbol is still visited.
            # T-568: ``quiet`` symbols provably cannot open an equity entry on the bar that just closed (no setup, every
            # setup already opened today, or the live price is short of every trigger by more than hot_atr ATR); they
            # are refreshed after the option sweep instead of ahead of the ones that can (live 9 Oct: 432 watchlist
            # symbols at 2 history requests/s did not fit the 150 s pass, so an entry waited for a later pass).
            # an ACTIVE equity idea needs every bar (its stop / target); a symbol held only through an option idea is
            # screened like any watchlist symbol (its equity entries come from the same setups)
            active_equity = {i["symbol"] for i in active_ideas if i["kind"] != "OPTION"} & watch_set
            mark = stage_timing.clock()
            triggered, quiet = await self._equity_triggered(today, sorted(watch_set - active_equity), params)
            stage_timing.lap("equity_screen_s", mark)
            # at / beyond the trigger first, then the nearest; then the least recently seen
            by_age = lambda s: (0 if s in active_equity else 1 if s in triggered else 2,  # noqa: E731
                                triggered.get(s, 0.0), seen.get(s, 0.0), s)
            watch = sorted(watch_set - quiet, key=by_age)
            background = sorted(watch_set & quiet, key=by_age)
            # T-267 / T-568: equity entries are saved (and stamped) chunk by chunk as their bars arrive, not after the
            # whole equity sweep (live 9 Oct: every entry stamped ~150 s after the pass started, at its budget end)
            # T-1312 (T-1304, live 22 Oct: intraday option entries 0 of 12 on time, p50 47 min): the option lane used
            # to start only after the WHOLE urgent equity sweep (up to 90 s in) and to save its ideas once, at its
            # end. Now only the few equity symbols that can enter on this bar (active, at / near a trigger) go first;
            # then the option lane runs beside the rest of the urgent sweep, both on the one shared limiter (same
            # request rate, same pass budget). The sweep still stops at ``equity_deadline`` so the option lane keeps
            # its reserved tail (T-1249).
            head = [s for s in watch if s in active_equity or s in triggered]   # a prefix of ``watch`` (by_age)
            option_began = clk.monotonic()
            mark = option_mark = stage_timing.clock()
            entries_due: set[str] = set()
            candidates = await self._option_candidates(today, tokens, contracts, active_options, stop_first,
                                                       entries_due)
            stage_timing.lap("option_candidates_s", mark)
            if mode == "exits":
                candidates = [c for c in candidates if c[0] in active_options]
            # T-2029 fix 2 (alert timeliness review 26 Oct, C1: intraday option exits 84-150 s after their 5-minute
            # close): the open intraday option ideas (their exits; stop-watch crossed first) and then the candidates
            # priced at / beyond their entry level (the pending entries) are served FIRST, before any equity symbol,
            # and every other caller, the fast pass included, yields the shared history queue to them for at most
            # ``first_yield_s`` (limiter.first). The rest of the lane runs beside the equity sweep as before (T-1312).
            due = [c for c in candidates if c[0] in held_contracts]
            due += [c for c in candidates if c[0] in entries_due and c[0] not in held_contracts]
            due_symbols = {c[0] for c in due}
            rest = [c for c in candidates if c[0] not in due_symbols]
            candidates = due + rest
            first_seconds: list[float] = []

            async def due_lane() -> tuple[int, list[bool], dict]:
                # the equity head below starts at once but its requests wait while this lane is due (the bound)
                with self.limiter.first(self.tuning.first_yield_s):
                    try:
                        return await self._option_lane(due, tokens, contracts, five_start, now, deadline, params,
                                                       sectors, held_contracts, carry)
                    finally:
                        first_seconds.append(clk.monotonic() - option_began)
            first_lane = asyncio.ensure_future(due_lane()) if due else None
            await asyncio.sleep(0)   # the first lane's first requests are queued before the equity head's
            mark = stage_timing.clock()
            created = await self._equity_sweep(head, tokens, start, now, equity_deadline, params, sectors) if head else 0
            option_lane = asyncio.ensure_future(
                self._option_lane(rest, tokens, contracts, five_start, now, deadline, params, sectors,
                                  held_contracts, carry))
            created += await self._equity_sweep(watch[len(head):], tokens, start, now, equity_deadline, params,
                                                sectors)
            stage_timing.lap("equity_urgent_wall_s", mark)
            option_created, done, rest_saved = await option_lane
            first_created, first_done, saved = (await first_lane if first_lane is not None
                                                else (0, [], {"entries": [], "late": []}))
            stage_timing.lap("option_lane_wall_s", option_mark)
        finally:
            for lane_task in (first_lane, option_lane):
                if lane_task is not None and not lane_task.done():
                    lane_task.cancel()
        created += first_created + option_created
        done = first_done + done
        saved = {key: saved[key] + rest_saved[key] for key in ("entries", "late")}
        lane = self._option_lane_summary(candidates, done, saved, clk.monotonic() - option_began)
        lane.update(first=len(due), first_seconds=round(first_seconds[0], 1) if first_seconds else None)
        # T-568: the quiet equity symbols last, within the same budget (still visited; they cannot enter now)
        mark = stage_timing.clock()
        created += await self._equity_sweep(background, tokens, start, now, deadline, params, sectors)
        stage_timing.lap("equity_quiet_wall_s", mark)
        mark = stage_timing.clock()
        own_open, own_events = await self._advance_own_levels(now, tokens, params, deadline)   # T-1491
        created += own_events
        stage_timing.lap("own_levels_s", mark)
        # T-3148: last of the pass's reads, so a day's two index series never delay an entry (the staged lane starts at
        # 09:45; the first slow pass ends well before)
        await self._warm_earlier_sessions([t.token for t in index_targets(params.get("staged"))[0]], today, deadline)
        mark = stage_timing.clock()
        await self._persist_bars(today)
        stage_timing.lap("persist_bars_s", mark)
        history = self.history_calls["slow"] - history_before
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            last_slow_pass_seconds=round(clk.monotonic() - began, 1),
            slow_symbols=len(watch) + len(background) + len(candidates),
            slow_equity_urgent=len(watch), slow_equity_quiet=len(background), slow_equity_triggered=len(triggered),
            slow_option_lane=lane, slow_history_calls=history, own_levels_open=own_open)
        _log.info("idea_slow_pass seconds=%.1f equity_urgent=%d equity_quiet=%d option_candidates=%d option_reached=%d"
                  " option_skipped=%d option_entries=%d option_late=%d option_max_entry_delay_s=%s history_calls=%d",
                  clk.monotonic() - began, len(watch), len(background), lane["candidates"], lane["reached"],
                  lane["skipped"], lane["entries"], lane["late"], lane["max_entry_delay_s"], history)
        await self._record_pass("slow", now, today, clk.monotonic() - began, stages,
                                {"mode": mode, "equity_urgent": len(watch), "equity_quiet": len(background),
                                 "option_candidates": lane["candidates"], "option_reached": lane["reached"],
                                 "option_first": len(due), "history_calls": history, "created": created,
                                 "open_past_ideas": len(_SETTLED_PAST.get()[1]), "own_levels_open": own_open})
        return created

    async def _advance_own_levels(self, now: datetime, tokens: dict[str, int], params: dict,
                                  deadline: float) -> tuple[int, int]:
        """T-1491: the open ideas that keep to their own stored levels (IdeaStore.own_levels_open, bounded), on the bars
        closed since their last stored event; an idea with a new event is saved. Not through ``_commit``: the budget and
        the duplicate rule decide new entries and would re-decide a stored idea's ``notify``; its stored routing stands.
        A series that cannot be read this pass (failed, or the budget is over) waits for the next pass, never skipping a
        bar. Returns (how many are open, how many alerts the save created). T-3221: every open stock idea of an earlier
        session walks here too (IdeaStore.own_levels_open ``before``), so each ends by its own stop, target or time limit."""
        rows = await asyncio.to_thread(self.store.own_levels_open, before=now.astimezone(IST).date())
        spots = _index_spots(params)
        plans: list[tuple[Idea, int, int, int | None, datetime]] = []
        for row in rows:
            try:
                idea = idea_from_stored(row)
                start = shared.session.fetch_start(idea.events[-1].at.astimezone(IST).date())
                # T-3160: an index card is named by its root ("NIFTY"), the catalogue holds no index: no spot series
                target = spots.get(index_root(idea.symbol))
                held = target.token if target else tokens.get(idea.symbol)
                token = held if idea.kind != "OPTION" else int(idea.contract["instrument_token"])
            except (IndexError, KeyError, TypeError, ValueError):
                continue   # an unreadable record or an unknown session: nothing is decided on a guess
            if token is not None:
                plans.append((idea, bar_minutes(idea.family, idea.kind), token, held, start))
        if not plans:
            return len(rows), 0
        interval = {5: "5m", 15: "15m"}
        requests = [(token, interval[minutes], start) for _, minutes, token, _, start in plans]
        ok = await self._prefetch(requests, now, False, deadline)
        spot_reads = [(held, "5m", start) for idea, _, _, held, start in plans if idea.kind == "OPTION" and held is not None]
        if spot_reads:
            await self._prefetch(spot_reads, now, False, deadline)   # the invalidation exit reads them when present
        daily = await asyncio.to_thread(self._daily_many, sorted({p[0].symbol for p in plans if p[0].kind != "OPTION"}))
        moved: list[Idea] = []
        for (idea, minutes, token, held, start), good in zip(plans, ok):
            if not good:
                continue
            option = idea.kind == "OPTION"
            contexts = () if option else daily_contexts(
                idea.symbol, daily.get(idea.symbol) or [], lookback=params["equity"]["breakout"]["lookback_sessions"])
            spot = self.cache.bars(held, "5m", start) if option and held is not None else None
            try:
                if own_levels.advance(idea, self.cache.bars(token, interval[minutes], start), minutes, now, params,
                                      contexts, spot):
                    moved.append(idea)
            except (KeyError, TypeError, ValueError) as exc:   # one bad record never stops the pass; nothing is saved
                _log.warning("idea_own_levels_failed idea_id=%s symbol=%s error=%s", idea.idea_id, idea.symbol,
                             type(exc).__name__)
        if not moved:
            return len(rows), 0
        async with self.save_lock:
            created = await asyncio.to_thread(self.store.save_ideas, moved, None, None, now,
                                              live_session=now.astimezone(IST).date(),
                                              own_levels=frozenset(i.idea_id for i in moved))
            self._note_latency(self.store.last_save, now)
            await asyncio.to_thread(self._record_outcomes, moved, None)
        return len(rows), len(created)

    async def _record_pass(self, lane: str, now: datetime, today: date, seconds: float, stages: dict,
                           counts: dict) -> None:
        """T-3013 / T-2943: this pass's line in pass-timings/<session>.jsonl (pass_record): wall seconds, the stage
        seconds and counts, and the heap gauge. Measurement only; never fails the pass. T-2943: first the free memory
        glibc holds goes back to the system (shared.memory_trim), and the line says how much that was."""
        trimmed = await asyncio.to_thread(memory_trim.trim)
        if self.pass_log_dir is None:
            return
        try:
            heap = {**pass_record.heap_gauge(self), **trimmed}
        except Exception as exc:  # noqa: BLE001 - measurement never fails a pass
            heap = {"error": type(exc).__name__}
        row = {"at": now.isoformat(), "lane": lane, "seconds": round(seconds, 2),
               "stages": {k: round(v, 3) for k, v in stages.items()}, "counts": counts, "heap": heap}
        await asyncio.to_thread(pass_record.safe_append, self.pass_log_dir, today, row)

    async def _option_candidates(self, today: date, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                                 active_options: set[str],
                                 stop_first: set[str] | frozenset[str] = frozenset(),
                                 entries_due: set[str] | None = None) -> list[tuple[str, list[Bar]]]:
        """(symbol, daily bars) of the intraday option lane, in processing order. Who is a candidate is unchanged
        (an active option idea, or no ban block and a daily bias). T-1312 order: the active ones; then the ones the
        slow pass's equity quote screen (T-3007: else the fast pass's last batch quote, ``_lane_prices``) prices at /
        within ``hot_atr`` ATR of their bias-side prior-day level, nearest first (no extra quote call); then the rest least recently reached first (a candidate not reached last pass,
        failed or past the deadline, keeps its old stamp and so leads the next pass); last the ones that already
        opened their intraday idea today, which cannot make another entry this session (one idea per symbol, side and
        session, simulate.stable_id) and are re-simulated only for the record. Order only: every candidate is still
        visited within the budget. T-1340: an active one in ``stop_first`` (its live quote crossed the stop) leads."""
        ban = await asyncio.to_thread(self._ban_today, today)   # T-564: ban_list reads off the loop
        indices = ban_gate.index_underlyings()
        option_daily = await asyncio.to_thread(self._daily_many, [s for s in contracts if s in tokens])   # T-564
        today_iso = today.isoformat()
        stored = await asyncio.to_thread(self.store.ideas, None, 5000, today_iso, False, 0, "none")
        opened = {i["symbol"] for i in stored if i.get("family") in INTRADAY_OPTION_FAMILIES
                  and i.get("opened_session") == today_iso and i.get("status") != WITHDRAWN}
        candidates, near = [], {}
        prices = self._lane_prices()
        for symbol in contracts:
            daily = option_daily.get(symbol)
            if symbol not in tokens or not daily:
                continue
            if symbol not in active_options and ban_gate.new_entry_block(ban, symbol, indices):
                continue  # F&O ban, or ban list not loaded (fail closed): no new stock-option ideas; active ones are monitored
            prev = daily_contexts(symbol, daily)[-1]
            side = option_bias(prev)
            if symbol not in active_options and side is None:
                continue
            candidates.append((symbol, daily))
            distance = bias_level_distance(side, prev, prices.get(symbol))
            if distance is not None and distance <= self.tuning.hot_atr:
                near[symbol] = distance
        seen = self._slow_seen
        candidates.sort(key=lambda item: (-1 if item[0] in active_options and item[0] in stop_first else
                                          0 if item[0] in active_options else 3 if item[0] in opened
                                          else 1 if item[0] in near else 2, near.get(item[0], 0.0),
                                          seen.get(item[0] + ":opt", 0.0), item[0]))
        if entries_due is not None:   # T-2029 fix 2: priced AT / beyond their entry level and can still enter today
            entries_due.update(s for s, d in near.items() if d <= 0.0 and s not in opened)
        return candidates

    def _lane_prices(self) -> dict[str, float]:
        """T-3007 (live 5 Nov: PHOENIXLTD, PIDILITIND, AMBER, CAMS intraday breakouts 12-61 min late): the price each
        option candidate is ordered on. The slow pass's equity screen quotes the equity watchlist only, so an F&O
        underlying outside it had no price and, even after its breakout, waited for the least recently seen rotation
        of a budget-bound lane. Now the fast pass's batch quote row of that underlying (read each minute for every F&O
        underlying, no extra Kite call) fills the gap while at most FAST_QUOTE_MAX_AGE_S old; the slow screen's own
        price (read this pass) wins. Order only: the signal is still decided on closed bars."""
        prices: dict[str, float] = {}
        if clk.monotonic() - self._screen_quotes_at <= FAST_QUOTE_MAX_AGE_S:
            prices = {s: row["last_price"] for s, row in self._screen_quotes.items() if row.get("last_price")}
        prices.update(self._screen_prices)
        return prices

    async def _option_lane(self, candidates: list[tuple[str, list[Bar]]], tokens: dict[str, int],
                           contracts: dict[str, list[Contract]], five_start: datetime, now: datetime, deadline: float,
                           params: dict, sectors: dict[str, str],
                           held_contracts: dict[str, set[int]] | None = None,
                           carry: dict | None = None) -> tuple[int, list[bool], dict]:
        """T-1312: the intraday option lane of one slow pass. Underlyings' 5-minute bars are fetched in chunks of
        ``OPTION_LANE_CHUNK`` (the next chunk's requests already under way while one is simulated), and each
        symbol's ideas are saved the moment they are simulated, so an entry is stamped seconds after its bars
        arrive instead of when the whole lane ends. Same simulation, same requests through the shared limiter and
        bar cache. Returns (created, reached per candidate, what the saves recorded for the pass summary)."""
        done = [False] * len(candidates)
        saved = {"entries": [], "late": []}
        created = 0
        chunks = [list(range(i, min(i + OPTION_LANE_CHUNK, len(candidates))))
                  for i in range(0, len(candidates), OPTION_LANE_CHUNK)]
        if not chunks:
            return 0, done, saved

        carry = carry or {}

        def start_of(symbol: str) -> datetime:   # T-1887: a carried idea's symbol reads from its opening window
            return carry[symbol][0] if symbol in carry else five_start

        def fetch(chunk: list[int]):
            # T-1429: the chunk's held contracts (ACTIVE intraday ideas) are topped up together with its underlyings,
            # so their limiter waits overlap (the same requests; _simulate_option_symbol then finds them current)
            # instead of queueing one symbol after another behind the staged lane's urgent hold. The first
            # len(chunk) answers are the underlyings' (who counts as reached is unchanged).
            held = [(token, "5m", start_of(candidates[i][0])) for i in chunk for token in sorted(
                set((held_contracts or {}).get(candidates[i][0], ()))
                & {c.instrument_token for c in contracts[candidates[i][0]]})]
            return asyncio.ensure_future(self._prefetch(
                [(tokens[candidates[i][0]], "5m", start_of(candidates[i][0])) for i in chunk] + held, now, False,
                deadline))
        pending = fetch(chunks[0])
        try:
            for index, chunk in enumerate(chunks):
                ok = await pending
                pending = None
                if index + 1 < len(chunks) and clk.monotonic() <= deadline:
                    pending = fetch(chunks[index + 1])
                for position, good in zip(chunk, ok):
                    if not good:
                        continue
                    done[position] = True
                    symbol, daily = candidates[position]
                    self._slow_seen[symbol + ":opt"] = clk.monotonic()
                    ideas = await self._simulate_option_symbol(symbol, daily, tokens, contracts, five_start, now,
                                                               deadline, params, (held_contracts or {}).get(symbol),
                                                               carry.get(symbol))
                    if not ideas:
                        continue
                    created += await self._commit(ideas, [], now, params, sectors, None)
                    # read before the next await: the save lock is released and nothing else ran in between
                    ids = {i.idea_id for i in ideas}
                    saved["entries"] += [x["seconds"] for x in self.store.last_save.get("latencies", [])
                                         if x.get("idea_id") in ids and x.get("type") in IDEA_ENTRY_EVENTS]
                    saved["late"] += [x for x in self.last_late if x.get("kind") == "OPTION"]
                if pending is None:
                    break      # past the deadline: the rest are not reached and lead the next pass
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
        return created, done, saved

    async def _simulate_option_symbol(self, symbol: str, daily: list[Bar], tokens: dict[str, int],
                                      contracts: dict[str, list[Contract]], five_start: datetime, now: datetime,
                                      deadline: float, params: dict, held: set[int] | None = None,
                                      carried: tuple[datetime, date, frozenset[str]] | None = None) -> list[Idea]:
        """The intraday option ideas of one underlying whose 5-minute bars are cached (unchanged simulation; a
        chosen contract without bars is fetched once more, at most three rounds).
        T-1340 (live 22 Oct MAXHEALTH STOP_HIT on the 12:50 bar seen at 13:47): a contract's premium series used to be
        fetched only while missing from the cache, so a cached series never grew and an exit was seen only after a
        restart emptied the cache (since 757c1735, 5 Oct). The ``held`` contracts (ACTIVE intraday option ideas of this
        underlying) are now topped up first on every pass: the cache asks only for bars closed since its last one,
        through the shared limiter.
        T-1887: ``carried`` (carry_starts: series start, oldest opening session, idea ids) = ACTIVE ideas of this
        underlying opened before the standard window. The series then starts at their own opening window and every
        session since the oldest is re-simulated in a second run, so their stop / target / exit is still seen. Only
        those ideas are taken from it: the standard run (its own 7-day series, unchanged) decides everything else."""
        by_symbol = {c.tradingsymbol: c for c in contracts[symbol]}
        known = {c.instrument_token for c in contracts[symbol]}
        topped = sorted(t for t in (held or ()) if t in known)
        if topped:
            await self._prefetch([(token, "5m", carried[0] if carried else five_start) for token in topped], now,
                                 False, deadline)
        five = self.cache.bars(tokens[symbol], "5m", five_start)
        sessions = sorted({b.session for b in five})[-OPTION_LANE_SESSIONS:]
        today = now.astimezone(IST).date()
        ideas: list[Idea] = []
        topped_up: set[int] = set()
        for _ in range(3):
            notes = []
            option_bars = {}
            for c in contracts[symbol]:
                held = self.cache.bars(c.instrument_token, "5m", five_start)
                if held:
                    option_bars[c.instrument_token] = held
            mark = stage_timing.clock()
            ideas = simulate_options(symbol, daily, five, sessions, contracts[symbol], option_bars, params, notes)
            stage_timing.lap("simulate_options_s", mark)
            missing = {by_symbol[n.detail].instrument_token for n in notes
                       if n.code == "OPTION_HISTORY_MISSING" and n.detail in by_symbol} - set(option_bars)
            # T-1429: a contract cached by an earlier pass (an older session's signal chose it) whose premium is now
            # behind TODAY's signal (STALE_OPTION_PREMIUM) gets its bars closed since then, once per call. Only a cold
            # cache after a restart used to refresh it, so with the warm start such an entry would wait all day. An
            # older session's stale premium is final data (its bars cannot change) and is never asked again.
            behind = {by_symbol[n.detail].instrument_token for n in notes
                      if n.code == "STALE_OPTION_PREMIUM" and n.session == today and n.detail in by_symbol} - topped_up
            if not missing and not behind:
                break
            topped_up |= behind
            await self._prefetch([(token, "5m", five_start) for token in sorted(missing | behind)], now, False,
                                 deadline)
            if not behind and not any(self.cache.bars(token, "5m", five_start) for token in missing):
                break   # nothing came back (failed or deadline): do not loop on the same gap
        if carried is not None:
            ideas += self._carried_option_ideas(symbol, daily, tokens, contracts, params, carried,
                                                {i.idea_id for i in ideas})
        return ideas

    def _carried_option_ideas(self, symbol: str, daily: list[Bar], tokens: dict[str, int],
                              contracts: dict[str, list[Contract]], params: dict,
                              carried: tuple[datetime, date, frozenset[str]], have: set[str]) -> list[Idea]:
        """T-1887: the carried ACTIVE ideas (``carried[2]``) re-derived from their own opening window (``carried[0]``,
        the same 7-day series their opening pass used) through every session since ``carried[1]``. Cached bars only."""
        start, oldest, ids = carried
        five = self.cache.bars(tokens[symbol], "5m", start)
        sessions = sorted({b.session for b in five if b.session >= oldest})
        option_bars = {c.instrument_token: bars for c in contracts[symbol]
                       if (bars := self.cache.bars(c.instrument_token, "5m", start))}
        return [i for i in simulate_options(symbol, daily, five, sessions, contracts[symbol], option_bars, params, [])
                if i.idea_id in ids and i.idea_id not in have]

    def _option_lane_summary(self, candidates: list, done: list[bool], saved: dict, seconds: float) -> dict:
        """T-1249: what the option lane of one slow pass reached, and how old its new entries were when saved (bar
        CLOSE -> detected_at, the T-267 reading). ``skipped`` underlyings were not fetched within the budget and go
        first next pass (least recently seen); ``late`` entries were saved labelled LATE. T-1312: ``saved`` collects
        the per-symbol saves of the lane."""
        reached = sum(1 for ok in done if ok)
        delays, late = saved["entries"], saved["late"]
        return {"candidates": len(candidates), "reached": reached, "skipped": len(candidates) - reached,
                "seconds": round(seconds, 1), "entries": len(delays), "late": len(late),
                "p50_entry_delay_s": percentile(delays, 0.5), "max_entry_delay_s": max(delays) if delays else None,
                "late_entries": [{k: x[k] for k in ("symbol", "type", "bar_time", "seconds")} for x in late]}

    async def _equity_sweep(self, symbols: list[str], tokens: dict[str, int], start: datetime, now: datetime,
                            deadline: float, params: dict, sectors: dict[str, str]) -> int:
        """T-568: 15-minute bars of ``symbols`` (in this order) and their equity simulation, committed every
        ``EQUITY_COMMIT_CHUNK`` symbols so an entry is stamped seconds after its bars arrive. The next chunk's
        requests are already under way while a chunk is simulated and saved; the shared limiter still spaces every
        request, so this changes when entries are saved, never how many requests are made or how fast."""
        if not symbols:
            return 0
        chunks = [symbols[i:i + EQUITY_COMMIT_CHUNK] for i in range(0, len(symbols), EQUITY_COMMIT_CHUNK)]

        def fetch(chunk: list[str]):
            return asyncio.ensure_future(self._prefetch([(tokens[s], "15m", start) for s in chunk], now, False,
                                                        deadline))
        created, pending = 0, fetch(chunks[0])
        try:
            for index, chunk in enumerate(chunks):
                done = await pending
                pending = fetch(chunks[index + 1]) if index + 1 < len(chunks) else None
                ready = [s for s, ok in zip(chunk, done) if ok]
                if not ready:
                    continue
                daily_of = await asyncio.to_thread(self._daily_many, ready)   # T-564
                collected: list[Idea] = []
                for symbol in ready:
                    self._slow_seen[symbol] = clk.monotonic()
                    intraday = self.cache.bars(tokens[symbol], "15m", start)
                    sessions = sorted({b.session for b in intraday})[-15:]
                    mark = stage_timing.clock()
                    collected += simulate_equity(symbol, daily_of[symbol], intraday, 15, sessions, params)
                    stage_timing.lap("simulate_equity_s", mark)
                created += await self._commit(collected, [], now, params, sectors, None)
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
        return created

    async def fast_pass(self, now: datetime | None = None) -> int:
        """Staged option ideas (watchlist -> idea -> activation -> targets / stop) on today's closed 1-minute bars.
        This is the entry-trigger path. T-267: two lanes. The ARMED lane (NIFTY 50 and every underlying with a
        staged idea at APPROACHING / WATCH / PENDING, then ACTIVE) runs first with the limiter held, and each of its
        chunks (as in the screen lane) is saved as soon as it is simulated, so an entry is stamped (``detected_at``) when it is seen, not when
        the whole pass ends. The SCREEN lane (other symbols the quote screen shows near / beyond the level, plus the
        cold safety net) follows at normal priority and stops at the next bar close, so the next minute's armed lane
        is never delayed. Within a lane the least recently checked symbol goes first, so no symbol is starved.
        ``now`` given (tests, manual runs) freezes the clock for the whole pass; the worker passes none and every
        chunk then decides on the bars closed by the clock at that chunk (closed bars only, never a forming one)."""
        frozen = now is not None
        now = now or self.clock()
        mode, open_ids = await self._pass_mode(now)
        if mode is None:
            return 0
        token = _EXITS_ONLY.set(open_ids)   # this pass only (reset below)
        try:
            return await self._fast_pass(now, frozen)
        finally:
            _EXITS_ONLY.reset(token)

    async def _fast_pass(self, now: datetime, frozen: bool) -> int:
        scan = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
        if not scan:
            return 0
        _PASS_LANE.set("fast")
        today = now.astimezone(IST).date()
        await self._day_ready(today)          # T-1429: a restart's one-off warm start, before the pass clock starts
        history_before = self.history_calls["fast"]
        began = clk.monotonic()
        await runtime_switches.refresh()   # T-2430: the owner's live switches, read every pass (no restart)
        params = self.params()
        self.option_bars = bar_source.option_bars_source(params)   # T-1552
        tokens, contracts = await self.catalogue()
        await self._renew_stream_leases(today, params)            # T-1552 / T-1553: before the pass reads them
        await self._lease_scan_stocks(today, params, tokens, contracts, scan)   # T-3195: the morning scan's new stocks
        sectors = {s: m.get("industry", s) for s, m in (scan.get("members") or {}).items()}
        created = 0

        async def commit(fresh: list[Idea], at: datetime) -> None:
            nonlocal created
            created += await self._commit([], fresh, at, params, sectors, None)

        self.state["card_errors"] = {}   # P3: this pass's card failures only
        await self.staged_pass(now, tokens, contracts, scan, commit=commit, clock=None if frozen else self.clock)
        await self._persist_bars(today)
        self.state["last_intraday_pass"] = now.isoformat()
        self.state.setdefault("timeliness", {}).update(
            fast_history_calls=self.history_calls["fast"] - history_before,
            last_fast_pass_seconds=round(clk.monotonic() - began, 1), requests_granted=self.limiter.granted,
            cache=self.cache.stats(),
            bar_source=self.engine_bars.report() if self.engine_bars is not None else None,   # T-1176
            option_bars_source=self.option_bars, stream_leases=dict(self.stream_leases.counters))   # T-1552
        view = self.state["timeliness"]
        # T-2007: one line per fast pass with its stage timings, so a late first sight is explained from the log after
        # a restart (the in-memory timeliness block resets; the slow pass already logs idea_slow_pass)
        _log.info("idea_fast_pass seconds=%.1f armed=%d armed_seconds=%s screen=%s screen_skipped=%s"
                  " screen_oldest_wait_s=%s checked=%s skipped=%s history_calls=%d no_liquid_strike=%s"
                  " strike_quote_pending=%s option_series=%s history_reads_per_cycle=%s"
                  " scanner_listed=%s scanner_checked=%s scanner_oldest_wait_s=%s second_look=%s"
                  " second_look_resolved=%s",
                  view["last_fast_pass_seconds"], view.get("fast_armed", 0), view.get("armed_lane_seconds"),
                  view.get("fast_screen"), view.get("fast_screen_skipped"), view.get("screen_oldest_wait_s"),
                  view.get("fast_checked"), view.get("fast_skipped"), view["fast_history_calls"],
                  view.get("no_liquid_strike"), view.get("strike_quote_pending"), view.get("fast_option_series"),
                  view.get("history_reads_per_cycle"), view.get("scanner_listed"), view.get("scanner_checked"),
                  view.get("scanner_oldest_wait_s"), view.get("strike_second_look"),
                  view.get("strike_second_look_resolved"))
        await self._record_pass("fast", now, today, view["last_fast_pass_seconds"], {},
                                {"armed": view.get("fast_armed", 0), "screen": view.get("fast_screen"),
                                 "history_calls": view["fast_history_calls"], "created": created})
        return created

    async def _renew_stream_leases(self, today: date, params: dict) -> None:
        """T-1552 / T-1553: lease the option contracts of open positions and active / waiting option ideas into the
        engine's stream (bars + tick tape). Not in a sandbox run (its bars are recorded), not with the engine's bars
        switched off (ORCHESTRATOR_ENGINE_BARS=false: an engine incident, unit tests); never fails the pass."""
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            # T-1148: every open status (picks.OPEN_STATUSES), so a carried idea past its first target stays leased
            active = [row for status in OPEN_STATUSES
                      for row in await asyncio.to_thread(self.store.ideas, status, 5000, None, False, 0, "none")]
            waiting = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
            links = await asyncio.to_thread(self.store.links, ("ENTERED",))
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_lease_targets_failed error=%s", type(exc).__name__)
            return
        try:   # T-1314 / T-2112: the option cards the Desk shows today (pending and held queue rows), newest first
            from ideas.ideas.monitor import held_floor
            from ideas.inbox import HELD_BACKTEST
            cards = await asyncio.to_thread(self.store.inbox.select, statuses=["PENDING_APPROVAL", HELD_BACKTEST],
                                            categories=["OPTION_IDEA"], oldest_first=False, limit=5000,
                                            not_before=held_floor(today))
        except Exception as exc:  # noqa: BLE001 - the ideas' own leases still go out
            _log.warning("stream_lease_cards_failed error=%s", type(exc).__name__)
            cards = []
        targets = lease_targets(active, waiting, links, ENTRY_PENDING_STATUSES, desk_cards=cards)
        if targets["D"] or targets["C"]:
            await self.stream_leases.renew(self.manager.client, targets)

    def _evening_list(self, today: date) -> set[str]:
        """T-3195: the stream-only stocks the collector took at start, read once a day. A missing or stale list only means more
        names asked for once: the engine answers UNIVERSE and they are not asked for again."""
        memo = getattr(self, "_evening_list_memo", None)
        if memo is None or memo[0] != today:
            from shared.contracts import evening_stream_list
            memo = (today, {n.upper() for n in evening_stream_list.names_for(evening_stream_list.data_dir(), today)[0]})
            self._evening_list_memo = memo
        return memo[1]

    async def _lease_scan_stocks(self, today: date, params: dict, tokens: dict[str, int], contracts: dict, scan: dict) -> None:
        """T-3195: a stock the settled morning scan added goes on the stream today, through a lease (StreamLeases.lease_stocks).
        Same conditions as the option leases; never fails the pass."""
        if (not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        try:
            on_stream = await asyncio.to_thread(self._evening_list, today)
            wanted = scan_stock_targets(scan.get("watchlist"), tokens, on_stream | {s.upper() for s in contracts})   # F&O: always on
            await self.stream_leases.lease_stocks(self.manager.client, wanted, today)
        except Exception as exc:  # noqa: BLE001 - leasing is an optimisation
            _log.warning("stream_stock_lease_failed error=%s", type(exc).__name__)
        self.engine_bars.leased_stocks = set(self.stream_leases.stock_tokens)

    async def _lease_picks(self, picks: dict[int, str], params: dict) -> None:
        """T-2430: the fast pass's picked contracts go on the stream (StreamLeases.lease_picks) before the pass reads
        their 1-minute bars, only with ideas.option_bars_lease_picks on (default off: no pick lease) and at most
        ideas.option_bars_pick_lease_max held, while ideas.option_bars_source is measure or stream (kite_history:
        nothing leased), with leasing on, a live engine and outside a sandbox run. Never fails the pass."""
        limit = pick_lease_max(params)
        if (not picks or limit <= 0 or getattr(self, "option_bars", bar_source.KITE_HISTORY) == bar_source.KITE_HISTORY
                or not stream_leases_enabled(params) or ports.bars() is not None or self.engine_bars is None
                or self.manager.client is None):
            return
        await self.stream_leases.lease_picks(self.manager.client, picks, limit)

    def _equity_setup_levels(self, symbol: str, today: date) -> list[tuple] | None:
        """(side, trigger, ATR, family) of the equity setups the previous session defined for ``symbol`` (the same
        find_setups on the same prior context simulate_equity uses; cached for the day). [] = no setup, so no equity
        entry is possible today; None (T-568) = could not be decided, which never counts as "no setup"."""
        if symbol not in self._equity_triggers:
            levels: list[tuple] | None = []
            try:
                daily = self.store.daily_bars(symbol)
                prior = [c for c in daily_contexts(symbol, daily) if c.session < today] if daily else []
                if prior:
                    setups = find_setups(prior[-1], self.params())
                    if setups and not prior[-1].atr:
                        levels = None
                    else:
                        levels = [(s.side, s.trigger, prior[-1].atr, s.family) for s in setups]
            except Exception:  # noqa: BLE001 - unknown, never "no setup"
                levels = None
            self._equity_triggers[symbol] = levels
        return self._equity_triggers[symbol]

    async def _equity_triggered(self, today: date, symbols: list[str],
                                params: dict) -> tuple[dict[str, float], set[str]]:
        """({triggered symbol: ATR short of its nearest open trigger, 0 = at / beyond}, quiet) among watchlist
        ``symbols``. Alert-flow audit 9 Oct 2026: ``triggered`` = the live price
        is at / beyond a setup trigger or within ``hot_atr`` ATR of it (one batch quote per slow pass, at most 450
        instruments per request; Kite /quote allows 500, https://kite.trade/docs/connect/v3/market-quotes/ read 10 Oct
        2026). T-568: ``quiet`` = no equity entry can be made on the bar that just closed: no setup today, every
        setup already opened today (one idea per setup and session), or a known price short of every open trigger by
        more than ``hot_atr`` ATR (an entry needs the trigger bar's CLOSE beyond the trigger, ideas/equity.py
        find_trigger, and the quote is read ``bar_settle_s`` after that close). Work order only: no level, trigger or
        threshold changes. A symbol without a quote or with undecidable setups is never quiet; an unavailable quote,
        or the quote screen switched off (IDEAS_QUOTE_SCREEN), gives two empty sets: the old order exactly."""
        self._screen_prices = {}
        if not self.tuning.quote_screen or not symbols:
            return {}, set()
        prices: dict[str, float] = {}
        port = ports.quotes()   # T-1389: a sandbox run's recorded screen; None = the live Kite batch quote
        try:
            key, access = (None, None) if port is not None else self.manager.zerodha_credentials()
            for start in range(0, len(symbols), 450):
                names = [f"NSE:{s}" for s in symbols[start:start + 450]]
                rows = await (port.batch_quotes(names) if port is not None else fetch_zerodha_batch_quotes(
                    self.manager.client, self.settings.zerodha_api_base_url, key, access, names))
                prices.update({r["symbol"]: r["last_price"] for r in rows if r.get("last_price")})
        except Exception as exc:  # noqa: BLE001 - ordering aid only
            _log.warning("idea_equity_quote_screen_failed error=%s", type(exc).__name__)
            return {}, set()
        if not prices:
            return {}, set()
        self._screen_prices = prices   # T-1312: the option lane orders its candidates by the same quote (no new call)
        today_iso = today.isoformat()
        stored = await asyncio.to_thread(self.store.ideas, None, 5000, today_iso, False, 0, "none")
        opened: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for item in stored:
            if item.get("kind") == "EQUITY" and item.get("opened_session") == today_iso and item.get("status") != WITHDRAWN:
                opened[item["symbol"]].add((item.get("side"), item.get("family")))
        # daily indicator work for a few hundred symbols (first pass of the day, then cached): off the event loop
        levels = await asyncio.to_thread(lambda: {s: self._equity_setup_levels(s, today) for s in symbols})
        short = equity_shortfall({s: v for s, v in levels.items() if v and s in prices}, prices, opened)
        triggered = {s: max(0.0, d) for s, d in short.items() if d <= self.tuning.hot_atr}
        quiet = set()
        for symbol, rows in levels.items():
            if rows is None or symbol in triggered:
                continue
            open_rows = [r for r in rows if len(r) < 4 or (r[0], r[3]) not in opened.get(symbol, ())]
            if not open_rows or symbol in short:     # no open setup, or priced and short of every open trigger
                quiet.add(symbol)
        return triggered, quiet

    async def _hot_symbols(self, today: date, targets: list[tuple[str, int, str]],
                           quotes: dict[str, str] | None = None) -> dict[str, float | None]:
        """{symbol: distance in ATR to the nearest trigger level (0 = beyond it)}; None when unknown. One batch
        quote for the whole universe. An unavailable quote makes every symbol hot (the old behaviour, within budget).
        ``quotes`` (T-591): Kite quote names of symbols that are not NSE cash names (e.g. BANKNIFTY -> NSE:NIFTY BANK)."""
        distances: dict[str, float | None] = {}
        prices = None
        self._screen_quotes = {}
        if self.tuning.quote_screen:
            port = ports.quotes()   # T-1389: a sandbox run's recorded screen; None = the live Kite batch quote
            key, access = (None, None) if port is not None else self.manager.zerodha_credentials()
            names = {s: (quotes or {}).get(s) or f"NSE:{s}" for s, _, _ in targets}
            try:
                rows = await (port.batch_quotes(list(names.values())) if port is not None else fetch_zerodha_batch_quotes(
                    self.manager.client, self.settings.zerodha_api_base_url, key, access, list(names.values())))
                by_name = {r["symbol"]: r for r in rows if r.get("last_price")}
                quoted = {n: r["last_price"] for n, r in by_name.items()}
                prices = {s: quoted[n.split(":", 1)[-1]] for s, n in names.items()
                          if n.split(":", 1)[-1] in quoted} or None
                # T-2686: the scanner shortlist ranks on these same rows (no second quote read)
                self._screen_quotes = {s: by_name[n.split(":", 1)[-1]] for s, n in names.items()
                                       if n.split(":", 1)[-1] in by_name}
                self._screen_quotes_at = clk.monotonic()
            except Exception as exc:
                _log.warning("idea_quote_screen_failed error=%s", type(exc).__name__)
        await self._warm_prev([s for s, _, _ in targets], today)   # T-564: the staged lanes read the same cache
        for symbol, _, _ in targets:
            prev = self._prev_context(symbol, today)
            price = (prices or {}).get(symbol)
            if prev is None or price is None or prev.atr is None or prev.atr <= 0:
                distances[symbol] = None
                continue
            to_high, to_low = (prev.high - price) / prev.atr, (price - prev.low) / prev.atr
            distances[symbol] = max(0.0, min(to_high, to_low))
        return distances

    async def _collector_scanner(self) -> tuple[str, dict | None]:
        """T-2686: the collector's live scanner answer for the shortlist (its tick tags and relative volume); ("OFF",
        None) with the quote screen off, in a sandbox run (no live collector) or with engine reads off."""
        if not self.tuning.quote_screen or ports.quotes() is not None or self.engine_bars is None:
            return "OFF", None
        return await self.engine_bars.scanner(self.manager.client)

    def _session_elapsed(self, at: datetime) -> float | None:
        """Share of today's continuous cash session gone at ``at`` (shared.session; at least 5 minutes, so the first
        minutes' volume is not divided by ~0); None outside a verified session day or before the open."""
        day = at.astimezone(IST).date()
        sched = getattr(self.sessions, "schedule", None) or shared.session.load()
        window = sched.window(day, "CM_CAS")
        if not window:
            return None
        opened = datetime.combine(day, window[0], IST)
        total = (datetime.combine(day, window[1], IST) - opened).total_seconds() / 60.0
        gone = (at - opened).total_seconds() / 60.0
        if gone < 0 or total <= 0:
            return None
        return min(1.0, max(5.0, gone) / total)

    def _scanner_shortlist(self, today: date, at: datetime, targets: list[tuple[str, int, str]],
                           index_syms: frozenset, distance: dict[str, float | None],
                           collector: tuple[str, dict | None]) -> tuple[str, ...]:
        """T-2686 stage 1: rank the F&O stocks of this pass on the batch quote just read (gap, volume vs average,
        previous-day high / low break, strength vs NIFTY, VWAP side) and the collector's tags; keep the top
        tuning.scanner_top_n with their reasons in ``state.scanner``. No quote this minute: an empty shortlist (the screen
        lane keeps its old order). A failure here is logged and never stops the pass (the shortlist only orders work)."""
        from ideas.ideas import scanner_shortlist as sl
        try:
            quotes = self._screen_quotes
            session_start = shared.session.fetch_start(today)
            stocks = [(s, token) for s, token, _ in targets if s not in index_syms]
            vwaps: dict[str, float | None] = {}
            for symbol, token in stocks:
                avg = (quotes.get(symbol) or {}).get("average_price")
                vwaps[symbol] = float(avg) if isinstance(avg, (int, float)) and avg > 0 \
                    else sl.vwap_of(self.cache.bars(token, "1m", session_start))
            nifty = quotes.get(NIFTY_TARGET.symbol) or {}
            cfg = sl.ShortlistSettings(top_n=self.tuning.scanner_top_n, gap_pct=self.tuning.scanner_gap_pct,
                                       volume_x=self.tuning.scanner_volume_x, rs_pct=self.tuning.scanner_rs_pct)
            block = sl.rank([s for s, _ in stocks], quotes, {s: self._prev_context(s, today) for s, _ in stocks},
                            nifty_change=sl.change_pct(nifty), collector=sl.collector_index(collector[1]),
                            near=distance, hot_atr=self.tuning.hot_atr, vwaps=vwaps,
                            elapsed=self._session_elapsed(at), cfg=cfg, as_of=at, collector_state=collector[0])
        except Exception as exc:  # noqa: BLE001 - ordering only: the pass runs in the old order
            _log.warning("idea_scanner_shortlist_failed error=%s", type(exc).__name__, exc_info=True)
            self._shortlist = ()
            return ()
        if not quotes:
            block["note"] = "no batch quote this minute: nothing ranked (the screen lane keeps its old order)"
        self.state["scanner"] = block
        self._shortlist = tuple(p["symbol"] for p in block["picked"])
        return self._shortlist

    def scanner_view(self, now: datetime | None = None) -> dict:
        """T-2686: the shortlist as the reads show it (GET /api/ideas/list/status ``scanner``, GET
        /api/ideas/desk/watch ``scanner``): the last pass's block plus whether the cash market is in continuous trading
        now (shared.session), so a closed market reads 'Closed - last scan 15:29'."""
        from ideas.ideas import scanner_shortlist as sl
        now = now or self.clock()
        sched = getattr(self.sessions, "schedule", None) or shared.session.load()
        return sl.view(self.state.get("scanner"), session_open=bool(sched.in_continuous(now, "CM_CAS")), now=now)

    def alert_latency_view(self, now: datetime | None = None) -> dict:
        """T-2402 (owner 2 Nov 2026: "alerts reach half an hour or an hour later"): bar close -> on the Desk, per group,
        over the idea rows of the trading session ``now`` belongs to (shared.session.session_of: off-market and at
        night the last session's numbers, labelled with ``in_session`` false). Read from the inbox rows themselves, so
        a restart does not reset it (the in-memory timeliness block does). An unverified day: state UNKNOWN, no
        numbers (fails closed). The lead's live check: ``all.p90_seconds`` < target in session."""
        from ideas.inbox import latency_summary
        now = now or self.clock()
        sched = getattr(self.sessions, "schedule", None) or shared.session.load()
        session = shared.session.session_of(now, sched)
        if session is None:
            return {"state": "UNKNOWN", "session": None, "in_session": False,
                    "note": "the trading calendar cannot say which session this is"}
        since = datetime.combine(session, datetime.min.time(), IST).astimezone(timezone.utc).isoformat()
        out = latency_summary(self.store.inbox.latency_rows(since), self.tuning.latency_target_s)
        out.update(state="OK", session=session.isoformat(), in_session=bool(sched.in_continuous(now, "CM_CAS")))
        # finding 9: the Desk figure above leaves out what never reached the Desk as an entry; this one does not
        with self.store.connect() as conn:
            rows = first_sight.first_sight_rows(conn, session.isoformat(), self.store.mode)
        out["first_sight"] = first_sight.first_sight_latency(rows, self.tuning.latency_target_s)
        return out

    async def _strike_liquidity(self, plans: list, contracts: dict[str, list[Contract]], today: date, params: dict,
                                ideas_today: list[dict], index_syms: frozenset) -> dict[str, StrikeLiquidity]:
        """T-2013: {root: StrikeLiquidity} for this chunk's staged sides (config ideas.yaml strike_liquidity, default on).
        The candidate strikes come from the chooser itself (a probe judge), their quotes from ONE option-quote read
        that never waits (T-2396, _strike_quotes): a strike with no live quote within the approval gate's age limit
        (liquidity.strike_answer, one age rule) is QUOTE_PENDING (no contract this pass, judged again on a later pass),
        never an illiquid strike; a missing or failed quote fails closed. A
        side that already has a stored staged idea today reads no quote and re-derives with its own contract (T-3003
        below). Refusals are recorded in
        ``state.strike_liquidity.refused`` with the strikes tried and why each failed.

        T-3003 (5 Nov: RVNL 195 -> 197.5 CE, INDUSTOWER 390 -> 385 PE and 4 more): "the strike rule alone" for a stored
        side took the RULE's strike unjudged, so an idea stored on a fallback strike (its rule strike refused as thin)
        switched to the rule strike on the next pass and was withdrawn and recreated, late. A stored side now keeps the
        stored idea's own contract: the judge passes only that contract, and the chooser walks the same strikes it
        walked when the idea was stored (same session spot, same chain), so it reaches it. Only when that contract is
        not on the walk (``_kept_contracts``) does the side keep the old rule-strike behaviour."""
        cfg = liquidity.strike_liquidity_settings(params)
        if not cfg["enabled"] or not plans:
            return {}
        stored: dict[str, dict[str, str]] = defaultdict(dict)   # root -> {side: the stored idea's tradingsymbol}
        for item in ideas_today:
            if item.get("family") in STAGED_FAMILIES and item.get("status") != WITHDRAWN:
                contract = item.get("contract") or {}
                side = str(contract.get("option_type") or "").upper()
                stored[item.get("symbol")].setdefault(side, str(contract.get("tradingsymbol") or ""))
        candidates: dict[str, Contract] = {}

        def probe(contract: Contract) -> str:
            candidates[contract.tradingsymbol.upper()] = contract
            return "probe"
        for symbol, root, prev, _bars, spots, _profile in plans:
            for side, spot in spots:
                if side not in stored[root]:
                    choose_staged_contract(contracts.get(root, []), spot, side, today, prev.atr, params["staged"],
                                           symbol in index_syms, StrikeLiquidity(probe, cfg["max_strikes"]))
        kept = _kept_contracts(plans, stored, contracts, today, params["staged"], index_syms, cfg["max_strikes"])
        answers: dict = {}
        if candidates:
            try:
                answers = await self._strike_quotes([contract_payload(c) for c in candidates.values()]) or {}
            except Exception as exc:  # noqa: BLE001 - no quote: no strike passes (fail closed)
                _log.warning("idea_strike_liquidity_quotes_failed error=%s", type(exc).__name__)
        from ideas.ideas.monitor import option_quality
        limits = option_quality()
        view = self.state.setdefault("strike_liquidity", {"refused": {}})
        view.update(as_of=self.clock().isoformat(), settings=cfg)

        def judge_for(root: str):
            def judge(contract: Contract) -> str | None:
                if contract.option_type in stored[root]:   # a stored idea's side: its own contract (T-3003)
                    own = kept.get((root, contract.option_type))
                    return None if own is None or contract.tradingsymbol.upper() == own else KEPT_ELSEWHERE
                symbol = contract.tradingsymbol.upper()
                answer = liquidity.strike_answer(symbol, answers.get(symbol))
                if answer is None:   # nothing within the approval gate's age limit yet: never a verdict on the strike
                    return QUOTE_PENDING_TEXT
                return liquidity.strike_liquidity_reason(answer,
                                                         contract_payload(contract), limits, cfg)
            return judge
        spreads = view.setdefault("spreads_read", {})
        spreads.update(stored_spreads(ideas_today))   # after a restart: what each stored verdict read, so it stays
        late = timedelta(seconds=max_entry_age_s(params))
        now = self.clock()

        def live_spread(contract: Contract, at: datetime) -> float | None:
            """T-3132: the quoted spread the moment an activation is judged; a bar older than the entry age rule, or no
            answer inside the approval gate's age limit: None, and the filter reads the measured table."""
            if now - at > late:
                return None
            symbol = contract.tradingsymbol.upper()
            answer = liquidity.strike_answer(symbol, answers.get(symbol) or liquidity.fresh_answer(symbol))
            return liquidity.answer_spread_pct(answer)
        return {root: StrikeLiquidity(judge_for(root), cfg["max_strikes"], view["refused"], live_spread, spreads)
                for _symbol, root, *_rest in plans}

    async def _strike_quotes(self, contracts: list[dict]) -> dict:
        """T-2396 (live 30 Oct 09:55: the probe waited on Insight's 2 s cap, got 'pending' and refused 36 of 55 sides as
        'no live quote (no quote read)'): the strike probe's quotes WITHOUT waiting: the stream's fresh books and the
        cache; the rest is asked as one background batch and answered QUOTE_COMING (liquidity.prefetch_contract_quotes
        ``background``), so the pass never blocks on Kite's quote budget."""
        return await liquidity.prefetch_contract_quotes(contracts, background=True)

    async def _option_quotes(self, contracts: list[dict]) -> dict:
        """The stop watch's live option quotes of ``contracts`` (T-1990, liquidity.watch_quotes): the engine stream's
        answer for every contract it holds (the ACTIVE ideas' contracts are leased in tier D every pass), a fresh
        complete book or, for a thin contract, its last packet with its own exchange time; only the rest goes through
        the gate's waiting read (REST, taped). Before, every contract went through the waiting read: a thin contract
        without a complete book fresh within 10 s waited on Insight's REST batch, and while that batch was pending or
        backing off the idea read UNAVAILABLE ('no live quote came back', 1-6 ACTIVE ideas a pass live on 30 Oct)
        although the stream held its price. The verdict is unchanged: stop_quote_state still judges the quote's own
        exchange time against the 60 s limit, so an old last packet is STALE (named), never CLEAR."""
        return await liquidity.watch_quotes(contracts)

    async def _stop_watch(self, ideas_today: list[dict], now: datetime) -> frozenset[str]:
        """T-939: the underlyings (idea symbols) whose ACTIVE staged idea has a fresh live quote at or through its
        current stop, now or on an earlier pass while it stayed ACTIVE (sticky: a quote seen mid-bar may bounce back
        before the bar closes, but that bar's low is then still through the stop). Work order only; never raises.

        Why (16 Oct live copy): STOP_HIT is decided only when the fast pass re-simulates an underlying's closed
        1-minute bars, one underlying at a time at 2 history requests/s, and an ACTIVE-only underlying came after every
        entry-pending one (~30-36 that day) in a budget-bound, stall-prone armed lane; it waited for its turn and
        option stops were saved a median 861 s after the stop bar closed (entries 425 s). Every verdict (CROSSED,
        CLEAR, STALE, UNAVAILABLE with its reason) is shown in ``state.timeliness.stop_watch``: a missing quote is
        reported, never a silent miss, and a STALE or UNAVAILABLE quote never moves anything (fail closed).
        T-1340: ACTIVE intraday option ideas are watched too. Their exits are decided by the slow pass option lane, so
        a crossing puts their underlying first in that lane (slow_pass reads ``_stop_crossed``); the returned set (the
        fast pass armed lane) stays the staged underlyings. The degraded log line names the STALE / UNAVAILABLE ideas."""
        active = [i for i in ideas_today if i.get("status") == "ACTIVE"
                  and i.get("family") in STAGED_FAMILIES | INTRADAY_OPTION_FAMILIES]
        live_ids = {i["idea_id"] for i in active}
        self._stop_crossed = {k: v for k, v in self._stop_crossed.items() if k in live_ids}
        view = {"as_of": now.isoformat(), "enabled": self.tuning.stop_watch, "max_age_s": None, "active": len(active),
                "counts": {s: 0 for s in (STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE)}, "ideas": []}
        self.state.setdefault("timeliness", {})["stop_watch"] = view
        if not active or not self.tuning.stop_watch:
            return frozenset()
        try:
            max_age = quote_max_age_seconds()
        except QuoteAgeNotConfigured:   # T-2500: no limit configured = no stop-watch read (fails closed)
            _log.warning("idea_stop_watch_quote_age_not_configured")
            return frozenset()
        view["max_age_s"] = max_age
        # T-2890: today's F&O continuous open (shared.session, IST via ideas.clock); a quote of before it is STALE
        day = now.astimezone(clk.IST).date()
        sched = shared.session.load()
        opened = sched.at(day, sched.open_time(day, "FO"))
        contracts = [i["contract"] for i in active if isinstance(i.get("contract"), dict)
                     and i["contract"].get("tradingsymbol")]
        try:
            answers = await self._option_quotes(contracts) if contracts else {}
        except Exception as exc:  # noqa: BLE001 - every idea is then UNAVAILABLE, with this reason
            _log.warning("idea_stop_watch_quotes_failed error=%s", type(exc).__name__)
            answers, failed = {}, f"option quote read failed ({type(exc).__name__})"
        else:
            failed = None
        for item in active:
            ts = str((item.get("contract") or {}).get("tradingsymbol") or "").upper()
            answer = answers.get(ts) if ts else None
            if answer is None:
                answer = (None, failed or ("the idea has no contract" if not ts else
                                           "no live quote came back for this contract in this pass"))
            verdict = stop_quote_state(item.get("stop"), answer, now, max_age, opened)
            if verdict["state"] == STOP_CROSSED:
                self._stop_crossed.setdefault(item["idea_id"], verdict["quote_at"])
            view["counts"][verdict["state"]] += 1
            view["ideas"].append({"idea_id": item["idea_id"], "symbol": item.get("symbol"), "tradingsymbol": ts or None,
                                  "stop": item.get("stop"), **verdict,
                                  "crossed_at": self._stop_crossed.get(item["idea_id"])})
        stale_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_STALE))
        unavailable_ids = tuple(sorted(x["idea_id"] for x in view["ideas"] if x["state"] == STOP_UNAVAILABLE))
        self._report_stop_watch(view, stale_ids, unavailable_ids, now)
        return frozenset(i.get("symbol") for i in active
                         if i["idea_id"] in self._stop_crossed and i.get("family") in STAGED_FAMILIES)

    def _report_stop_watch(self, view: dict, stale_ids: tuple, unavailable_ids: tuple, now: datetime) -> None:
        """T-1464 (live 23 Oct 14:08-15:14 IST: 'Idea stop watch degraded' 29 times in 66 min). The old line fired on
        every change of the STALE / UNAVAILABLE id set, and that set changes on nearly every pass: an ACTIVE stock
        option's Kite quote timestamp moves only when the exchange sends a new packet (desk quote tape, 23 Oct
        14:20-15:15: Kite REST quotes arrived p50 28 s / p90 52 s old, a contract's next new timestamp p90 95 s
        later), so ideas cross the 60 s limit and back all day. That is real (fail closed, kept in
        ``state.timeliness.stop_watch``), but one incident, not 29 warnings. Now: ONE warning when the watch becomes
        degraded (counts, the ids, the commonest reasons and what still decides exits), one more only when quotes go
        missing (UNAVAILABLE appears) inside it, an info summary at most every STOP_WATCH_REPORT_S while it lasts, and
        an info line with its length when every watched idea is fresh again. T-1834: the incident state is the shared
        IncidentLog made in __init__ (was an uninitialised getattr copy of it)."""
        incident, at = self._stop_watch_incidents, now.timestamp()
        if not stale_ids and not unavailable_ids:
            # T-1990: recovered only once clean for STOP_WATCH_RECOVER_S (one clean pass between degraded ones is
            # still the same incident); the first clean pass starts that clock
            clean_since = self._stop_watch_clean_since
            if clean_since is None:
                self._stop_watch_clean_since = clean_since = at
            if at - clean_since >= STOP_WATCH_RECOVER_S:
                incident.recovered("", at=at)
            return
        self._stop_watch_clean_since = None
        reasons: dict[str, list[str]] = defaultdict(list)
        for row in view["ideas"]:
            if row["state"] in (STOP_STALE, STOP_UNAVAILABLE):
                reasons[re.sub(r"\d+s old", "Ns old", str(row.get("reason") or "-"))].append(row["idea_id"])
        # T-1990: every degraded idea is named under its cause (the 26 Oct line listed ids with no reason per id)
        top = "; ".join(f"{len(ids)} x {r} ({','.join(sorted(ids))})"
                        for r, ids in sorted(reasons.items(), key=lambda kv: (-len(kv[1]), kv[0])))
        line = (f"active={view['active']} stale={len(stale_ids)} unavailable={len(unavailable_ids)} "
                f"limit_s={view['max_age_s']:.0f} reasons={top} stale_ids={','.join(stale_ids) or '-'} "
                f"unavailable_ids={','.join(unavailable_ids) or '-'}")
        incident.failed("", f"{line} (stops of these ideas are still decided by the closed 1-minute bar rule)",
                        worse=bool(unavailable_ids), at=at)

    def _fast_lanes(self, targets: list[tuple[str, int, str]], ideas_today: list[dict],
                    distance: dict[str, float | None], screened: bool,
                    watch_open: bool = True, index_symbols: frozenset[str] = frozenset({"NIFTY 50"}),
                    stop_first: frozenset[str] = frozenset(),
                    shortlist: tuple[str, ...] = ()) -> tuple[list, list]:
        """(armed lane, screen lane) of (symbol, token, root), each in processing order. T-267: the old single order
        (rank, distance, symbol) skipped the same alphabetical tail of armed symbols every time a pass ran out of
        budget (8 Oct: P..S underlyings 300-484 s late); now the least recently checked symbol goes first.
        ``index_symbols`` (T-591): the staged index targets, always in the armed lane like NIFTY 50.
        ``stop_first`` (T-939): underlyings (idea symbol / root) whose ACTIVE idea a fresh live quote showed at or
        through its stop (``_stop_watch``); they go before everything else, so the pass after the stop bar closes
        re-simulates them first (16 Oct: ACTIVE-only underlyings came after ~30-36 entry-pending ones).
        ``shortlist`` (T-2686, stage 2 of the funnel): the scanner shortlist (best first) leads the screen lane every
        cycle, whether or not the quote screen calls it hot; then the near-trigger symbols, then the rest of the universe
        (the background: reached with the budget left, never dropped). Live 2 Nov: the screen lane's oldest symbol
        waited 2.3 h while it worked through the wide universe in staleness order."""
        entry_pending = ENTRY_PENDING_STATUSES if watch_open else ENTRY_PENDING_STATUSES - {"WATCH_ONLY"}
        rank_of = {symbol: i for i, symbol in enumerate(shortlist)}
        armed: dict[str, int] = {}
        for item in ideas_today:
            if item["status"] not in ARMED_STATUSES | entry_pending:
                continue
            symbol = "NIFTY 50" if item["symbol"] == "NIFTY" else item["symbol"]
            armed[symbol] = min(armed.get(symbol, 2), 1 if item["status"] in entry_pending else 2)
        clock = clk.monotonic()
        stale = self.tuning.cold_refresh_s
        lane_armed, lane_screen = [], []
        for target in targets:
            symbol = target[0]
            near = distance.get(symbol)
            seen = self._staged_seen.get(symbol, 0.0)
            if symbol in stop_first or target[2] in stop_first:
                lane_armed.append(((-1, seen, symbol), target))
                continue
            if symbol in index_symbols or symbol in armed:
                lane_armed.append(((0 if symbol in index_symbols else armed[symbol], seen, symbol), target))
                continue
            close = near is not None and near <= self.tuning.hot_atr
            overdue = clock - self._staged_seen.get(symbol, self._started_at) > stale
            if symbol in rank_of:   # T-2686: the shortlist, in its own (seen, score rank) order, first
                lane_screen.append(((0, seen, rank_of[symbol], symbol), target))
            elif not screened or near is None or close or overdue:
                # T-2402: an overdue symbol (unchecked for cold_refresh_s) ranks with the near ones, least recently
                # checked first, so its wait is bounded; it used to sort after every near symbol and on a busy day the
                # near ones filled every pass (live 2 Nov: the screen lane's oldest symbol waited 2.3 h)
                lane_screen.append(((1 if close or overdue else 2, seen, near if near is not None else 99.0, symbol),
                                    target))
        lane_armed.sort(key=lambda item: item[0])
        lane_screen.sort(key=lambda item: item[0])
        return [t for _, t in lane_armed], [t for _, t in lane_screen]

    async def _end_untracked(self, now: datetime) -> int:
        """Persist ``ended_untracked_ideas`` under the same writer lock as idea commits; terminal rows never re-enter
        a pass."""
        schedule = getattr(self.sessions, "schedule", None)
        async with self.save_lock:
            ended = await asyncio.to_thread(ended_untracked_ideas, self.store, now, schedule, self.params(),
                                            self._outcome_bars)
            if not ended:
                return 0
            today = now.astimezone(IST).date()
            await asyncio.to_thread(lambda: self.store.save_ideas(ended, detected_at=now, live_session=today))
            _log.info("idea_untracked_ended count=%d", len(ended))
            return len(ended)

    async def staged_pass(self, now: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                          scan: dict, commit=None, clock=None) -> list:
        """Liquide-style staged alerts on today's closed 1-minute bars (same engine as backtest/staged_replay).
        Returns the freshly simulated staged ideas; budgets are applied by ``_commit`` over the whole day.
        ``commit`` (async, (ideas, at)): saves each chunk's ideas as soon as they are simulated and the pass then
        returns []; without it the caller saves the returned ideas. ``clock`` (live passes): the
        wall clock each chunk decides on; without it every chunk decides on ``now``."""
        live = clock is not None
        clock = clock or (lambda: now)
        params = self.params()
        today = now.astimezone(IST).date()
        skip = special_session_skip(today, getattr(self.sessions, "schedule", None))
        self.state["staged_lane"] = skip   # G7 #25: shown, never a silent empty special session
        if skip:
            return []
        open_ids = _EXITS_ONLY.get()       # G7 #21: exits-only (closing auction): open staged ideas' underlyings only
        await self._end_untracked(now)
        session_start = shared.session.fetch_start(today)   # the day's CM_CAS open (schedule), the 1m cache key
        members = scan.get("members") or {}
        ban = await asyncio.to_thread(self._ban_today, today)   # T-564: ban_list reads off the loop
        indices = ban_gate.index_underlyings()
        ideas_today = await asyncio.to_thread(self.store.ideas, None, 5000, today.isoformat(), False, 0, "none")
        # T-1430: stored staged ideas re-derive with the APPROACHING notice they were stored with
        approached = await asyncio.to_thread(self.store.staged_approaching, today.isoformat())
        # NIFTY 50 (index) is never in the F&O ban list — only individual stocks are. A stock is left out when banned
        # or when today's list is not loaded (ban status unknown: fail closed, ideas/ban_gate.py).
        # Alert-flow audit 9 Oct: the ban gate blocks NEW entries only. A stock with an ACTIVE staged idea of today is
        # still simulated so its stop / target / exit events keep coming (the slow pass already exempts active option
        # ideas); every idea of a blocked stock that is not already stored is dropped below, so no new entry is made.
        ban_blocked = {s for s in contracts if ban_gate.new_entry_block(ban, s, indices)}
        # finding 1: a stored first sight with no contract was never an entry, so the ban still decides for it
        stored_today = {i["idea_id"] for i in ideas_today if i.get("status") != WITHDRAWN and i.get("contract")}
        status_of = {i["idea_id"]: i.get("status") for i in ideas_today}
        filter_guard = loss_filters.settings(params.get("staged") or {})
        monitored = {("NIFTY 50" if i["symbol"] == "NIFTY" else i["symbol"]) for i in ideas_today
                     if i.get("status") == "ACTIVE" and i.get("family") in STAGED_FAMILIES}
        # T-591: index targets from ideas.yaml staged.index_targets (NIFTY 50, BANKNIFTY); index underlyings are
        # ban-exempt (ban_gate.index_underlyings) and their contracts (lot size, strikes, expiries) are the Kite NFO list
        index_list, index_skipped = index_targets(params.get("staged"))
        if index_skipped and self.state.get("index_targets_skipped") != index_skipped:
            _log.warning("idea_index_targets_skipped %s", "; ".join(index_skipped))
        self.state["index_targets_skipped"] = index_skipped
        # an index other than NIFTY needs NFO series in today's catalogue (nothing to quote otherwise; NIFTY as before)
        index_list = [t for t in index_list if t.root == "NIFTY" or contracts.get(t.root)]
        index_syms = frozenset(t.symbol for t in index_list)
        # T-1006: the market index the staged loss filter compares with (NIFTY 50 spot), read with each chunk's options
        market_cfg = loss_filters.settings(params.get("staged") or {}).get("market_agrees")
        market_root = str(market_cfg.get("index_underlying", "NIFTY")) if market_cfg else None
        costs = risk_budget.load_costs() if loss_filters.settings(params.get("staged") or {}).get("cost_share") else None
        market_token = None if market_root is None else next(
            (t.token for t in index_list if t.root == market_root),
            NIFTY_TARGET.token if market_root == NIFTY_TARGET.root else None)
        targets = [(t.symbol, t.token, t.root) for t in index_list] + [
            (s, tokens[s], s) for s in sorted(contracts)
            if s in tokens and s in members and s not in index_syms and (s not in ban_blocked or s in monitored)]
        if open_ids is not None:
            targets = [t for t in targets if t[0] in monitored]
        # T-939: the stop watch's one option-quote read overlaps the underlying quote screen (different services)
        distance, stop_first, collector = await asyncio.gather(
            self._hot_symbols(today, targets, {t.symbol: t.quote for t in index_list}),
            self._stop_watch(ideas_today, clock()), self._collector_scanner())
        screened = any(d is not None for d in distance.values())
        # T-2686 stage 1: the scanner shortlist from the quote rows just read (+ the collector's tags); stage 2 below
        shortlist = self._scanner_shortlist(today, clock(), targets, index_syms, distance, collector) \
            if open_ids is None else ()
        try:   # a WATCH_ONLY idea can post its IDEA only until staged.idea_expiry (config, read here, never changed)
            cutoff = datetime.combine(today, staged_time(params["staged"], "idea_expiry", today), IST)
        except (KeyError, TypeError, ValueError):
            cutoff = None
        lane_armed, lane_screen = self._fast_lanes(targets, ideas_today, distance, screened,
                                                   watch_open=cutoff is None or now < cutoff, index_symbols=index_syms,
                                                   stop_first=stop_first, shortlist=shortlist)
        head = sum(1 for symbol, _, root in lane_armed if symbol in stop_first or root in stop_first)
        # T-2007: a symbol's first sight (WATCHLIST / immediate entry) waits for the screen lane to reach it; this is
        # how long its least recently checked symbol has waited at the start of this pass (29 Oct: up to 10 min)
        mono = clk.monotonic()
        screen_waits = [mono - self._staged_seen.get(symbol, self._started_at) for symbol, _, _ in lane_screen]
        # T-2686: the shortlist's own wait (the funnel's promise: under one cycle) and whether this pass reached it
        listed = set(shortlist)
        scanner_waits = [mono - self._staged_seen.get(s, self._started_at) for s, _, _ in lane_screen + lane_armed
                         if s in listed]
        began = clk.monotonic()
        deadline = began + self.tuning.fast_budget_s
        counts = {"processed": 0, "skipped": 0, "option_series": 0, "second_look": 0, "second_look_resolved": 0,
                  "no_bars": 0, "no_prior_day": 0}
        chunk = max(2, self.tuning.concurrency * 3)

        async def run_lane(lane: list, urgent: bool, lane_deadline: float, save_each_chunk: bool,
                           head: int = 0) -> list[Idea]:
            """``head`` (T-939): the first ``head`` entries (stop-watch underlyings) are a chunk of their own, so their
            exits are simulated and saved before the first ordinary chunk's requests are even sent.
            T-2402 second look (live 2 Nov: first sights p90 25-109 min after their bar): a symbol whose strike quote
            was still coming (QUOTE_PENDING) is worked once more at the end of the lane, after waiting at most
            SECOND_LOOK_WAIT_S (and never past the lane deadline) for the background batch its probe sent, so its
            contract is chosen on a quote fetched seconds ago in THIS pass. Before, it waited for its next visit, and a
            visit a minute or more later found the quote expired again (pending / stale) - for hours on a busy day."""
            lane_ideas: list[Idea] = []
            pending: dict[str, tuple] = {}
            pending_quotes: set[str] = set()
            starts = ([0] if head else []) + list(range(head, len(lane), chunk))
            for position, start in enumerate(starts):
                if clk.monotonic() > lane_deadline:
                    counts["skipped"] += len(lane) - start
                    break
                at = clock()       # T-267: this chunk decides on the bars closed by this time (live: the real clock)
                batch = lane[start:starts[position + 1] if position + 1 < len(starts) else len(lane)]
                lane_ideas += await work(batch, at, urgent, lane_deadline, save_each_chunk, pending, pending_quotes)
            if pending and clk.monotonic() < lane_deadline:
                wait = min(SECOND_LOOK_WAIT_S, max(0.0, lane_deadline - clk.monotonic()))
                await liquidity.second_look_wait(sorted(pending_quotes), wait)
                again = list(pending.values())
                counts["second_look"] += len(again)
                still: dict[str, tuple] = {}
                lane_ideas += await work(again, clock(), urgent, lane_deadline, save_each_chunk, still, set())
                counts["second_look_resolved"] += len(again) - len(still)
            return lane_ideas

        async def work(batch: list, at: datetime, urgent: bool, lane_deadline: float, save_each_chunk: bool,
                       pending: dict[str, tuple], pending_quotes: set[str]) -> list[Idea]:
            """One chunk of a lane: bars, first stage, strike choice, option bars, simulation, save. The chunk's
            targets with a side whose strike quote is still coming are added to ``pending`` (their contracts to
            ``pending_quotes``) for the lane's second look."""
            lane_ideas: list[Idea] = []
            ready = await self._prefetch([(token, "1m", session_start) for _, token, _ in batch], at, urgent,
                                         lane_deadline)
            await self._prefetch_profiles(batch, ready, today, session_start, at, urgent, lane_deadline, params)
            plans = []
            near_misses: list[tuple[str, dict]] = []
            notice_only: dict[str, set[str]] = defaultdict(set)   # T-2402: APPROACHING-only sides of this chunk
            no_strike: dict[str, dict[str, dict]] = defaultdict(dict)   # finding 1: symbol -> side with a setup -> refusal
            level_rows: list[dict] = []
            for (symbol, token, root), ok in zip(batch, ready):
                if not ok:
                    counts["skipped"] += 1
                    continue
                prev = self._prev_context(symbol, today)
                bars = self.cache.bars(token, "1m", session_start)
                # T-3008: checked this pass even when there is nothing to decide on (no 1-minute bar yet / no prior
                # day): it used to stay unseen, so screen_oldest_wait_s grew 60 s a minute and hid real starvation
                self._staged_seen[symbol] = clk.monotonic()
                if prev is None or not bars:
                    counts["no_bars" if not bars else "no_prior_day"] += 1
                    continue
                if symbol == "NIFTY 50" and open_ids is None:   # the 09:30 INDEX_PLAN card stays NIFTY-only (T-591 adds ideas, not plans)
                    try:   # P3: a failing plan card is that card's failure, never the whole pass's
                        await self._post_index_plan(prev, bars, today, params, contracts.get(root, []))
                    except Exception as exc:   # noqa: BLE001 - isolated, counted and logged once
                        self._card_failed(symbol, "index_plan", exc, today)
                try:
                    profile = self._volume_profile(token, today, params)   # T-876: None = no immediate "at" entry
                    spots = []
                    for side in ("CE", "PE"):
                        # T-361: the same causal, closed-bucket first stage as simulate_staged (never a forming bucket)
                        setup, signal = first_stage(symbol, prev, bars, side, params["staged"], at, profile)
                        spot = setup.spot_at_watch if setup else signal[1] if signal else None
                        if spot is None and (spot := approach_spot(symbol, prev, bars, side, params["staged"], at,
                                                                   approached)) is not None:
                            notice_only[symbol].add(side)   # T-2402: probe its strike; no option bars needed
                        if spot is not None:
                            spots.append((side, spot))
                        if live and symbol in index_syms:   # T-2040: which watch condition held this side back
                            closed = [b for b in bars if b.ts + timedelta(minutes=1) <= at]
                            near_misses.append((symbol, watch_near_miss(symbol, prev, closed, side, params["staged"])))
                except Exception as exc:   # noqa: BLE001 - P3: this symbol does nothing this pass
                    self._card_failed(symbol, "stage", exc, today)
                    continue
                plans.append((symbol, root, prev, bars, spots, profile))
                if live and open_ids is None:   # finding 3: information only; a failure here is this notice's alone
                    try:
                        level_rows += self._level_notices(symbol, root, prev, bars, at, params, index_syms, status_of)
                    except Exception as exc:   # noqa: BLE001 - never stops the symbol or the pass
                        _log.warning("idea_level_notice_failed symbol=%s error=%s", symbol, type(exc).__name__)
            if level_rows:   # recording only, off the event loop
                await asyncio.to_thread(self._record_level_notices, level_rows)
            if near_misses:   # T-2040: recording only, off the event loop; a failed write never stops the pass
                await asyncio.to_thread(self._record_near_misses, near_misses, at, today)
            # T-2013: one option-quote read for every candidate strike of this chunk; the chooser then takes only
            # a liquid strike (none = no new idea, recorded NO_LIQUID_STRIKE in state.strike_liquidity)
            strike_liq = await self._strike_liquidity(plans, contracts, today, params, ideas_today, index_syms)
            view = self.state.get("strike_liquidity")
            picked = []
            target_of = {t[0]: t for t in batch}
            for symbol, root, prev, bars, spots, profile in plans:
                try:
                    picks = []
                    for side, spot in spots:
                        pick = choose_staged_contract(contracts.get(root, []), spot, side, today, prev.atr,
                                                      params["staged"], symbol in index_syms, strike_liq.get(root))
                        if pick is not None:
                            if side not in notice_only[symbol]:   # an APPROACHING-only idea reads no premium bars
                                picks.append(pick)
                        elif (coming := quote_pending_strike(strike_liq.get(root), contracts.get(root), side)):
                            pending[symbol] = target_of[symbol]   # T-2402: the lane's second look works it again
                            pending_quotes.add(coming)
                        if pick is None and side not in notice_only[symbol] and (
                                why := first_sight.strike_refusal(strike_liq.get(root), root, side)):
                            no_strike[symbol][side] = why
                except Exception as exc:   # noqa: BLE001 - P3: this symbol does nothing this pass
                    self._card_failed(symbol, "stage", exc, today)
                    continue
                picked.append((symbol, root, prev, bars, picks, profile))
            if isinstance(view, dict):   # T-3003: the first refusal of the session per side, with this pass's time
                # T-3111: after a restart the session's first refusals come back from the store, so a late entry never
                # says "held back from" the restart's time for a bar an hour older
                from ideas.ideas import quiet_log
                if "first_refused" not in view:
                    view["first_refused"] = await asyncio.to_thread(quiet_log.stored_refusals, self.store, today)
                known_refusals = dict(view["first_refused"])
                note_first_refusals(view["first_refused"], view.get("refused") or {}, today, at)
                if view["first_refused"] != known_refusals:
                    await asyncio.to_thread(quiet_log.remember_refusals, self.store, view["first_refused"], today)
            plans = picked
            option_series = [(p.instrument_token, "1m", session_start) for _, _, _, _, ps, _ in plans for p in ps]
            counts["option_series"] += len(option_series)   # T-2402: the pass's option-bar demand
            await self._lease_picks({p.instrument_token: p.tradingsymbol for *_, ps, _ in plans for p in ps},
                                    params)   # T-2430: on the stream before their bars are read
            await self._prefetch(option_series + ([(market_token, "1m", session_start)]
                                                  if market_token is not None and plans else []),
                                 at, urgent, lane_deadline)
            market = self.cache.bars(market_token, "1m", session_start) if market_token is not None else None
            derived_by: dict[str, tuple[list[Idea], list[str]]] = {}
            for symbol, root, prev, bars, _, profile in plans:
                try:
                    derived = simulate_staged(symbol, prev, bars, contracts.get(root, []),
                                              lambda c: self.cache.bars(c.instrument_token, "1m", session_start),
                                              params["staged"], now=at, volume_profile=profile,
                                              stored_approaching=approached, strike_liquidity=strike_liq.get(root),
                                              market_bars=market, costs=costs)
                    # finding 1: a setup with no strike yet is saved now, whatever the strike answer, which arms its symbol
                    for side, why in no_strike[symbol].items():
                        seen = first_sight.strike_pending_idea(symbol, root, prev, bars, side, params["staged"], at,
                                                               profile, why)
                        if seen is not None and all(i.idea_id != seen.idea_id for i in derived):
                            derived.append(seen)
                    if symbol in ban_blocked:   # exits of a stored idea only; never a new entry (see above)
                        derived = [i for i in derived if i.idea_id in stored_today]
                    if loss_filters.applies(filter_guard, is_index_symbol(symbol)):   # finding 2: activation is unchanged
                        for idea in derived:
                            first_sight.stamp_posting_verdict(idea, filter_guard, market, costs)   # the table's verdict: a stamp only
                    vanished = [] if open_ids is not None else self._vanished_triggers(
                        symbol, root, prev, bars, params["staged"], at, ideas_today, profile)
                except Exception as exc:   # noqa: BLE001 - P3: nothing of this symbol is saved or withdrawn
                    self._card_failed(symbol, "derive", exc, today)
                    continue
                derived_by[symbol] = (derived, vanished)
                counts["processed"] += 1
            fresh = await self._isolated(derived_by, 1, "withdraw", lambda gone: self._withdraw(gone, at), today)
            if save_each_chunk and commit is not None:
                await self._isolated(derived_by, 0, "commit", lambda ideas: commit(ideas, at), today)
            else:
                lane_ideas += fresh
            return lane_ideas

        # T-2029 fix 2: the hold keeps the slow sweep out, but while the slow pass's open intraday option lane runs
        # (limiter.first, after each 5-minute close) this lane's requests wait for it, at most tuning.first_yield_s
        with self.limiter.hold():
            armed_ideas = await run_lane(lane_armed, True, deadline, True, head)
        armed_seconds = clk.monotonic() - began
        screen_deadline = deadline
        if live:   # the screen lane yields to the next minute's armed lane
            screen_deadline = min(deadline, clk.monotonic()
                                  + seconds_to_next_pass(clock(), 1, self.tuning.bar_settle_s))
        armed_skipped = counts["skipped"]
        screen_ideas = await run_lane(lane_screen, False, screen_deadline, True)
        refused = (self.state.get("strike_liquidity") or {}).get("refused") or {}
        self.state.setdefault("timeliness", {}).update(
            fast_universe=len(targets), fast_checked=counts["processed"], fast_skipped=counts["skipped"],
            fast_hot=len(lane_armed) + len(lane_screen), fast_screened=screened, fast_armed=len(lane_armed),
            armed_lane_seconds=round(armed_seconds, 1), fast_screen=len(lane_screen),
            fast_screen_skipped=counts["skipped"] - armed_skipped,
            screen_oldest_wait_s=round(max(screen_waits), 1) if screen_waits else None,
            # T-3008: reached this pass but nothing to decide on (no 1-minute bar / no prior day); counted as seen
            fast_no_bars=counts["no_bars"], fast_no_prior_day=counts["no_prior_day"],
            # T-2686: the scanner shortlist this pass: its size, how many it deep-analysed, the longest wait at its start
            scanner_listed=len(shortlist),
            scanner_checked=sum(1 for s in listed if self._staged_seen.get(s, -1.0) >= began),
            scanner_oldest_wait_s=round(max(scanner_waits), 1) if scanner_waits else None,
            # T-2402: why a pass overruns, as arithmetic: the option series this pass asked for (each a Kite history
            # read while option_bars_source is kite_history / measure) against the history reads one 60 s cycle allows
            fast_option_series=counts["option_series"],
            history_reads_per_cycle=round(60.0 / self.limiter.interval) if getattr(self, "limiter", None) else None,
            no_liquid_strike=sum(1 for v in refused.values()
                                 if v.get("session") == today.isoformat() and v.get("reason") == NO_LIQUID_STRIKE),
            strike_quote_pending=sum(1 for v in refused.values()
                                     if v.get("session") == today.isoformat() and v.get("reason") == QUOTE_PENDING),
            # T-2402: symbols worked again at a lane end once their strike quote was fetched; how many were then decided
            strike_second_look=counts["second_look"], strike_second_look_resolved=counts["second_look_resolved"])
        if commit is not None:   # T-3111: the lane's counters outlive a restart (why-quiet read); recording only
            from ideas.ideas import quiet_log
            await asyncio.to_thread(quiet_log.record_lane_pass, self.store, self.state["timeliness"], clock())
        if commit is not None:   # T-2960 / T-2965 / T-2782: live passes only; a failure is the trials' alone
            try:
                await self._paper_trials(clock(), index_list, contracts, session_start, deadline, params, open_ids)
            except Exception as exc:   # noqa: BLE001 - P3: the trials do nothing this pass, the pass carries on
                self._card_failed("PAPER_TRIALS", "paper_trial", exc, today)
        return [] if commit is not None else armed_ideas + screen_ideas

    async def _paper_trials(self, at: datetime, index_list: list, contracts: dict[str, list[Contract]],
                            session_start: datetime, deadline: float, params: dict, open_ids) -> int:
        """T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): the pre-registered forward paper trials on the
        index bars this pass already holds (ideas/ideas/paper_trials.py). Each trade is saved as its own idea of the
        trial's family with notify off (reason paper_trial): shown on the Desk as Being tested on paper, never an
        alert, never Ready to take. An exits-only pass advances the open trial ideas only. Returns ideas saved."""
        from ideas.ideas import paper_trials as pt
        today = at.astimezone(IST).date()
        by_root = {t.root: t for t in index_list}   # the staged index targets by option root (NIFTY, BANKNIFTY)
        nifty = by_root.get("NIFTY")
        if nifty is None:
            return 0
        nifty1 = self.cache.bars(nifty.token, "1m", session_start)
        nifty5 = pt.five_minute(nifty1, at)
        state: dict[str, str] = {}
        plans, waiting = [], []
        for trial in pt.TRIALS:
            target = by_root.get(trial.root)
            if target is None:
                state[trial.ticket] = f"{trial.symbol} is not a staged index target today"
                continue
            try:
                p = pt.params_of(trial)
            except (OSError, ValueError, KeyError) as exc:
                state[trial.ticket] = f"not run: {exc}"[:200]
                continue
            one = nifty1 if target is nifty else self.cache.bars(target.token, "1m", session_start)
            day = nifty5 if target is nifty else pt.five_minute(one, at)
            closed = [b for b in one if b.ts + timedelta(minutes=1) <= at]

            def first_open(start, rows=closed):
                inside = [b for b in rows if start <= b.ts < start + pt.STEP]
                return float(min(inside, key=lambda b: b.ts).open) if inside else None
            history = None
            if trial.kind == "supertrend":
                five_start = five_minute_start(today)
                await self._warm_earlier_sessions([target.token], today, deadline)
                grouped: dict[date, list[Bar]] = {}
                for b in self.cache.bars(target.token, "5m", five_start):
                    if b.session < today:
                        grouped.setdefault(b.session, []).append(b)
                history = [sorted(v, key=lambda b: b.ts) for _, v in sorted(grouped.items())]
            prev = self._prev_context(target.symbol, today)
            pl, why = pt.plan(trial, p, params, day, first_open, contracts.get(trial.root, []), at, nifty=nifty5,
                              prev_low=getattr(prev, "low", None), history=history)
            if pl is None:
                state[trial.ticket] = why
                if why == pt.WAITING_ENTRY and open_ids is None and (c := pt.waiting_contract(
                        trial, p, params, day, contracts.get(trial.root, []), nifty=nifty5,
                        prev_low=getattr(prev, "low", None), history=history)) is not None:
                    waiting.append(c)
                continue
            plans.append((pl, p, day))
        planned = {pl.contract.instrument_token: pl.contract.tradingsymbol for pl, _, _ in plans}
        # T-2430 / T-2981: on the stream from the signal on, when ideas.option_bars_lease_picks is on
        if planned or waiting:
            await self._lease_picks({**planned, **{c.instrument_token: c.tradingsymbol for c in waiting}}, params)
        if planned:
            await self._prefetch([(token, "1m", session_start) for token in planned], at, False, deadline)
        ideas, quoted = [], list(waiting)
        for pl, p, day in plans:
            idea, why = pt.idea_of(pl, p, params, day, self.cache.bars(pl.contract.instrument_token, "1m", session_start),
                                   contract_payload)
            state[pl.trial.ticket] = why or ("open" if idea.status == "ACTIVE" else "closed")
            if idea is None or idea.status == "ACTIVE":
                quoted.append(pl.contract)
            if idea is not None and (open_ids is None or idea.idea_id in open_ids):
                ideas.append(idea)
        self.state["paper_trials"] = {"at": at.isoformat(), "trials": state,
                                      "quotes": await self._tape_trial_quotes(quoted)}
        # saved only when a trial idea changed since the last pass (a new event or status): no whole-day commit a minute
        seen = self.state.setdefault("paper_trials_saved", {})
        changed = [i for i in ideas if seen.get(i.idea_id) != (len(i.events), i.status)]
        if not changed:
            return 0
        saved = await self._commit(changed, [], at, params, {}, None)
        seen.update({i.idea_id: (len(i.events), i.status) for i in changed})
        return saved

    # ── the options alert lane (T-3266, owner 8 Nov 2026): one task per 1-minute close, one at a time ────────────────
    def start_option_lane(self, at: datetime) -> asyncio.Future | None:
        """Start the lane's run for the close before ``at`` beside the fast pass; a run still going is left to finish
        (the next close carries on). A failure is logged and shown in state; it never stops the worker."""
        if self._lane_task is not None and not self._lane_task.done():
            return None

        async def run() -> None:
            try:
                deps = await self._option_lane_deps()
                self.state["option_lane"] = await option_lane_runner.run_bar_close(at, deps)
            except Exception as exc:   # noqa: BLE001 - P3: this close does nothing, the next close carries on
                self.state["option_lane"] = {"at": at.isoformat(), "state": f"failed: {type(exc).__name__}: {exc}"[:300]}
                _log.warning("option_lane_close_failed error=%s", type(exc).__name__, exc_info=True)
        self._lane_task = asyncio.ensure_future(run())
        return self._lane_task

    async def _option_lane_deps(self) -> "option_lane_runner.Deps":
        tokens, contracts = await self.catalogue()
        roots = [r for r in INDEX_SPOT_NAMES if r == "NIFTY" or contracts.get(r)]
        targets, _skipped = index_targets({"index_targets": roots})
        return option_lane_runner.Deps(
            store=self.store, params=self.params(), tokens=tokens, contracts=contracts,
            index_tokens={t.root: t.token for t in targets}, watchlist=self._lane_watchlist,
            prev_levels=self._lane_prev_levels, bars=self._lane_bars, quotes=liquidity.prefetch_contract_quotes,
            signals=lambda at: self._lane_signals(at, tokens, contracts), clock=self.clock, monotonic=clk.monotonic,
            schedule=getattr(self.sessions, "schedule", None), pending=self._lane_pending)

    def _lane_watchlist(self, day: date) -> dict | None:
        """The evening list for ``day`` (the paper-ledger file, read only), read again at most every LANE_LIST_TTL_S (a
        morning rebuild is picked up); unreadable: no list, said once in the log."""
        memo = self._lane_list
        if memo is not None and memo[0] == day and clk.monotonic() - memo[1] < LANE_LIST_TTL_S:
            return memo[2]
        from ideas import tomorrow_watchlist_read
        from ideas.paper_ledger import PaperLedger, ledger_path
        try:
            row = tomorrow_watchlist_read.read(PaperLedger(ledger_path(self.store.database_path)), day.isoformat())
        except Exception as exc:  # noqa: BLE001 - the index rows and My strategies still run
            _log.warning("option_lane_watchlist_unreadable session=%s error=%s", day, type(exc).__name__)
            row = None
        body = row["body"] if row else None
        self._lane_list = (day, clk.monotonic(), body)
        return body

    def _lane_prev_levels(self, day: date, roots: tuple) -> dict[str, tuple[float, float]]:
        """{root: (high, low)} of the session before ``day`` from the stored day candles (once a day)."""
        memo = self._lane_prev
        if memo is not None and memo[0] == (day, roots):
            return memo[1]
        prev = shared.session.previous_session(day)
        keys = {root: INDEX_DAILY_KEYS[root] for root in roots if root in INDEX_DAILY_KEYS}
        stored = self._daily_many(sorted(set(keys.values())))
        out = {}
        for root, key in keys.items():
            bar = next((b for b in stored.get(key) or [] if b.session == prev), None)
            if bar is not None:
                out[root] = (float(bar.high), float(bar.low))
        self._lane_prev = ((day, roots), out)
        return out

    async def _lane_bars(self, tokens: list[int], day: date) -> dict[int, list[Bar]]:
        """Today's 1-minute bars of ``tokens`` through the one bar path and its cache (the collector's stream for every
        F&O underlying: no Kite call; a gap: one history read, as for any reader)."""
        start = shared.session.fetch_start(day)
        await self._prefetch([(t, "1m", start) for t in tokens], self.clock(), True, clk.monotonic() + LANE_BARS_S)
        return {t: self.cache.bars(t, "1m", start) for t in tokens}

    async def _lane_signals(self, at: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]]) -> list[dict]:
        """The My strategies signals of the candles closed by ``at`` (my_strategies.scan, unchanged): only in the minutes
        after a live setup's candle closed (my_strategies.due), and once a session to warm its indicators."""
        settings = my_strategies.load()
        day = at.astimezone(IST).date()
        live = settings.live()
        if not live or (not my_strategies.due(settings, at) and self._my_warmed_day == day):
            return []
        session_start = shared.session.fetch_start(day)
        index_list, _ = index_targets({"index_targets": list(settings.index_roots)})
        indexes = {t.root: t.token for t in index_list if t.root in contracts or t.root == "NIFTY"}
        wanted = [(root, token, True) for root, token in indexes.items()]
        if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
            listed = None if any(s.watchlist is None for s in live) else frozenset().union(*(s.watchlist for s in live))
            wanted += [(s, tokens[s], False) for s in sorted(contracts) if s in tokens and s not in indexes
                       and (listed is None or s.upper() in listed)]
        warm_from = shared.session.fetch_start(day - timedelta(days=settings.warm_days))
        cold = [token for _, token, _ in wanted if (day, token) not in self._my_warm]
        deadline = clk.monotonic() + LANE_BARS_S
        ok = await self._prefetch([(token, "15m", warm_from) for token in cold], at, False, deadline)
        self._my_warm.update((day, token) for token, got in zip(cold, ok) if got)
        self._my_warmed_day = day
        newest = max((c for c in (my_strategies.latest_close(s.minutes, at) for s in live) if c is not None), default=None)

        def behind(token: int) -> bool:
            held = self.cache.bars(token, "1m", session_start)
            return newest is not None and (not held or held[-1].ts + timedelta(minutes=1) < newest)
        await self._prefetch([(token, "1m", session_start) for _, token, _ in wanted if behind(token)], at, True, deadline)
        nifty_token = indexes.get("NIFTY")
        nifty = self.cache.bars(nifty_token, "1m", session_start) if nifty_token is not None else None
        day_keys = {t.root: t.daily_key for t in index_list} if any(s.config["extras"]["day_week_trend"]["enabled"] for s in live) else {}
        stored = await asyncio.to_thread(self._daily_many, sorted(day_keys.values())) if day_keys else {}
        rows = []
        for root, token, is_index in wanted:
            expiries = [c.expiry for c in contracts.get(root, []) if c.expiry >= day]
            closed_days = [(b.session, float(b.close)) for b in stored.get(day_keys.get(root), [])] if root in day_keys else None
            rows.append(my_strategies.Row(root, is_index, my_strategies.series_of(
                self.cache.bars(token, "15m", warm_from), self.cache.bars(token, "1m", session_start), day),
                min(expiries).isoformat() if expiries else None, token, closed_days))
        if self._my_seen and next(iter(self._my_seen.values())).astimezone(IST).date() != day:
            self._my_seen.clear()
        signals, stats = await asyncio.to_thread(my_strategies.scan, settings, rows, nifty, at, self._my_seen)
        self.state["my_strategies"] = {"at": at.isoformat(), **stats, "problems": list(settings.problems)}
        return signals

    def _start_my_strategies(self, at: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                             session_start: datetime) -> None:
        """T-3144: after a candle of a live My strategy closed, its pass beside the fast pass, one at a time: it never
        lengthens the entry lanes. Every other minute this reads one file's stat and does nothing."""
        settings = my_strategies.load()
        day = at.astimezone(IST).date()
        if self.my_strategy_sink is None or not settings.live():
            return
        # the first pass of the session warms the indicators from earlier closed bars, so the first candle is judged on time
        if not my_strategies.due(settings, at) and self._my_warmed_day == day:
            return
        if self._my_task is not None and not self._my_task.done():
            return

        async def run() -> None:
            try:
                await self._my_strategies_pass(at, tokens, contracts, session_start, settings)
            except PermissionError as exc:   # a rejected Kite token: the next pass says so as usual
                _log.warning("my_strategies_pass_failed error=%s", type(exc).__name__)
            except Exception as exc:   # noqa: BLE001 - P3: this pass does nothing, every other pass carries on
                self._card_failed("MY_STRATEGIES", "my_strategy", exc, at.astimezone(IST).date())
        self._my_task = asyncio.ensure_future(run())

    async def _my_strategies_pass(self, at: datetime, tokens: dict[str, int], contracts: dict[str, list[Contract]],
                                  session_start: datetime, settings) -> dict:
        """T-3144: the setups of config/my_strategies.yaml on closed candles (ideas/my_strategies.py). Bars through the one bar path
        and its cache: today's 1-minute bars (the collector's stream for every F&O underlying, no Kite call; a data gap: one history
        read, as for any reader) and the closed sessions' 15-minute bars the slow pass already keeps (once a day, from market-data's
        held days). A signal goes through the gateway's route: contract, levels, costs and gates as they stand."""
        day = at.astimezone(IST).date()
        live = settings.live()
        index_list, _ = index_targets({"index_targets": list(settings.index_roots)})
        indexes = {t.root: t.token for t in index_list if t.root in contracts or t.root == "NIFTY"}
        wanted = [(root, token, True) for root, token in indexes.items()]
        if any(s.universe not in ("index", "other_index", "NIFTY", "BANKNIFTY") for s in live):
            # a setup with a watchlist reads only those; one without reads every F&O underlying
            listed = None if any(s.watchlist is None for s in live) else frozenset().union(*(s.watchlist for s in live))
            wanted += [(s, tokens[s], False) for s in sorted(contracts) if s in tokens and s not in indexes
                       and (listed is None or s.upper() in listed)]
        warm_from = shared.session.fetch_start(day - timedelta(days=settings.warm_days))
        cold = [token for _, token, _ in wanted if (day, token) not in self._my_warm]
        deadline = clk.monotonic() + 40.0
        ok = await self._prefetch([(token, "15m", warm_from) for token in cold], at, False, deadline)
        self._my_warm.update((day, token) for token, got in zip(cold, ok) if got)
        self._my_warmed_day = day
        # a series that already holds the newest closed candle's last minute asks for nothing: its later passes cost no read
        newest = max((c for c in (my_strategies.latest_close(s.minutes, at) for s in live) if c is not None), default=None)

        def behind(token: int) -> bool:
            held = self.cache.bars(token, "1m", session_start)
            return newest is not None and (not held or held[-1].ts + timedelta(minutes=1) < newest)
        await self._prefetch([(token, "1m", session_start) for _, token, _ in wanted if behind(token)], at, False, deadline)
        nifty_token = indexes.get("NIFTY")
        nifty = self.cache.bars(nifty_token, "1m", session_start) if nifty_token is not None else None
        # T-3165: the day and week trend reads the stored day candles (the morning's daily refresh), one small read a pass
        day_keys = {t.root: t.daily_key for t in index_list} if any(s.config["extras"]["day_week_trend"]["enabled"] for s in live) else {}
        stored = await asyncio.to_thread(self._daily_many, sorted(day_keys.values())) if day_keys else {}
        rows = []
        for root, token, is_index in wanted:
            expiries = [c.expiry for c in contracts.get(root, []) if c.expiry >= day]
            closed_days = [(b.session, float(b.close)) for b in stored.get(day_keys.get(root), [])] if root in day_keys else None
            rows.append(my_strategies.Row(root, is_index, my_strategies.series_of(
                self.cache.bars(token, "15m", warm_from), self.cache.bars(token, "1m", session_start), day),
                min(expiries).isoformat() if expiries else None, token, closed_days))
        if self._my_seen and next(iter(self._my_seen.values())).astimezone(IST).date() != day:
            self._my_seen.clear()
        signals, stats = await asyncio.to_thread(my_strategies.scan, settings, rows, nifty, at, self._my_seen)
        answers: dict[str, int] = {}
        for signal in signals:
            try:   # one signal's failure is that signal's alone
                status = str((await self.my_strategy_sink(signal)).get("status"))
            except Exception as exc:   # noqa: BLE001 - logged; its candle is not judged again today
                status = "failed"
                _log.warning("my_strategy_signal_failed family=%s symbol=%s error=%s", signal["family"], signal["symbol"],
                             type(exc).__name__, exc_info=True)
            answers[status] = answers.get(status, 0) + 1
        self.state["my_strategies"] = {"at": at.isoformat(), **stats, "answers": answers,
                                       "problems": list(settings.problems)}
        _log.info("my_strategies_pass symbols=%d judged=%d signals=%d no_data=%d failed=%d no_bars_today=%d answers=%s",
                  stats["symbols"], stats["judged"], stats["signals"], stats["no_data"], stats["failed"],
                  stats["no_bars_today"], answers)
        return self.state["my_strategies"]

    async def _tape_trial_quotes(self, contracts: list[Contract]) -> dict[str, str]:
        """T-2981 (owner decision 6 Nov 2026 05:40 IST): a trial idea has no inbox card, so no card quote prices its
        paper entry; only the recorded tape can (paper_ledger.entry_fill TAPE), and the stream's ticks alone never reach
        that tape. The waiting read (stream first, else one REST batch; live quotes only, nothing while the market is
        quiet) tapes what it got, so the fill is a recorded price only when a real quote existed then, otherwise it
        stays FALLBACK = MODELLED. Evidence only: nothing reads this answer to decide anything. -> {tradingsymbol:
        "recorded" or the reason} for the pass state. Never raises."""
        if not contracts:
            return {}
        answers = await liquidity.prefetch_contract_quotes([contract_payload(c) for c in contracts]) or {}
        out = {}
        for c in contracts:
            quote, why = answers.get(c.tradingsymbol.upper()) or (None, "no quote was returned")
            out[c.tradingsymbol] = "recorded" if quote else str(why)[:120]
        return out

    def _level_notices(self, symbol: str, root: str, prev, bars: list[Bar], at: datetime, params: dict, index_syms,
                       status_of: dict) -> list[dict]:
        """Finding 3: the inbox rows of this symbol's sides that first closed beyond their level, each once a session."""
        rows = []
        for side in ("CE", "PE"):
            told = (bars[0].session, root, side)
            first_id = stable_id("STAGED", root, side, bars[0].session, 1)
            if told in self._level_told or not first_sight.level_notice_due(symbol, index_syms, status_of.get(first_id)):
                continue
            row = first_sight.level_broken(symbol, root, prev, bars, side, params["staged"], at, max_entry_age_s(params))
            if row is not None:
                self._level_told.add(told)
                rows.append(row)
        return rows

    def _record_level_notices(self, rows: list[dict]) -> None:
        """Each notice's row once (the event id is one per session and side, so a restart adds nothing). A revised bar
        after a restart is the one way the same id comes back with other numbers: the stored row stays."""
        for row in rows:
            try:
                self.store.inbox.accept(**row)
            except (ValueError, sqlite3.Error) as exc:
                _log.warning("idea_level_notice_not_saved event_id=%s error=%s", row["event_id"], type(exc).__name__)

    def _record_near_misses(self, rows: list[tuple[str, dict]], at: datetime, today: date) -> None:
        """T-2040: append each index side's watch-rule near miss to the idea journal (a row only when the blocking
        condition changed). Recording only; a failed write is logged, never raised into the pass."""
        from ideas.ideas import journal
        for symbol, trace in rows:
            try:
                journal.record_near_miss(self.store, symbol, trace, at, today)
            except Exception:  # noqa: BLE001 - research record only: the pass carries on
                _log.warning("index_near_miss_record_failed symbol=%s side=%s", symbol, trace.get("side"), exc_info=True)

    def _card_failed(self, symbol: str, stage: str, exc: BaseException, today: date) -> None:
        """P3 (23 Oct 13:27-14:06: one NIFTY INDEX_PLAN ValueError aborted every fast pass for 39 minutes): one card's
        exception is recorded in ``state.card_errors`` (this pass) and counted; it is logged once per symbol, stage and
        error class per day. The card does nothing this pass (nothing saved, withdrawn or approvable: fail closed)."""
        if self._card_error_day != today:
            self._card_error_day, self._card_error_logged = today, set()
        reason = f"{stage}: {type(exc).__name__}: {exc}"[:300]
        errors = self.state.setdefault("card_errors", {})
        errors[symbol] = f"{errors[symbol]}; {reason}"[:600] if symbol in errors else reason
        self.state["card_errors_total"] = self.state.get("card_errors_total", 0) + 1
        key = (symbol, stage, type(exc).__name__)
        if key not in self._card_error_logged:
            self._card_error_logged.add(key)
            _log.warning("idea_card_failed symbol=%s stage=%s error=%s", symbol, stage, reason, exc_info=exc)

    async def _isolated(self, derived_by: dict[str, tuple[list[Idea], list[str]]], index: int, stage: str,
                        save, today: date) -> list[Idea]:
        """P3: save element ``index`` (0 = ideas, 1 = withdrawn ids) of every symbol in one call; when that call
        raises, again symbol by symbol, so only the failing symbol's card is dropped (stable ids: a repeat is a
        no-op). A dropped symbol is removed from ``derived_by``. Returns the ideas of the symbols left.
        Code review 23 Oct #4: a failure that is not about one card is the PASS's failure and is re-raised, so P4's
        fast-pass health counts it (DEGRADED) instead of a healthy-looking pass that saved nothing: an sqlite3
        OperationalError (locked, disk I/O, schema; no per-symbol retry, which would only cost N more transactions),
        or every per-symbol retry of two or more symbols failing. One card's IntegrityError stays that card's."""
        items = [x for parts in derived_by.values() for x in parts[index]]
        if items:
            try:
                await save(items)
            except sqlite3.OperationalError:   # locked, disk I/O, schema: the store, not one card
                raise
            except Exception as batch_exc:   # noqa: BLE001 - find the failing symbol(s) below
                tried, failed = 0, []
                for symbol in list(derived_by):
                    part = derived_by[symbol][index]
                    if not part:
                        continue
                    tried += 1
                    try:
                        await save(part)
                    except Exception as exc:   # noqa: BLE001 - this card does nothing this pass
                        failed.append((symbol, exc))
                if tried >= 2 and len(failed) == tried:
                    raise batch_exc
                for symbol, exc in failed:
                    self._card_failed(symbol, stage, exc, today)
                    derived_by.pop(symbol)
        return [i for ideas, _ in derived_by.values() for i in ideas]

    async def _withdraw(self, gone: list[str], now: datetime) -> None:
        if not gone:
            return
        withdrawn = await asyncio.to_thread(self.store.withdraw_ideas, gone, ABSENT_REASON, now)
        view = self.state.setdefault("timeliness", {})
        view["withdrawn_ideas"] = view.get("withdrawn_ideas", 0) + len(withdrawn)

    @staticmethod
    def _vanished_triggers(symbol: str, root: str, prev, bars: list[Bar], params: dict, now: datetime,
                           ideas_today: list[dict], profile=None) -> list[str]:
        """T-361 (H-002): stored PENDING / ACTIVE staged ideas of this underlying whose side no longer has any first
        stage (watchlist or immediate entry) on today's closed bars: the bar they were derived from did not close that
        way. Only the trigger is re-checked (not premiums or contracts), so a missing option series never withdraws.
        T-876: without a time-of-day volume profile the immediate path cannot be decided (unknown, not "gone"), so
        nothing of this underlying is withdrawn on that pass."""
        out = []
        if profile is None:
            return out
        for item in ideas_today:
            if item.get("symbol") != root or item.get("family") not in STAGED_SIDES \
                    or item.get("status") not in ("PENDING", "ACTIVE"):
                continue
            setup, signal = first_stage(symbol, prev, bars, STAGED_SIDES[item["family"]], params, now, profile)
            if setup is None and signal is None:
                out.append(item["idea_id"])
        return out

    async def _post_index_plan(self, prev, bars: list[Bar], today: date, params: dict,
                               contracts: list[Contract] | None = None) -> None:
        opening = [b for b in bars if b.ts.astimezone(IST).time() < index_plan.PLAN_AT]   # T-1528: one definition
        if len(opening) < index_plan.MIN_OPENING_BARS:
            return
        plan = index_levels(index_plan.INDEX_PLAN_SYMBOL, prev, opening, params["staged"], contracts, today)
        at = index_plan.plan_at(today)
        event_id = index_plan.index_plan_event_id(today)
        # T-1428 (live 23 Oct 13:27-14:10): the plan is recomputed every fast pass; after a restart its inputs (ATR, the
        # opening bars from history instead of the engine) can differ slightly, the inbox rejects a same-id row with
        # different content and the ValueError ended the WHOLE fast pass, every pass. The 09:30 card is a fact of its
        # moment: once recorded today it is left as it is (as the enforce path below always did).
        if await asyncio.to_thread(self.store.inbox.get, event_id) is not None:
            return
        if await asyncio.to_thread(backtest_gate.index_plan_policy) is None:   # off / advisory: exactly as before
            await asyncio.to_thread(lambda: self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                    title="INTRADAY LEVELS · NIFTY", message=render_index_levels(plan, at),
                                    payload={**plan, "session": today.isoformat()}, symbol="NIFTY",
                                    event_at=at.isoformat()))   # T-564: inbox write off the loop
            return
        # T-225 Batch 3 enforce, backtest_gate.index_plan: info_only (D4): the plan stays category INDEX_PLAN but is
        # INFO_ONLY (never pending, not approvable). A plan already recorded today (e.g. before a mode switch) is
        # left as it is rather than re-accepted with different content.
        if await asyncio.to_thread(self.store.inbox.get, event_id) is not None:
            return
        await asyncio.to_thread(lambda: self.store.inbox.accept(event_id=event_id, source="IDEAS", category="INDEX_PLAN",
                                title="INTRADAY LEVELS · NIFTY (information only)",
                                message=render_index_levels(plan, at),
                                payload={**plan, "session": today.isoformat(), "approval": "INFO_ONLY",
                                         "backtest_gate": backtest_gate.index_plan_marker()},
                                symbol="NIFTY", event_at=at.isoformat(), status="INFO_ONLY"))

    def _credentials_ready(self) -> bool:
        key, access = self.manager.zerodha_credentials()
        if not key or not access:
            self.state.update(error="Kite credentials unavailable; idea scanning paused")
            return False
        return True

    async def worker(self, beat: Callable[[], None] | None = None) -> None:
        """Daily scan after the close (or when stale), the fast loop (staged option entries) and, as its own task, the
        slow loop (equity 15m / intraday option 5m families). T-267: each fast pass starts ``bar_settle_s`` after a
        1-minute bar close (it used to sleep a fixed 15 s after a pass of up to 75 s, so a bar closing just after a
        pass started waited ~90 s for the next one); a pass that overran a close starts again at once.

        T-261: ``beat`` is the supervisor heartbeat. The fast loop beats before and after each pass and at least every
        30 s while it waits, so a hung scan or pass stops the beats and /health/ready reports the worker stale. The slow
        loop never beats (it must not mask a hung fast loop)."""
        beat = beat or (lambda: None)

        async def wait(seconds: float) -> None:
            remaining = max(0.0, seconds)
            beat()
            while remaining > 0:
                step = min(30.0, remaining)
                await clk.sleep(step)
                remaining -= step
                beat()

        slow = asyncio.create_task(self._slow_loop())
        self._watch_since = self.clock()   # P4: the stall clock starts with the worker
        try:
            while True:
                beat()
                await self._sweep_untracked()
                if not self._credentials_ready():
                    await wait(CREDENTIAL_RETRY_S)
                    continue
                try:
                    latest = await asyncio.to_thread(self.store.latest_scan)   # T-564: off the loop
                    if self.closes_reread_due(latest):   # T-3186: Kite's corrected closes, before the pre-open
                        await self.scan(reread_closes=True)
                        beat()
                    elif not latest or latest.get("as_of") != self.last_completed_session(self.clock()).isoformat():
                        await self.scan()
                        beat()
                    started = self.clock()
                    self.start_option_lane(started)   # T-3266: the options alert lane, its own task per close
                    await self._run_fast()
                    if self.state.get("state") != "FAILED":
                        self.state["error"] = None
                except Exception as exc:
                    self.state.update(error=f"{type(exc).__name__}: {exc}"[:300])
                    await wait(max(self.tuning.cycle_sleep_s, 30))
                    continue
                # the next pass starts on the first bar close after this one STARTED (+ settle): at once if this
                # pass overran that close, so an overrun never costs a whole minute
                due = next_bar_close(started, 1) + timedelta(seconds=self.tuning.bar_settle_s)
                await wait((due - self.clock()).total_seconds())
        finally:
            slow.cancel()

    async def _sweep_untracked(self) -> None:
        """T-1886: end untracked ideas at most every UNTRACKED_SWEEP_S, before the credentials check: the sweep needs
        no Kite, and off-market (weekend, holiday, no login) no pass runs that would otherwise end them."""
        if clk.monotonic() < self._sweep_due:
            return
        self._sweep_due = clk.monotonic() + UNTRACKED_SWEEP_S
        try:
            await self._end_untracked(self.clock())
        except Exception as exc:  # noqa: BLE001 - shown in state and logged; the worker loop keeps running
            _log.warning("idea_untracked_sweep_failed %s: %s", type(exc).__name__, exc)
            self.state.update(error=f"untracked sweep: {type(exc).__name__}: {exc}"[:300])

    async def _run_fast(self) -> int:
        """One fast pass with its P4 health bookkeeping: an exception counts one failure in a row (and is re-raised to
        the worker loop as before); a pass that returns resets the count and is the last completed pass."""
        try:
            created = await self.fast_pass()
        except Exception:
            self._fast_failures += 1
            self.state["fast_pass_failures"] = self._fast_failures
            raise
        self._fast_failures = 0
        self.state["fast_pass_failures"] = 0
        self._last_fast_done = self.clock()
        return created

    def fast_pass_degraded(self, now: datetime | None = None) -> dict | None:
        """P4: None when the fast pass is healthy, else why it is DEGRADED (the supervisor's ``ideas_fast_pass``
        check, read by /health/ready, /api/ideas/system/status and the watchdog): ``degraded_after`` failed passes in a
        row, or in session no pass completed for ``stall_s`` (counted from the last completed pass, or from the
        worker start when none has completed yet). Health only; nothing here changes an idea or a gate."""
        now = now or self.clock()
        if self._fast_failures >= self.tuning.degraded_after:
            return {"reason": f"{self._fast_failures} fast passes in a row failed",
                    "consecutive_failures": self._fast_failures, "error": self.state.get("error")}
        since = self._last_fast_done or self._watch_since
        if since is not None and self._live(now):
            idle = (now - since).total_seconds()
            if idle > self.tuning.stall_s:
                return {"reason": f"no fast pass completed for {round(idle)} s in session",
                        "seconds_since_pass": round(idle, 1), "error": self.state.get("error")}
        return None

    async def _slow_loop(self) -> None:
        minutes = max(1, round(self.tuning.slow_interval_s / 60))
        while True:
            started = self.clock()
            if self._credentials_ready():
                try:
                    await self.slow_pass()
                except Exception as exc:
                    self.state.update(error=f"slow pass: {type(exc).__name__}: {exc}"[:300])
            # T-267: start on the bar-close grid (default every 5-minute close, which includes the 15-minute ones)
            # instead of 300 s after the pass ended (a 150 s pass + 300 s pause = a 7.5-minute cycle, unaligned).
            # T-568: the next pass is due on the first close after this pass STARTED (+ settle), as in the fast loop:
            # a pass that overran a close starts again at once instead of skipping that close for a whole interval.
            due = next_bar_close(started, minutes) + timedelta(seconds=self.tuning.bar_settle_s)
            await clk.sleep(max(0.0, (due - self.clock()).total_seconds()))
