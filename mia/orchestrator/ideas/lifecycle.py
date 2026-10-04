"""Idea state machine. Events are immutable and derived only from bars at or before their timestamp."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from hashlib import sha256

from orchestrator.ideas.equity import DailyContext, short_term_levels
from orchestrator.ideas.series import Bar

HORIZONS = {"FLASH": "Flash Trade (0-10 days)", "SHORT_TERM": "Short Term (1-3 months)",
            "OPTION": "Options (until targets, stop or expiry week)"}


def stable_id(*parts: object) -> str:
    return sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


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
    horizon: str                    # FLASH | SHORT_TERM | OPTION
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

    def emit(self, type_: str, at: datetime, price: float, **detail) -> IdeaEvent:
        event = IdeaEvent(stable_id(self.idea_id, type_, len(self.events)), self.idea_id, type_, at, round(price, 2),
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


def step_equity(idea: Idea, bar: Bar, minutes: int, prev_ctx: DailyContext, params: dict,
                can_convert: bool = True) -> list[IdeaEvent]:
    if idea.status != "ACTIVE":
        return []
    buy = idea.side == "BUY"
    target = idea.targets[0]
    stop_hit = bar.low <= idea.stop if buy else bar.high >= idea.stop
    target_hit = bar.high >= target if buy else bar.low <= target
    at = _bar_end(bar, minutes)
    if stop_hit and target_hit:
        idea.ambiguous_bars += 1
        opened_beyond_target = bar.open >= target if buy else bar.open <= target
        stop_hit = not opened_beyond_target
        target_hit = opened_beyond_target
    if target_hit:
        idea.status = "CLOSED"
        idea.realised_legs.append({"horizon": idea.horizon, "entry": idea.leg_entry, "exit": target,
                                   "return_pct": idea.move_pct(target, idea.leg_entry)})
        return [idea.emit("TARGET_HIT", at, target, return_pct=idea.move_pct(target), horizon=idea.horizon)]
    if not stop_hit:
        return []
    stop = idea.stop
    leg = {"horizon": idea.horizon, "entry": idea.leg_entry, "exit": stop, "return_pct": idea.move_pct(stop, idea.leg_entry)}
    if idea.horizon == "FLASH" and params["equity"]["convert_on_flash_stop"] and can_convert:
        levels = short_term_levels(idea.side, stop, prev_ctx, params)
        if levels:
            idea.realised_legs.append(leg)
            idea.horizon, idea.leg_entry, idea.sessions_held = "SHORT_TERM", stop, 0
            idea.targets, idea.stop = [levels[0]], levels[1]
            return [idea.emit("CONVERTED", at, stop, reason="FLASH_STOP_BREACHED", flash_leg_return_pct=leg["return_pct"],
                              flash_stop=stop, new_target=levels[0], new_stop=levels[1],
                              trend_level=round(prev_ctx.ll20 if buy else prev_ctx.hh20, 2),
                              ema50=round(prev_ctx.ema50, 2))]
    idea.status = "CLOSED"
    idea.realised_legs.append(leg)
    return [idea.emit("STOP_HIT", at, stop, return_pct=idea.move_pct(stop), horizon=idea.horizon)]


def close_session_equity(idea: Idea, ctx: DailyContext, at: datetime, params: dict,
                         can_convert: bool = True) -> list[IdeaEvent]:
    """Count held sessions; flash trades that reach their time limit convert (trend intact) or exit at the close."""
    if idea.status != "ACTIVE":
        return []
    idea.sessions_held += 1
    limit = params["equity"]["flash" if idea.horizon == "FLASH" else "short_term"]["max_sessions"]
    if idea.sessions_held < limit:
        return []
    if idea.horizon == "FLASH" and can_convert:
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
    return [idea.emit("TIME_EXIT", at, ctx.close, return_pct=idea.move_pct(ctx.close), horizon=idea.horizon)]


def step_option(idea: Idea, bar: Bar, minutes: int, params: dict) -> list[IdeaEvent]:
    """Purchased option premium: T1 moves the stop to cost, T2 to T1, T3 closes."""
    if idea.status != "ACTIVE":
        return []
    at = _bar_end(bar, minutes)
    events: list[IdeaEvent] = []
    pending = idea.targets[idea.targets_hit] if idea.targets_hit < len(idea.targets) else None
    stop_hit = bar.low <= idea.stop
    if stop_hit and pending is not None and bar.high >= pending:
        idea.ambiguous_bars += 1
        stop_hit = bar.open < pending
    if stop_hit:
        idea.status = "CLOSED"
        kind = "TRAILING_STOP_HIT" if idea.targets_hit else "STOP_HIT"
        return [idea.emit(kind, at, idea.stop, return_pct=idea.move_pct(idea.stop), targets_hit=idea.targets_hit)]
    while idea.targets_hit < len(idea.targets) and bar.high >= idea.targets[idea.targets_hit]:
        level = idea.targets[idea.targets_hit]
        idea.targets_hit += 1
        number = idea.targets_hit
        if number == len(idea.targets):
            idea.status = "CLOSED"
            events.append(idea.emit(f"TARGET_{number}_HIT", at, level, return_pct=idea.move_pct(level), final=True))
            break
        idea.stop = idea.entry if number == 1 else idea.targets[number - 2]
        events.append(idea.emit(f"TARGET_{number}_HIT", at, level, return_pct=idea.move_pct(level),
                                new_stop=idea.stop, final=False))
    return events


def expiry_exit(idea: Idea, bar: Bar, minutes: int) -> list[IdeaEvent]:
    if idea.status != "ACTIVE":
        return []
    idea.status = "CLOSED"
    return [idea.emit("EXPIRY_EXIT", _bar_end(bar, minutes), bar.close, return_pct=idea.move_pct(bar.close))]
