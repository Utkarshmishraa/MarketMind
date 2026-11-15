"""Idea state machine. Events are immutable and derived only from bars at or before their timestamp."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256

from ideas.ideas.equity import short_term_levels
from shared.contracts.daily_context import DailyContext
from shared.contracts.bar import Bar

# Labels only (2026-10-07 desk review item 4): the live desk is intraday-only with no overnight carry, so every label says
# whether the idea family is intraday or positional. The rules behind each horizon are unchanged.
HORIZONS = {"FLASH": "Flash Trade (POSITIONAL 0-10 days, NOT intraday)",
            "SHORT_TERM": "Short Term (POSITIONAL 1-3 months, NOT intraday)",
            # T-2348 (D-001 revised, owner 30 Oct 2026): the default plan is flat by the plan exit; carry is the
            # trader's own choice, never the card's plan
            "OPTION": "Options (intraday plan: flat by the plan exit; carrying overnight is your own choice)",
            # T-514 (SEBI circular 5 Jan 2024, Annexure 3 cl. 3: no naked short selling, delivery due at settlement):
            # a stock SELL is a cash short and is planned to square off the same session (ideas/cash_short.py).
            "INTRADAY": "Intraday cash short (square off the same session, never carried overnight)"}
INTRADAY_EXIT_LINE = ("🕒 The plan exits by the plan exit time (flat by the close). Carrying overnight is your own choice; "
                      "the stop does not protect against an opening gap.")
# T-2348 (D-001 revised, owner 30 Oct 2026 07:05): an ACTIVE option idea still open at the plan exit closes there with
# TIME_EXIT, reason PLAN_EXIT, at the close of the last bar ending by it (live == backtest: the same step_option).
PLAN_EXIT_REASON = "PLAN_EXIT"
HOLD_TO_NEXT_OPEN = "hold_to_next_open"   # T-3164, exit_state: this idea's plan is the next session's open, not the close
HOLD_UNTIL = "hold_until_session"         # T-3165, exit_state: the ISO session whose plan exit ends this idea's plan
# T-2802 (owner decision 12 Nov 2026): a multi-day stock idea whose card comes on the session's last bar has no bar left
# that day to fill at; it fills at the next session's open, labelled an overnight gap entry. An intraday idea (the cash
# short, and every option card: flat by the plan exit) keeps the same-day rule: no bar left, no fill.
OVERNIGHT_GAP_ENTRY = "overnight_gap_entry"   # exit_state: {price, at, label} of that open, once the walk reaches it
OVERNIGHT_GAP_BASIS = "OVERNIGHT_GAP_OPEN"    # the fill basis of such an entry (backtest and paper)
OVERNIGHT_GAP_LABEL = "overnight gap entry"
MULTI_DAY_HORIZONS = ("FLASH", "SHORT_TERM")
# owner 12 Nov 2026 (the options lane exit plan "close" in config/ideas.yaml, read by the lane, not here): exit_state, this idea is held to its entry
# session's F&O close (shared.session) instead of the plan exit; the stop and targets still apply
HOLD_TO_CLOSE = "hold_to_close"
# Used only when a caller's params lack the key: the conservative rule the user chose (T-053, 5 Oct 2026).
STOP_FIRST = "stop_first"
# user 8 Oct 2026 (market expert panel Q3, DECISION-LEDGER ~22:00): a hit flash stop closes the flash idea with its loss;
# a positional follow-up is a SEPARATE new idea of this family (own id, entry, stop, target, gates and approval). The
# family is deliberately not in config/strategies.yaml: the follow-on rule is untested (panel Quant), so the backtest
# gate reports it UNMAPPED and holds it when it enforces.
FOLLOWUP_FAMILY = "POSITIONAL_FOLLOWUP"
TRAILING_MODES = {"off", "apply"}  # notify-only is deliberately unsupported: see config/ideas.yaml exits.trailing


def stable_id(*parts: object) -> str:
    return sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


# T-1530: the one set of staged idea families (WATCHLIST -> IDEA -> ACTIVATED, ideas/ideas/staged.py); every other
# module imports it from here (guard: tests/ops/test_t1530_one_set_per_concept.py).
# T-1491: their events are keyed by stage name + the stage's bar time, not by list position. A staged idea is
# re-derived from the session's bars on every live pass and a re-derivation may gain or lose a stage (APPROACHING, live
# 23 Oct: "event_id already exists"); a positional id then renamed every later event.
STAGED_FAMILIES = frozenset({"STAGED_BREAKOUT", "STAGED_BREAKDOWN"})
# T-1886: an entered idea that no live pass can advance any more ends with this event, price None (no exit is known;
# ideas/service.py ended_untracked_ideas). Not an exit kind: the result stays unknown.
TRACKING_ENDED = "TRACKING_ENDED"


def instant_key(at: datetime) -> str:
    """One spelling per instant (an aware time in UTC), so a stored ISO time read back keys the same event."""
    return at.isoformat() if at.tzinfo is None else at.astimezone(timezone.utc).isoformat()


def event_id_for(idea_id: str, family: str, type_: str, at: datetime, index: int, earlier) -> str:
    """The id of an idea's event at position ``index`` (``earlier``: the idea's events before it). Positional for every
    family except STAGED_FAMILIES: there idea id + stage name + bar time, plus the count of earlier events of the
    same stage and time only when there is one, so ids never shift when an earlier stage is dropped or added. Events
    stored before T-1491 keep their positional ids (IdeaStore.adopt_stored_ids maps a derivation onto them)."""
    if family not in STAGED_FAMILIES:
        return stable_id(idea_id, type_, index)
    key = instant_key(at)
    same = sum(1 for e in earlier if e.type == type_ and instant_key(e.at) == key)
    return stable_id(idea_id, type_, "at", key, same) if same else stable_id(idea_id, type_, "at", key)


@dataclass(frozen=True)
class IdeaEvent:
    event_id: str
    idea_id: str
    type: str
    at: datetime
    price: float
    detail: dict


@dataclass
class Idea:
    idea_id: str
    kind: str                       # EQUITY | OPTION
    symbol: str
    side: str                       # BUY | SELL
    family: str
    horizon: str                    # FLASH | SHORT_TERM | OPTION | INTRADAY (T-514: stock SELL)
    entry: float
    entry_at: datetime
    stop: float
    targets: list[float]
    reasons: list[str]
    opened_session: date
    contract: dict | None = None
    underlying_invalidation: float | None = None
    score: float | None = None
    status: str = "ACTIVE"
    targets_hit: int = 0
    sessions_held: int = 0
    leg_entry: float | None = None
    realised_legs: list[dict] = field(default_factory=list)
    events: list[IdeaEvent] = field(default_factory=list)
    ambiguous_bars: int = 0
    notify: bool = True
    silent_events: set[str] = field(default_factory=set)
    annotations: dict[str, str] = field(default_factory=dict)
    # why an event was kept out of the inbox (policy.py): event_id -> {"reason", "cap"}; "*" = the whole idea (notify False)
    silent_reasons: dict[str, dict] = field(default_factory=dict)
    exit_state: dict = field(default_factory=dict)  # option exit management: initial stop, peak, trailing notices
    follows_idea_id: str | None = None  # a positional follow-up: the closed Flash idea it follows (a link, not a merge)
    score_parts: dict = field(default_factory=dict)   # T-1061: the setup score's parts (equity ideas); {} when unscored

    def emit(self, type_: str, at: datetime, price: float | None, **detail) -> IdeaEvent:
        # T-574: an unknown price (e.g. a WATCHLIST event with no option quote) stays None instead of crashing round()
        event = IdeaEvent(event_id_for(self.idea_id, self.family, type_, at, len(self.events), self.events),
                          self.idea_id, type_, at,
                          None if price is None else round(price, 2),
                          detail)
        self.events.append(event)
        return event

    def move_pct(self, price: float, reference: float | None = None) -> float:
        base = reference if reference is not None else self.entry
        sign = 1 if self.side == "BUY" else -1
        return round(sign * (price - base) / base * 100, 2)


def open_idea(**fields) -> Idea:
    idea = Idea(**fields)
    idea.leg_entry = idea.entry
    idea.emit("NEW_IDEA", idea.entry_at, idea.entry, horizon=idea.horizon, stop=idea.stop, targets=list(idea.targets),
              reasons=list(idea.reasons), underlying_invalidation=idea.underlying_invalidation, score=idea.score)
    return idea


def _bar_end(bar: Bar, minutes: int) -> datetime:
    return bar.ts + timedelta(minutes=minutes)


def ambiguous_rule(params: dict) -> str:
    """How a bar touching both the stop and the next target is counted (config `ambiguous_bar_rule`)."""
    rule = params.get("ambiguous_bar_rule", STOP_FIRST)
    if rule not in {STOP_FIRST, "open_heuristic"}:
        raise ValueError(f"Unknown ambiguous_bar_rule: {rule}")
    return rule


def stop_fill(stop: float, bar: Bar, buy: bool) -> float:
    """Exit price of a stop hit in ``bar`` (audit Q-008, same policy as backtest/outcomes.py): the stop, unless the bar
    OPENED beyond it (a gap through the stop), when the open is the first price available, the worse of the two. Targets
    are not treated this way: a gap through a target still books the target (conservative)."""
    return min(stop, bar.open) if buy else max(stop, bar.open)


def step_equity(idea: Idea, bar: Bar, minutes: int, prev_ctx: DailyContext, params: dict,
                can_convert: bool = True) -> list[IdeaEvent]:
    if idea.status != "ACTIVE":
        return []
    note_overnight_gap_entry(idea, bar)   # T-2802
    buy = idea.side == "BUY"
    target = idea.targets[0]
    stop_hit = bar.low <= idea.stop if buy else bar.high >= idea.stop
    target_hit = bar.high >= target if buy else bar.low <= target
    at = _bar_end(bar, minutes)
    if stop_hit and target_hit:
        idea.ambiguous_bars += 1
        if ambiguous_rule(params) == "open_heuristic":
            opened_beyond_target = bar.open >= target if buy else bar.open <= target
            stop_hit, target_hit = not opened_beyond_target, opened_beyond_target
        else:
            target_hit = False
    if target_hit:
        idea.status = "CLOSED"
        idea.realised_legs.append({"horizon": idea.horizon, "entry": idea.leg_entry, "exit": target,
                                   "return_pct": idea.move_pct(target, idea.leg_entry)})
        return [idea.emit("TARGET_HIT", at, target, return_pct=idea.move_pct(target), horizon=idea.horizon)]
    if not stop_hit:
        return []
    stop = stop_fill(idea.stop, bar, buy)    # audit Q-008: a bar that opens through the stop fills at its open
    leg = {"horizon": idea.horizon, "entry": idea.leg_entry, "exit": stop, "return_pct": idea.move_pct(stop, idea.leg_entry)}
    if idea.horizon == "FLASH" and params["equity"]["convert_on_flash_stop"] and can_convert:
        levels = short_term_levels(idea.side, stop, prev_ctx, params)
        idea_stop = idea.stop
        if levels:
            idea.realised_legs.append(leg)
            idea.horizon, idea.leg_entry, idea.sessions_held = "SHORT_TERM", stop, 0
            idea.targets, idea.stop = [levels[0]], levels[1]
            return [idea.emit("CONVERTED", at, stop, reason="FLASH_STOP_BREACHED", flash_leg_return_pct=leg["return_pct"],
                              flash_stop=idea_stop, new_target=levels[0], new_stop=levels[1],
                              trend_level=round(prev_ctx.ll20 if buy else prev_ctx.hh20, 2),
                              ema50=round(prev_ctx.ema50, 2))]
    idea.status = "CLOSED"
    idea.realised_legs.append(leg)
    return [idea.emit("STOP_HIT", at, stop, return_pct=idea.move_pct(stop), horizon=idea.horizon)]


def positional_followup(flash: Idea, bar: Bar, minutes: int, prev_ctx: DailyContext, params: dict) -> Idea | None:
    """A NEW Short Term idea after a Flash idea closed at its stop (config equity.positional_followup_on_flash_stop,
    which covers both the stop case and the time-limit case, see ``positional_followup_at_time_limit``).

    Created only when the switch is on, the Flash idea's last event is STOP_HIT and the daily trend is intact at the
    new entry (``short_term_levels``, the condition the old conversion used). Its entry is the close of the bar in
    which the stop traded (the next price known after the stop, not the old stop price); its own stop and target come
    from ``short_term_levels``. The Flash idea and its recorded loss are untouched. The caller routes the new idea
    through the same gates, notification rules and approval flow as any new idea."""
    if not flash.events or flash.events[-1].type != "STOP_HIT":
        return None
    return _followup(flash, bar.close, _bar_end(bar, minutes), bar.session, prev_ctx, params,
                     f"closed at its stop {flash.events[-1].price:,.2f}")


def positional_followup_at_time_limit(flash: Idea, ctx: DailyContext, at: datetime, params: dict) -> Idea | None:
    """A NEW Short Term idea after a Flash idea closed at its session time limit (TIME_EXIT, reason FLASH_TIME_LIMIT).

    Same switch and rules as ``positional_followup`` (user 9 Oct 2026: the time limit gets the stop-breach split). The
    entry is the session close the Flash idea exited at; the trend check uses that session's daily context (the
    condition the old in-place conversion used). The Flash idea and its recorded result are untouched."""
    if not flash.events or flash.events[-1].type != "TIME_EXIT" or flash.events[-1].detail.get("reason") != "FLASH_TIME_LIMIT":
        return None
    return _followup(flash, ctx.close, at, ctx.session, ctx, params,
                     f"closed at its {params['equity']['flash']['max_sessions']}-session time limit "
                     f"{flash.events[-1].price:,.2f}")


def _followup(flash: Idea, entry: float, entry_at: datetime, session: date, prev_ctx: DailyContext, params: dict,
              closed_how: str) -> Idea | None:
    if not params["equity"].get("positional_followup_on_flash_stop", False):
        return None
    if flash.horizon != "FLASH" or flash.status != "CLOSED":
        return None
    if flash.kind == "EQUITY" and flash.side == "SELL":
        return None   # T-514: a cash short is never followed by a positional (multi-session) short
    closed = flash.events[-1]
    levels = short_term_levels(flash.side, entry, prev_ctx, params)
    if levels is None:
        return None
    target, stop = levels
    buy = flash.side == "BUY"
    if not (stop < entry < target if buy else target < entry < stop):
        return None   # incoherent levels are never offered as a new idea
    trend_level = round(prev_ctx.ll20 if buy else prev_ctx.hh20, 2)
    idea = open_idea(idea_id=stable_id("EQUITY", flash.symbol, flash.side, FOLLOWUP_FAMILY, flash.idea_id),
                     kind="EQUITY", symbol=flash.symbol, side=flash.side, family=FOLLOWUP_FAMILY,
                     horizon="SHORT_TERM", entry=entry, entry_at=entry_at, stop=stop, targets=[target],
                     reasons=[f"daily {'uptrend' if buy else 'downtrend'} intact: EMA20/EMA50/EMA200 stacked, price "
                              f"{'above' if buy else 'below'} EMA50 {prev_ctx.ema50:,.2f} and the 20-session swing "
                              f"{'low' if buy else 'high'} {trend_level:,.2f}",
                              f"follows Flash idea {flash.idea_id}, {closed_how}"
                              f" ({closed.detail.get('return_pct', 0.0):+.2f}%)"],
                     opened_session=session, score=flash.score, follows_idea_id=flash.idea_id, score_parts=dict(flash.score_parts or {}))
    idea.events[0].detail.update(follows_idea_id=flash.idea_id, flash_entry=flash.entry, flash_stop=flash.stop,
                                 flash_loss_pct=closed.detail.get("return_pct"), trend_level=trend_level,
                                 ema50=round(prev_ctx.ema50, 2), flash_exit=closed.type,
                                 flash_exit_price=closed.price)
    return idea


def fills_next_open(kind: str | None, horizon: str | None) -> bool:
    """T-2802: an entry of this kind and horizon with no bar left in its session fills at the next session's open."""
    return kind == "EQUITY" and horizon in MULTI_DAY_HORIZONS


