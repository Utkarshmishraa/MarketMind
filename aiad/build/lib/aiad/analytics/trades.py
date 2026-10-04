"""Deterministic statistics over trade and decision records.

Numbers in this module come from code, never from a model. Every figure carries its sample size,
small samples are labelled instead of presented as findings, and a breakdown with too few trades is
flagged `insufficient_sample`. A model may later describe these facts but cannot create or change
them (the grounding validator in the intelligence layer enforces that).

Input mirrors MIA's Trade Tracker records (state, direction, entry/exit prices, pnl in points,
lot size); fields are optional because real exports are incomplete, and missing data is reported,
not guessed.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MIN_GROUP_TRADES = 5
# Tracker states that mean "the trade ended with an exit". Others are open or never entered.
CLOSED_STATES = frozenset({"CLOSED", "TARGET_HIT", "TARGET_1_HIT", "TARGET_2_HIT", "STOP_HIT"})
IST = timezone(timedelta(hours=5, minutes=30))
Z95 = 1.959963984540054


class TradeRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trade_id: str
    underlying: str = "NIFTY"
    direction: Literal["CE", "PE"] | None = None
    state: str = "CLOSED"
    mode: str | None = None
    entry_price: float | None = None
    exit_price: float | None = None
    pnl_points: float | None = None
    stop: float | None = None
    lot_size: int | None = Field(default=None, gt=0)
    opened_at: datetime | None = None
    closed_at: datetime | None = None
    regime: str | None = None
    setup_state: str | None = None


class Reliability(BaseModel):
    label: Literal["insufficient", "low", "moderate", "reasonable"]
    note: str


def reliability(n: int) -> Reliability:
    """How much weight a sample of n closed trades can bear. Thresholds are conventions, not proofs."""
    if n < 10:
        return Reliability(label="insufficient", note=f"{n} trades is too few to say anything about edge")
    if n < 30:
        return Reliability(label="low", note=f"{n} trades: results can swing widely on a few trades")
    if n < 100:
        return Reliability(label="moderate", note=f"{n} trades: indicative, still wide uncertainty")
    return Reliability(label="reasonable", note=f"{n} trades: usable sample, not proof of a lasting edge")


def wilson_interval(wins: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """95% Wilson score interval for a win rate; None when there are no trades."""
    if n <= 0:
        return None
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


class Stats(BaseModel):
    n_closed: int
    wins: int = 0
    losses: int = 0
    flat: int = 0
    win_rate: float | None = None
    win_rate_ci95: tuple[float, float] | None = None
    avg_win_points: float | None = None
    avg_loss_points: float | None = None
    payoff_ratio: float | None = None          # average win / average loss size
    expectancy_points: float | None = None     # mean points per trade
    expectancy_stderr: float | None = None
    median_points: float | None = None
    total_points: float | None = None
    profit_factor: float | None = None         # gross wins / gross losses; None if no losses
    max_drawdown_points: float | None = None   # largest peak-to-trough fall of cumulative points
    longest_losing_streak: int = 0
    avg_r: float | None = None                 # mean points / initial risk, where a stop is known
    r_trades: int = 0
    total_value: float | None = None           # points x lot size, where lot size is known
    reliability: Reliability


class Group(BaseModel):
    key: str
    stats: Stats
    insufficient_sample: bool


class TradeAnalytics(BaseModel):
    overall: Stats
    breakdowns: dict[str, list[Group]]
    excluded: dict[str, int]
    warnings: list[str]
    facts: dict[str, float | int | str | None]   # flat, citable values for narrative grounding


def _pnl(t: TradeRecord) -> float | None:
    if t.pnl_points is not None:
        return float(t.pnl_points)
    if t.entry_price is not None and t.exit_price is not None:
        return round(t.exit_price - t.entry_price, 4)  # bought options: profit is exit minus entry
    return None


def _stats(trades: list[tuple[TradeRecord, float]]) -> Stats:
    n = len(trades)
    pnls = [p for _, p in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    flat = n - len(wins) - len(losses)
    rel = reliability(n)
    if n == 0:
        return Stats(n_closed=0, reliability=rel)
    ci = wilson_interval(len(wins), n)
    avg_win = statistics.fmean(wins) if wins else None
    avg_loss = statistics.fmean(losses) if losses else None
    gross_loss = abs(sum(losses))
    cumulative, peak, max_dd, streak, longest = 0.0, 0.0, 0.0, 0, 0
    for p in pnls:  # callers pass trades in closing order
        cumulative += p
        peak = max(peak, cumulative)
        max_dd = max(max_dd, peak - cumulative)
        streak = streak + 1 if p < 0 else 0
        longest = max(longest, streak)
    r_values = [
        p / (t.entry_price - t.stop)
        for t, p in trades
        if t.entry_price is not None and t.stop is not None and t.entry_price > t.stop
    ]
    valued = [(t.lot_size, p) for t, p in trades if t.lot_size]
    return Stats(
        n_closed=n, wins=len(wins), losses=len(losses), flat=flat,
        win_rate=len(wins) / n, win_rate_ci95=ci,
        avg_win_points=avg_win, avg_loss_points=avg_loss,
        payoff_ratio=(avg_win / abs(avg_loss)) if avg_win is not None and avg_loss else None,
        expectancy_points=statistics.fmean(pnls),
        expectancy_stderr=(statistics.stdev(pnls) / math.sqrt(n)) if n >= 2 else None,
        median_points=statistics.median(pnls), total_points=sum(pnls),
        profit_factor=(sum(wins) / gross_loss) if gross_loss > 0 else None,
        max_drawdown_points=max_dd, longest_losing_streak=longest,
        avg_r=statistics.fmean(r_values) if r_values else None, r_trades=len(r_values),
        total_value=sum(lot * p for lot, p in valued) if valued else None,
        reliability=rel,
    )


def _hour_ist(t: TradeRecord) -> str | None:
    when = t.opened_at or t.closed_at
    if when is None:
        return None
    if when.tzinfo is None:
        return None  # naive timestamps are ambiguous; do not guess a timezone
    return f"{when.astimezone(IST).hour:02d}:00 IST"


_DIMENSIONS: dict[str, Callable[[TradeRecord], str | None]] = {
    "direction": lambda t: t.direction,
    "regime": lambda t: t.regime,
    "setup_state": lambda t: t.setup_state,
    "hour_ist": _hour_ist,
}


def analyze_trades(records: Iterable[TradeRecord | dict]) -> TradeAnalytics:
    parsed = [r if isinstance(r, TradeRecord) else TradeRecord.model_validate(r) for r in records]
    excluded: dict[str, int] = defaultdict(int)
    usable: list[tuple[TradeRecord, float]] = []
    for t in parsed:
        if t.state.upper() not in CLOSED_STATES:
            excluded["not_closed"] += 1
            continue
        pnl = _pnl(t)
        if pnl is None:
            excluded["no_outcome"] += 1
            continue
        usable.append((t, pnl))
    # Drawdown and streaks depend on order: use closing time where known, else the given order.
    far = datetime.max.replace(tzinfo=UTC)
    usable.sort(key=lambda tp: tp[0].closed_at if tp[0].closed_at and tp[0].closed_at.tzinfo else far)

    overall = _stats(usable)
    breakdowns: dict[str, list[Group]] = {}
    for name, key_of in _DIMENSIONS.items():
        buckets: dict[str, list[tuple[TradeRecord, float]]] = defaultdict(list)
        for pair in usable:
            key = key_of(pair[0])
            if key is None:
                excluded[f"no_{name}"] += 1
            else:
                buckets[key].append(pair)
        if buckets:
            breakdowns[name] = [
                Group(key=k, stats=_stats(v), insufficient_sample=len(v) < MIN_GROUP_TRADES)
                for k, v in sorted(buckets.items())
            ]

    warnings = [overall.reliability.note] if overall.reliability.label in {"insufficient", "low"} else []
    if excluded.get("not_closed"):
        warnings.append(f"{excluded['not_closed']} trade(s) not closed were excluded")
    if excluded.get("no_outcome"):
        warnings.append(f"{excluded['no_outcome']} closed trade(s) had no outcome data and were excluded")
    thin = [f"{d}={g.key}" for d, gs in breakdowns.items() for g in gs if g.insufficient_sample]
    if thin:
        warnings.append(
            f"{len(thin)} breakdown group(s) have fewer than {MIN_GROUP_TRADES} trades and are not findings"
        )

    facts: dict[str, float | int | str | None] = {
        "trades_closed": overall.n_closed, "wins": overall.wins, "losses": overall.losses,
        "win_rate_pct": _pct(overall.win_rate), "total_points": _r(overall.total_points),
        "expectancy_points": _r(overall.expectancy_points), "avg_win_points": _r(overall.avg_win_points),
        "avg_loss_points": _r(overall.avg_loss_points), "profit_factor": _r(overall.profit_factor),
        "max_drawdown_points": _r(overall.max_drawdown_points),
        "longest_losing_streak": overall.longest_losing_streak, "reliability": overall.reliability.label,
    }
    if overall.win_rate_ci95:
        facts["win_rate_ci95_low_pct"] = _pct(overall.win_rate_ci95[0])
        facts["win_rate_ci95_high_pct"] = _pct(overall.win_rate_ci95[1])
    return TradeAnalytics(
        overall=overall, breakdowns=breakdowns, excluded=dict(excluded), warnings=warnings, facts=facts
    )


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _pct(value: float | None) -> float | None:
    return None if value is None else round(value * 100, 1)