def on_last_bar(entry_at: datetime) -> bool:
    """T-2802: the card came when its session's continuous trading had ended (the last bar's close), so no bar of that
    session is left to fill at. False when the schedule does not know the day (nothing is decided on a guess)."""
    import shared.session
    day = _ist_day(entry_at)
    end = shared.session.load().close_time(day, "CM_CAS", any_day=True)
    if end is None:
        return False
    from shared.session import IST
    return entry_at >= datetime.combine(day, end, IST)


def note_overnight_gap_entry(idea: "Idea", bar: Bar) -> None:
    """T-2802: on the first bar of a later session, a multi-day stock idea that came on its session's last bar records
    that bar's open as its fill (exit_state OVERNIGHT_GAP_ENTRY), once; the paper ledger fills from it."""
    if (OVERNIGHT_GAP_ENTRY in idea.exit_state or not fills_next_open(idea.kind, idea.horizon)
            or _ist_day(bar.ts) <= _ist_day(idea.entry_at)):
        return
    memo = getattr(idea, "_last_bar_memo", None)   # one schedule read per idea and entry, not one per bar
    if memo is None or memo[0] != idea.entry_at:
        memo = (idea.entry_at, on_last_bar(idea.entry_at))
        idea._last_bar_memo = memo
    if not memo[1]:
        return
    idea.exit_state[OVERNIGHT_GAP_ENTRY] = {"price": float(bar.open), "at": bar.ts.isoformat(),
                                            "label": OVERNIGHT_GAP_LABEL}


def time_limit_sessions(horizon: str, params: dict) -> int:
    """Sessions an equity idea of ``horizon`` stays open at most, counting its entry session as 1: an INTRADAY cash
    short closes the session it opened (T-514); FLASH and SHORT_TERM close at the session close of ideas.yaml
    ``equity.flash`` / ``equity.short_term`` ``max_sessions``. The one source for the live time limit and the
    backtest's equity labelling horizon (T-1581)."""
    if horizon == "INTRADAY":
        return 1
    return int(params["equity"]["flash" if horizon == "FLASH" else "short_term"]["max_sessions"])


def close_session_equity(idea: Idea, ctx: DailyContext, at: datetime, params: dict,
                         can_convert: bool = True) -> list[IdeaEvent]:
    """Count held sessions; an idea at its time limit closes with TIME_EXIT at the session close (result recorded).

    User 9 Oct 2026 (same split as the stop breach, 8 Oct): a Flash idea at its time limit closes (reason
    FLASH_TIME_LIMIT); a positional follow-up is a separate new idea (``positional_followup_at_time_limit``). The old
    in-place conversion runs only behind the legacy switch equity.convert_on_flash_stop (shipped false)."""
    if idea.status != "ACTIVE":
        return []
    if idea.horizon == "INTRADAY":
        # T-514: the square-off bar should already have closed it (simulate.simulate_equity); if it is still open at
        # the session close (a missing square-off bar), it closes now and is marked late, never carried overnight.
        return intraday_square_off(idea, ctx.close, at, late=True)
    idea.sessions_held += 1
    limit = time_limit_sessions(idea.horizon, params)
    if idea.sessions_held < limit:
        return []
    if idea.horizon == "FLASH" and can_convert and params["equity"].get("convert_on_flash_stop", False):
        levels = short_term_levels(idea.side, ctx.close, ctx, params)
        if levels:
            leg = {"horizon": "FLASH", "entry": idea.leg_entry, "exit": ctx.close,
                   "return_pct": idea.move_pct(ctx.close, idea.leg_entry)}
            idea.realised_legs.append(leg)
            idea.horizon, idea.leg_entry, idea.sessions_held = "SHORT_TERM", ctx.close, 0
            idea.targets, idea.stop = [levels[0]], levels[1]
            return [idea.emit("CONVERTED", at, ctx.close, reason="FLASH_TIME_LIMIT",
                              flash_leg_return_pct=leg["return_pct"], new_target=levels[0], new_stop=levels[1],
                              trend_level=round(ctx.ll20 if idea.side == "BUY" else ctx.hh20, 2),
                              ema50=round(ctx.ema50, 2))]
    idea.status = "CLOSED"
    idea.realised_legs.append({"horizon": idea.horizon, "entry": idea.leg_entry, "exit": ctx.close,
                               "return_pct": idea.move_pct(ctx.close, idea.leg_entry)})
    reason = {"reason": "FLASH_TIME_LIMIT"} if idea.horizon == "FLASH" else {}
    return [idea.emit("TIME_EXIT", at, ctx.close, return_pct=idea.move_pct(ctx.close), horizon=idea.horizon, **reason)]


def intraday_square_off(idea: Idea, price: float, at: datetime, late: bool = False,
                        square_off_at: datetime | None = None, carried: bool = False) -> list[IdeaEvent]:
    """T-514: close an INTRADAY cash short at its planned square-off (TIME_EXIT, reason INTRADAY_SQUARE_OFF). ``price``
    is the close of the last bar ending at or before the square-off time; ``late`` marks a close at the session close
    because no such bar was available; ``carried`` marks a short found still open on a later session (flagged
    CARRIED_CASH_SHORT, closed at that session's first price)."""
    if idea.status != "ACTIVE":
        return []
    idea.status = "CLOSED"
    idea.realised_legs.append({"horizon": idea.horizon, "entry": idea.leg_entry, "exit": price,
                               "return_pct": idea.move_pct(price, idea.leg_entry)})
    extra = {"square_off_at": square_off_at.isoformat()} if square_off_at is not None else {}
    if carried:
        extra["flag"] = "CARRIED_CASH_SHORT"
    return [idea.emit("TIME_EXIT", at, price, return_pct=idea.move_pct(price), horizon=idea.horizon,
                      reason="INTRADAY_SQUARE_OFF", late=late or carried, carried=carried, **extra)]


def holds_overnight(exit_state: dict | None) -> bool:
    """T-3164 / T-3165: this idea's plan runs past the session it opened in."""
    return bool((exit_state or {}).get(HOLD_TO_NEXT_OPEN) or (exit_state or {}).get(HOLD_UNTIL))


def plan_exit_today(exit_state: dict | None, session: date) -> bool:
    """False while a plan held overnight has no exit on ``session``: nothing on a card may count down to one."""
    state = exit_state or {}
    if state.get(HOLD_TO_NEXT_OPEN) or state.get(HOLD_TO_CLOSE):   # held to the F&O close: no plan-exit countdown
        return False
    return not state.get(HOLD_UNTIL) or str(state[HOLD_UNTIL]) <= session.isoformat()


def plan_exit_time(params: dict, day: date) -> time | None:
    """T-2348: the plan exit on ``day`` when the default plan is flat by the close (ideas.yaml ``plan_exit.flat_by_close``),
    else None (carry). The time is the one plan exit (early_exit.yaml ``time_stop.last_exit_ist``, a shared.session
    anchor: INDEX.close, 15:15 since 3 Aug 2026), injected by ``params.load_params``; never a clock literal here.
    A day without the anchor gives None and the caller falls back to the session's last bar (fail closed: flat)."""
    import shared.session
    plan = params.get("plan_exit") or {}
    if not plan.get("flat_by_close"):
        return None
    return shared.session.resolve_time(plan["spec"], day)


def session_close_time(day: date) -> time | None:
    """Owner 12 Nov 2026 (hold to close): the F&O close of ``day`` from shared.session (the one session owner), None
    when the day has no verified F&O session (the caller then falls back as for a missing plan exit: fail closed)."""
    import shared.session
    return shared.session.load().close_time(day, "FO")


def _flat_applies(idea: Idea, params: dict) -> bool:
    plan = params.get("plan_exit") or {}
    if idea.exit_state.get(HOLD_UNTIL) or idea.exit_state.get(HOLD_TO_CLOSE):   # its own plan, whatever the default says
        return idea.status == "ACTIVE" and not idea.exit_state.get("carry")
    return (bool(plan.get("flat_by_close")) and idea.status == "ACTIVE" and not idea.exit_state.get("carry")
            and not idea.exit_state.get(HOLD_TO_NEXT_OPEN))


def _plan_cut(idea: Idea, params: dict) -> tuple[date, datetime | None]:
    """(entry session, its plan exit as an aware IST datetime or None when the day has no such anchor). Resolved once
    per idea and derivation (an attribute of this Idea object, never stored): step_option runs per bar. T-3165: a plan held
    for sessions reads the plan exit of its last session instead of the entry session's."""
    from shared.session import IST
    held = idea.exit_state.get(HOLD_UNTIL)
    key = (idea.entry_at, (params.get("plan_exit") or {}).get("spec"), held)
    memo = getattr(idea, "_plan_cut_memo", None)
    if memo is not None and memo[0] == key:
        return memo[1]
    day = date.fromisoformat(held) if held else _ist_day(idea.entry_at)
    cut_t = session_close_time(day) if idea.exit_state.get(HOLD_TO_CLOSE) and not held else plan_exit_time(params, day)
    value = (day, datetime.combine(day, cut_t, IST) if cut_t is not None else None)
    idea._plan_cut_memo = (key, value)
    return value


def _ist_day(at: datetime) -> date:
    from shared.session import IST
    return at.astimezone(IST).date() if at.tzinfo else at.date()


def _close_flat(idea: Idea, at: datetime, price: float, cut: datetime | None, basis: str) -> list[IdeaEvent]:
    idea.status = "CLOSED"
    return [idea.emit("TIME_EXIT", at, price, return_pct=idea.move_pct(price), horizon=idea.horizon,
                      reason=PLAN_EXIT_REASON, targets_hit=idea.targets_hit,
                      plan_exit_at=cut.isoformat() if cut is not None else None, basis=basis,
                      **({"held_until": idea.exit_state[HOLD_UNTIL]} if idea.exit_state.get(HOLD_UNTIL) else {}))]


def plan_exit(idea: Idea, bar: Bar, minutes: int, params: dict) -> list[IdeaEvent]:
    """T-2348: flat by the plan exit, before ``bar`` is stepped. A bar ending after the plan exit of the idea's entry
    session (or a bar of a later session) is never stepped: the idea closes at the close of the last bar that ended by
    the plan exit (``exit_state['plan_close']``), at the plan exit time; with no such bar, at this bar's open. [] when
    the bar is stepped normally (or the plan carries). T-3164: a plan held to the next open closes at the open of the first
    bar of a later session; the stop and targets stay in force until then."""
    if idea.status == "ACTIVE" and idea.exit_state.get(HOLD_TO_NEXT_OPEN) and _ist_day(bar.ts) > _ist_day(idea.entry_at):
        idea.status = "CLOSED"
        price = float(bar.open)
        return [idea.emit("TIME_EXIT", bar.ts, price, return_pct=idea.move_pct(price), horizon=idea.horizon,
                          reason=PLAN_EXIT_REASON, targets_hit=idea.targets_hit, plan_exit_at=None, next_open=True,
                          basis="the open of the first bar of the next session")]
    if not _flat_applies(idea, params):
        return []
    day, cut = _plan_cut(idea, params)
    later = _ist_day(bar.ts) > day
    if not later and (cut is None or _bar_end(bar, minutes) <= cut):
        return []
    last = idea.exit_state.get("plan_close")
    if last:
        return _close_flat(idea, cut or datetime.fromisoformat(last[0]), float(last[1]), cut,
                           "the close of the last bar that ended by the plan exit")
    return _close_flat(idea, max(bar.ts, cut) if cut else bar.ts, float(bar.open), cut,
                       "no bar ended by the plan exit: the first price after it")


def _plan_exit_after(idea: Idea, bar: Bar, minutes: int, params: dict) -> list[IdeaEvent]:
    """T-2348: after stepping ``bar``, remember its close as the plan-exit price, and close at it when the bar ends
    exactly at the plan exit (the last slot)."""
    if not _flat_applies(idea, params):
        return []
    end = _bar_end(bar, minutes)
    idea.exit_state["plan_close"] = (end.isoformat(), bar.close)
    _, cut = _plan_cut(idea, params)
    if cut is None or end != cut:
        return []
    return _close_flat(idea, end, bar.close, cut, "the close of the last bar that ended by the plan exit")


def step_option(idea: Idea, bar: Bar, minutes: int, params: dict, underlying: Bar | None = None) -> list[IdeaEvent]:
    """Purchased option premium: T1 moves the stop to cost, T2 to T1, T3 closes. T-2348: flat by the plan exit
    (``plan_exit``) unless the plan carries.

    Optional exit management (config `exits`) runs at the bar close when no target was hit in the bar; a stop
    it moves applies from the next bar. `underlying` is the same-minute underlying bar, when known.
    """
    if idea.status != "ACTIVE":
        return []
    flat = plan_exit(idea, bar, minutes, params)
    if flat:
        return flat
    at = _bar_end(bar, minutes)
    state = idea.exit_state
    state.setdefault("initial_stop", idea.stop)
    events: list[IdeaEvent] = []
    pending = idea.targets[idea.targets_hit] if idea.targets_hit < len(idea.targets) else None
    stop_hit = bar.low <= idea.stop
    if stop_hit and pending is not None and bar.high >= pending:
        idea.ambiguous_bars += 1
        if ambiguous_rule(params) == "open_heuristic":
            stop_hit = bar.open < pending
    if stop_hit:
        idea.status = "CLOSED"
        trailed = idea.targets_hit or idea.stop > state["initial_stop"]
        kind = "TRAILING_STOP_HIT" if trailed else "STOP_HIT"
        fill = stop_fill(idea.stop, bar, True)     # long premium; audit Q-008: a gap through the stop fills at the open
        return [idea.emit(kind, at, fill, return_pct=idea.move_pct(fill), targets_hit=idea.targets_hit)]
    while idea.targets_hit < len(idea.targets) and bar.high >= idea.targets[idea.targets_hit]:
        level = idea.targets[idea.targets_hit]
        idea.targets_hit += 1
        state["trail_level"] = level
        number = idea.targets_hit
        if number == len(idea.targets):
            idea.status = "CLOSED"
            events.append(idea.emit(f"TARGET_{number}_HIT", at, level, return_pct=idea.move_pct(level), final=True))
            break
        idea.stop = idea.entry if number == 1 else idea.targets[number - 2]
        events.append(idea.emit(f"TARGET_{number}_HIT", at, level, return_pct=idea.move_pct(level),
                                new_stop=idea.stop, final=False))
    state["peak"] = max(state.get("peak", idea.entry), bar.high)
    if idea.status == "ACTIVE" and not events:
        events += manage_exits(idea, bar, at, params.get("exits") or {}, underlying)
    return events + _plan_exit_after(idea, bar, minutes, params)


def manage_exits(idea: Idea, bar: Bar, at: datetime, rules: dict, underlying: Bar | None) -> list[IdeaEvent]:
    """Config-driven exits at a bar close: underlying invalidation, time stop, stop-to-cost and trailing stop."""
    state = idea.exit_state
    risk = idea.entry - state["initial_stop"]
    invalidation = rules.get("underlying_invalidation") or {}
    level = idea.underlying_invalidation
    if invalidation.get("enabled") and underlying is not None and level is not None and idea.contract:
        bearish = idea.contract.get("option_type") == "PE"
        if underlying.close >= level if bearish else underlying.close <= level:
            idea.status = "CLOSED"
            return [idea.emit("STOP_HIT", at, bar.close, return_pct=idea.move_pct(bar.close),
                              targets_hit=idea.targets_hit, reason="UNDERLYING_INVALIDATION",
                              underlying=round(underlying.close, 2), invalidation=level)]
    timer = rules.get("time_stop") or {}
    if timer.get("enabled") and idea.targets_hit == 0 and at - idea.entry_at >= timedelta(minutes=timer["minutes"]):
        idea.status = "CLOSED"
        return [idea.emit("TIME_EXIT", at, bar.close, return_pct=idea.move_pct(bar.close), horizon=idea.horizon,
                          reason="TIME_STOP", minutes=timer["minutes"])]
    if risk <= 0:
        return []
    candidates: list[tuple[float, str]] = []
    to_cost = rules.get("stop_to_cost") or {}
    if (to_cost.get("enabled") and idea.targets_hit == 0 and not state.get("at_cost")
            and state["peak"] >= idea.entry + to_cost["after_r"] * risk):
        state["at_cost"] = True
        candidates.append((idea.entry, "STOP_TO_COST"))
    trail = rules.get("trailing") or {}
    mode = trail.get("mode") or "off"
    if mode not in TRAILING_MODES:
        raise ValueError(f"exits.trailing.mode must be one of {sorted(TRAILING_MODES)}, not {mode!r}")
    # T-2844: a tracked leg still held past its final target (levels.trailing_step; an engine idea closes at it) keeps
    # trailing on the same rule, with no next target to stay below
    next_target = idea.targets[idea.targets_hit] if idea.targets_hit < len(idea.targets) else None
    if (mode == "apply" and state.get("notices", 0) < trail["max_notices"] and bar.high >= state["peak"]
            and (next_target is None or bar.high < next_target)
            and bar.high >= state.get("trail_level", idea.entry) + trail["step_r"] * risk):
        tick = trail["tick"]
        locked = min(math.floor((bar.high - trail["lock_r"] * risk) / tick + 1e-9) * tick, bar.high)
        if locked > idea.stop:
            state["notices"] = state.get("notices", 0) + 1
            state["trail_level"] = bar.high
            candidates.append((round(locked, 2), "TRAILING"))
    best = max(candidates, default=None)
    if best is None or best[0] <= idea.stop:
        return []
    previous, idea.stop = idea.stop, best[0]
    return [idea.emit("STOP_TRAILED", at, bar.close, new_stop=idea.stop, previous_stop=previous,
                      reason=best[1], peak=round(bar.high, 2), return_pct=idea.move_pct(bar.close),
                      next_target_number=idea.targets_hit + 1, next_target=next_target,
                      final_target=idea.targets[-1], locked_pct=idea.move_pct(idea.stop))]


def expiry_exit(idea: Idea, bar: Bar, minutes: int) -> list[IdeaEvent]:
    if idea.status != "ACTIVE":
        return []
    idea.status = "CLOSED"
    return [idea.emit("EXPIRY_EXIT", _bar_end(bar, minutes), bar.close, return_pct=idea.move_pct(bar.close))]
