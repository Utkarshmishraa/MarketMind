"""T-3144 (OWNER DECISION 6 Nov 2026, docs/DECISIONS.md): the owner's named setups (config/my_strategies.yaml) as live alerts.

The owner approved these fully informed that nothing here beat the luck test: this overrides "certified first" for these families
only. Each alert and card says so in one plain line (``Settings.line``). Nothing here approves, sizes or orders anything, and no
family here is Ready, verified unless the one proof rule says so (card_readiness.type_proof: a family has no backtest row, so it
stays RESEARCH until the owner's rule moves it).

Detection: a pass in the ideas service on bars it already holds (why not the collector: docs/DECISIONS.md). The rule is the
research evaluator itself (shared.contracts.setup_evaluator, the same ``crossed``, Supertrend floor, volume-off-for-an-index and session-open
anchor), so a setup runs live as it was tested. This module is pure given the bars and the clock; ``IdeasService`` reads the bars.

* Closed candles only. Today's candles come from 1-minute bars, anchored on the session's real open (shared.session.fetch_start):
  a Muhurat open at 14:20 gives 14:20, 15:05 for 45 minutes. A symbol is judged only up to its own last closed minute, so a lagging
  series can never make a candle look closed without its last minute. Nothing after the candle's close is read.
* Earlier sessions come from closed 15-minute bars. A closed special session's first bar opens before its real open (the bar grid
  is anchored at 09:15), so it is moved onto that open.
* A data gap: a candle holding too few of its minutes goes to the route with ``gap_open`` true, which records and refuses it.
  Indicators with too few candles answer NO_DATA: no signal. Neither stops the pass; the next candle is judged as normal.
* One failed evaluation is logged and counted, and the pass goes on (test: a failed evaluation never blocks the pass).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

import yaml

import shared.session
from backtest import research_rules as rr   # T-3233: the one tier grader (standard library only at import)
from config_cache import load_yaml
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts import engine_bars
from shared.contracts import indicators as ind
from shared.contracts.kite_names import index_root

_log = logging.getLogger(__name__)
CONFIG_ENV = "MM_MY_STRATEGIES_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "my_strategies.yaml"
FAMILY_PREFIX = "MY_"
SOURCE = "MY_STRATEGY"
LIVE_STATUS = "live"
LIVE_HORIZONS = ("same_day", "next_open", "sessions")   # T-3164, T-3165: the plans a live idea can follow; the others run in Test a setup only
LIVE_HOLD_SESSIONS = (2, 3)   # T-3165: the owner's "monthly contract for 2-3 days"
MONTHLY = "monthly"           # T-3165, contract: the last expiry of its calendar month, after the plan's exit session
DETAIL_KEY = "my_strategy"
FAMILY = re.compile(r"^MY_[A-Z0-9_]{1,40}$")
NAME_LINE = "Strategy: "
WEIGHT_LINE = "Weight: "   # quant review 7 Nov: how much the evidence carries, in plain words; never a rank
# T-3233 (owner 8 Nov 2026: look for an edge, not 100 % accuracy): every row's grade is one of the research library's tiers, the app's one
# grader (backtest.research_rules tier_of / TIER_BASIS, T-3231): never a second definition here. T-3588: the grade is the library's own
# night tier (library_grade), the one the priority list ranks on; the setups file carries no grade (a row that still does is refused).
# A modelled premium is an upper bound and
# never makes an edge by itself. A label on the alert, the Desk and the card: it never sizes, gates or orders anything.
# T-3358 (12 Nov review: 94 of 116 lane alerts were My strategy rows, most NO EDGE): it orders only the Desk's rows inside
# one band and group (edge_rank): a NO EDGE row is still alerted, labelled and kept, below the Proven / Small edge ones.
GRADES = {rr.PROVEN: "Proven", rr.SMALL_EDGE: "Small edge", rr.NO_EDGE: "No edge yet"}
NOT_GRADED = "Not graded"
RETIRED_KEYS = frozenset({"grade", "grade_line"})   # T-3588: the hand-typed grade of the setups file, retired
NO_EDGE_WORD = GRADES[rr.NO_EDGE]
_EDGE_RANK = {GRADES[rr.PROVEN]: 0, GRADES[rr.SMALL_EDGE]: 1, NOT_GRADED: 2, GRADES[rr.NO_EDGE]: 3}


def edge_rank(word) -> int:
    """T-3358: a grade word's place on the Desk (0 Proven, 1 Small edge, 2 Not graded or unknown, 3 No edge yet). Pure."""
    return _EDGE_RANK.get(str(word or "").strip(), _EDGE_RANK[NOT_GRADED])
ATR_PERIOD = 14
ONE_MINUTE = timedelta(minutes=1)
SIDES = {1: "CE", -1: "PE"}
TOP_NUMBERS = {"max_signal_age_min": (1, 120), "run_minutes_after_close": (1, 14), "entry_until_minutes_before_exit": (0, 120),
               "warm_days": (7, 60), "min_minute_share": (0, 1), "stop_atr": (0.1, 10)}


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    family: str
    enabled: bool
    direction: int
    universe: str
    evidence: str
    backtest: dict
    config: dict                  # settings with live_settings over them, checked by setup_evaluator.validate_config
    live_note: str = ""           # what differs from the setup as tested, stated on its alerts
    watchlist: frozenset | None = None   # option roots watched; None: its whole group; empty: fires nothing
    stop_atr: float | None = None        # its own stop in ATR; None: the file's
    target_atr: float | None = None      # its own target in ATR; None: the route's targets stay
    min_days_to_expiry: int | None = None   # T-3168: its contract expires at least this many calendar days after entry; None: the route's
    contract: str | None = None   # T-3165: "monthly"; None: the route's nearest eligible expiry
    weight: str = ""              # a few plain words on how much the evidence carries, on its alerts and card; no ranking reads it

    @property
    def holds_to_next_open(self) -> bool:
        """T-3164: settings hold.horizon next_open: the live idea stays open overnight and ends at the next session's open."""
        return self.config["hold"]["horizon"] == "next_open"

    @property
    def hold_sessions(self) -> int | None:
        """T-3165: settings hold.horizon sessions: the live idea ends at the plan exit of the Nth session after its entry."""
        return self.config["hold"]["sessions"] if self.config["hold"]["horizon"] == "sessions" else None

    @property
    def holds_overnight(self) -> bool:
        return self.holds_to_next_open or self.hold_sessions is not None

    def exit_session(self, session: date) -> date:
        """The session its plan ends in, from the session owner."""
        day = session
        for _ in range(self.hold_sessions or (1 if self.holds_to_next_open else 0)):
            day = shared.session.next_session(day)
        return day

    @property
    def minutes(self) -> int:
        return self.config["timeframe_minutes"]


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    line: str = ""
    index_roots: tuple[str, ...] = ()
    max_signal_age_min: float = 15.0
    run_minutes_after_close: float = 4.0
    entry_until_minutes_before_exit: float = 5.0
    warm_days: int = 21
    min_minute_share: float = 0.5
    stop_atr: float = 1.0
    strategies: tuple[Strategy, ...] = ()
    problems: tuple[str, ...] = ()

    def by_family(self, family: str | None) -> Strategy | None:
        return next((s for s in self.strategies if s.family == family), None)

    def live(self) -> tuple[Strategy, ...]:
        return tuple(s for s in self.strategies if s.enabled) if self.enabled else ()


@dataclass(frozen=True)
class Row:
    """One symbol of a pass."""
    symbol: str                   # the option root (NIFTY, BANKNIFTY, a stock)
    is_index: bool
    bars: Sequence[Bar]           # series_of(...): closed sessions' 15-minute bars, then today's 1-minute bars
    expiry: str | None = None     # the root's nearest expiry, ISO date
    token: int | None = None
    closed_days: Sequence[tuple[date, float]] | None = None   # T-3165: (session, close) of the stored day candles, for a day and week trend


def _af():
    """The setup evaluator (shared.contracts.setup_evaluator), imported when a setup is read or judged: the store and the route's label reads stay light."""
    from shared.contracts import setup_evaluator
    return setup_evaluator


def is_mine(family: str | None) -> bool:
    """A My strategy family, also one no longer in the file: its open ideas are still followed to their exit."""
    return str(family or "").startswith(FAMILY_PREFIX)


def _over(base: dict, top: dict) -> dict:
    """``top``'s values over ``base``, group by group."""
    out = dict(base)
    for key, value in top.items():
        out[key] = _over(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def _min_days(raw: dict) -> int | None:
    days = raw.get("min_days_to_expiry")
    if days is not None and not (isinstance(days, int) and not isinstance(days, bool) and 1 <= days <= 90):
        raise ValueError("min_days_to_expiry: a whole number of days from 1 to 90, or absent")
    return days


def contracts_for(strategy: Strategy | None, contracts: Iterable, session: date) -> list:
    """T-3168: the contracts this setup may use: the route's own rule then picks among them. What was tested is what goes live.
    T-3165: a monthly row reads the last listed expiry of each calendar month, after the session its plan exits in. A stock option also
    has to finish the plan clear of its expiry week (options.same_day_exit_due, physical-settlement delivery margin): otherwise the
    plan the alert states would be closed early, so a hold that would run into that week takes the next month's contract. An index
    option settles in cash and has no such week."""
    from ideas.ideas.options import EXPIRY_WEEK_SESSIONS, sessions_to_expiry
    out = list(contracts)
    if strategy is None:
        return out
    if strategy.contract == MONTHLY:
        last: dict[tuple[int, int], date] = {}
        for c in out:
            last[(c.expiry.year, c.expiry.month)] = max(c.expiry, last.get((c.expiry.year, c.expiry.month), c.expiry))
        months, exit_day = set(last.values()), strategy.exit_session(session)
        out = [c for c in out if c.expiry in months and c.expiry > exit_day
               and (index_root(c.underlying) is not None or sessions_to_expiry(exit_day, c.expiry) >= EXPIRY_WEEK_SESSIONS)]
    days = strategy.min_days_to_expiry
    return out if days is None else [c for c in out if c.expiry >= session + timedelta(days=days)]


def _strategy(raw: dict) -> Strategy:
    """One row of the shared list. The direction and the group are its settings' own extras.direction and extras.who, so the
    research run and the live pass read one value. A live row must name its direction."""
    af = _af()
    key = str(raw["id"])
    family = FAMILY_PREFIX + re.sub(r"[^A-Z0-9]+", "_", key.upper())
    if not FAMILY.match(family):
        raise ValueError(f"id {key!r} gives the family {family!r}, not {FAMILY.pattern}")
    config = af.validate_config(_over(raw["settings"], raw.get("live_settings") or {}))
    extras = config["extras"]
    if not extras["direction"]["enabled"]:
        raise ValueError("a live setup needs extras.direction: breakout or breakdown")
    if raw["status"] == LIVE_STATUS and config["hold"]["horizon"] not in LIVE_HORIZONS:
        raise ValueError(f"a live setup holds {' or '.join(LIVE_HORIZONS)}, not {config['hold']['horizon']}")
    if raw["status"] == LIVE_STATUS and config["hold"]["horizon"] == "sessions" and config["hold"]["sessions"] not in LIVE_HOLD_SESSIONS:
        raise ValueError(f"a live setup holds {' or '.join(map(str, LIVE_HOLD_SESSIONS))} sessions, not {config['hold']['sessions']}")
    if raw.get("contract") not in (None, MONTHLY):
        raise ValueError(f"contract: {MONTHLY} or absent")
    if (typed := sorted(RETIRED_KEYS & set(raw))):   # T-3588: one grade source, the research library's night
        raise ValueError(f"{', '.join(typed)}: the research library grades each setup each night; the setups file carries no grade")
    plan = raw.get("exit_plan") or {}
    for name in ("stop_atr", "target_atr"):
        if plan.get(name) is not None and not (isinstance(plan[name], (int, float)) and 0.1 <= plan[name] <= 20):
            raise ValueError(f"exit_plan.{name}: a number from 0.1 to 20, or null")
    return Strategy(key, str(raw["name"]), family, raw["status"] == LIVE_STATUS, af.DIRECTIONS[extras["direction"]["side"]],
                    extras["who"]["kind"] if extras["who"]["enabled"] else "all", str(raw["evidence"]), dict(raw.get("backtest") or {}),
                    config, str(raw.get("live_note") or ""),
                    # any index name the alias owner knows (NIFTY BANK, BANKNIFTY) is its option root
                    None if raw.get("watchlist") is None else frozenset(index_root(r) or str(r).upper() for r in raw["watchlist"]),
                    plan.get("stop_atr"), plan.get("target_atr"), _min_days(raw), raw.get("contract"), str(raw.get("weight") or ""))


def _parse(raw: dict) -> Settings:
    numbers = {}
    for key, (low, high) in TOP_NUMBERS.items():
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"{key}: a number from {low} to {high}")
        numbers[key] = value
    line = str(raw["line"]).strip()
    if not line:
        raise ValueError("line: the plain line every alert states cannot be empty")
    problems, strategies, families = [], [], set()
    for item in raw.get("strategies") or []:
        key = item.get("id") if isinstance(item, dict) else item
        try:
            if item.get("status") != LIVE_STATUS:   # research runs only in Test a setup
                continue
            strategy = _strategy(item)
            if strategy.family in families:
                raise ValueError(f"family {strategy.family} is used twice")
            families.add(strategy.family)
            strategies.append(strategy)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:   # that strategy alone is left out
            problems.append(f"{key}: {exc}"[:300])
    roots = tuple(str(r).upper() for r in raw.get("index_roots") or ())
    return Settings(raw["enabled"] is True, line, roots, strategies=tuple(strategies), problems=tuple(problems), **numbers)


def load(path: Path | str | None = None) -> Settings:
    """The setups as the live pass reads them: the file (``parse_file``) with the owner's on / off switch of each setup laid
    over its live flag (T-3426, owner 13 Nov 2026: ideas.runtime_switches strategy.<FAMILY>; none stored outside the live
    service, so a research or replay run reads the file as it is)."""
    from ideas import runtime_switches
    return with_switches(parse_file(path), runtime_switches.strategy_on)


def with_switches(settings: Settings, on) -> Settings:
    """``settings`` with each setup's ``enabled`` = ``on(family, enabled)``. Pure given ``on``."""
    return replace(settings, strategies=tuple(replace(s, enabled=bool(on(s.family, s.enabled))) for s in settings.strategies))


def parse_file(path: Path | str | None = None) -> Settings:
    """The file as Settings. Unreadable or malformed: off (fails closed), the reason in ``problems``."""
    source = Path(path or os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG)
    try:
        settings = _parse(load_yaml(source) or {})
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        settings = Settings(problems=(f"{type(exc).__name__}: {exc}"[:300],))
    if settings.problems:
        _log.warning("my_strategies_config_problems problems=%s", "; ".join(settings.problems)[:800])
    return settings


# ── time ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def latest_close(minutes: int, at: datetime, schedule=None) -> datetime | None:
    """The close of the last candle of ``minutes`` closed by ``at``, counted from the session's real open; None before the first.
    T-3248: the grid is the one owner's (engine_bars.bucket_open, FETCH_START): the open of the candle holding ``at`` is
    the close of the one before it, and there is none before the first candle has closed."""
    local = at.astimezone(IST)
    close = engine_bars.bucket_open(local, minutes, engine_bars.FETCH_START, schedule)
    return close if close > shared.session.fetch_start(local.date(), schedule=schedule) else None


def due(settings: Settings, at: datetime, schedule=None) -> bool:
    """A live strategy's candle closed within the last ``run_minutes_after_close``: all other minutes this costs nothing.
    ``schedule``: an already loaded shared.session schedule (None: loaded here; the live lane passes its own)."""
    window = timedelta(minutes=settings.run_minutes_after_close)
    for strategy in settings.live():
        close = latest_close(strategy.minutes, at, schedule)
        if close is not None and at - close <= window:
            return True
    return False


def stock_close(day: date, schedule=None) -> datetime | None:
    """T-4042 (live 17 Nov 2026: the lane read 124 stocks' "late" minute bars after 15:15): the continuous close of an F&O
    stock's own segment (CM_CAS: 15:15 in the CAS era, then the closing auction) on ``day``. No stock candle after it is
    judged or waited for. The era's time of the date (``any_day``: a replay of recorded bars proves its session); None
    when no era covers the day (no cap)."""
    sched = schedule or shared.session.load()
    close = sched.close_time(day, "CM_CAS", any_day=True)
    return sched.at(day, close) if close is not None else None


def entry_window(settings: Settings, params: dict, day: date, strategy: Strategy | None = None) -> tuple[datetime, datetime] | None:
    """(the session's open, the last moment a candle's close may make an idea); None when the day cannot say (fails closed).
    T-3164, T-3165: a plan held overnight has no exit today, so it counts back from the F&O close instead of the plan exit."""
    from ideas.ideas.lifecycle import plan_exit_time
    from ideas.ideas.simulate import fo_close_at
    opened = shared.session.session_open_at(day, "CM_CAS")   # None on a day that is not a verified session
    try:
        cut = plan_exit_time(params, day)
        end = fo_close_at(day) if strategy is not None and strategy.holds_overnight else None
    except (KeyError, TypeError, ValueError):
        return None
    if opened is None or cut is None:
        return None
    end = end.astimezone(IST) if end is not None else datetime.combine(day, cut, IST)
    return opened.astimezone(IST), end - timedelta(minutes=settings.entry_until_minutes_before_exit)


# ── bars ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def series_of(closed_15m: Iterable[Bar], today_1m: Iterable[Bar], day: date, schedule=None) -> list[Bar]:
    """Closed sessions' 15-minute bars, then today's 1-minute bars, in time order. A closed session's bar that opens before that
    session's real open (the 09:15 grid against a Muhurat 14:20 open) is moved onto it, so its candles anchor as the session did.
    ``schedule``: an already loaded shared.session schedule (None: loaded per session; the live lane passes its own, so
    no schedule file is stat'ed on the event loop for every row and session)."""
    out: list[Bar] = []
    opens: dict[date, datetime] = {}
    for bar in sorted((b for b in closed_15m if b.session < day), key=lambda b: b.ts):
        day_of = bar.session
        if day_of not in opens:
            opens[day_of] = shared.session.fetch_start(day_of, schedule=schedule)
        opened = opens[day_of]
        out.append(bar if bar.ts >= opened else Bar(opened, bar.open, bar.high, bar.low, bar.close, bar.volume))
    out += sorted((b for b in today_1m if b.session == day), key=lambda b: b.ts)
    return out


# ── the pass ─────────────────────────────────────────────────────────────────────────────────────────────────────
def signal_id(family: str, symbol: str, side: str, cross_at: datetime, session: date) -> str:
    """One signal per cross and session: a setup that allows the cross some candles ago says it once, a running trend once a day."""
    return hashlib.sha256(f"{family}|{symbol}|{side}|{cross_at.isoformat()}|{session}".encode()).hexdigest()[:32]


def _condition(row: dict) -> dict:
    af = _af()
    value = row["value"] if isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool) else None
    return {"id": row["key"], "label": row["key"].replace("_", " "), "ok": True if row["state"] == af.PASS else None, "value": value}


def _signal(strategy: Strategy, row: Row, at_close: datetime, verdict: dict, memo: dict, settings: Settings) -> dict | None:
    """The route's signal of a candle that qualified, None when it has no ATR to place the stop."""
    af = _af()
    minutes = strategy.minutes
    view = af.KnownBars(row.symbol, row.bars, at_close, memo)
    candles = view.candles(minutes)
    last = candles[-1]
    atr = ind.atr(*af.hlc(candles), ATR_PERIOD)[-1]
    if atr is None or atr <= 0:
        return None
    side = SIDES[strategy.direction]
    start = verdict["conditions"][0]["value"]   # a crossover counts from its cross; mode running from the candle the trend began on
    since = start["candles_since_cross"] if "candles_since_cross" in start else start["age_candles"]
    cross_at = candles[-1 - since].ts
    held = sum(1 for b in view.bars if last.ts <= b.ts < last.ts + timedelta(minutes=minutes))
    day = at_close.astimezone(IST).date()
    gap = last.session == day and held < settings.min_minute_share * minutes
    stop = last.close - strategy.direction * (strategy.stop_atr or settings.stop_atr) * atr
    target = last.close + strategy.direction * strategy.target_atr * atr if strategy.target_atr else None
    if stop <= 0:
        return None
    return {"schema_version": 1, "source": SOURCE, "mode": "LIVE", "signal_id": signal_id(strategy.family, row.symbol, side, cross_at, day),
            "family": strategy.family, "family_status": "UNPROVEN", "calibrated": False, "symbol": row.symbol, "token": row.token,
            "side": side, "session": day.isoformat(),
            "trigger_bar": {"tf": f"{minutes}m", "ts_open": last.ts.isoformat(), "o": last.open, "h": last.high, "l": last.low,
                            "c": last.close, "v": last.volume or 0, "source": "BARS"},
            "trigger_close": last.close, "invalidation": round(stop, 2),
            **({"target_level": round(target, 2)} if target is not None and target > 0 else {}), "conditions": [_condition(c) for c in verdict["conditions"]],
            "config_hash": hashlib.sha256(json.dumps(strategy.config, sort_keys=True).encode()).hexdigest()[:16],
            "engine_version": "my-strategies-1", "gateway_mode": "submit",
            "data_quality": {"gap_open": bool(gap), "warm": True, "minutes_held": held}}


def scan(settings: Settings, rows: Iterable[Row], nifty: Sequence[Bar] | None, at: datetime,
         seen: dict[tuple[str, str], datetime], schedule=None) -> tuple[list[dict], dict]:
    """The signals of the candles that closed since this symbol and setup were last judged, and the pass's counts. ``seen``: the
    caller's (family, symbol) -> last candle close judged (a restart judges one candle again; the route's signal id repeats it).
    T-4042: a stock is judged only up to its own segment's continuous close (``stock_close``), never on a candle of the
    closing auction."""
    af = _af()
    live = settings.live()
    stats = {"symbols": 0, "judged": 0, "signals": 0, "no_data": 0, "failed": 0, "no_bars_today": 0, "by_family": {}}
    out: list[dict] = []
    day = at.astimezone(IST).date()
    stocks_end = stock_close(day, schedule)
    for row in rows:
        stats["symbols"] += 1
        if not row.bars or row.bars[-1].session != day:
            stats["no_bars_today"] += 1
            continue
        known_to = min(at, row.bars[-1].ts + ONE_MINUTE)   # a series that lags judges only what it has closed
        if not row.is_index and stocks_end is not None:
            known_to = min(known_to, stocks_end)
        memo: dict = {}
        for strategy in live:
            if strategy.universe != "all" and not af.who_matches(strategy.universe, _facts(row, strategy, known_to)):
                continue
            if strategy.watchlist is not None and row.symbol.upper() not in strategy.watchlist:
                continue
            try:
                close = latest_close(strategy.minutes, known_to)
                if close is None or seen.get((strategy.family, row.symbol)) == close:
                    continue
                seen[(strategy.family, row.symbol)] = close
                stats["judged"] += 1
                verdict = af.evaluate_idea(_facts(row, strategy, close), row.bars, strategy.config, nifty, memo)
                if verdict["verdict"] == af.UNKNOWN:
                    stats["no_data"] += 1
                if verdict["verdict"] != af.QUALIFIES:
                    continue
                signal = _signal(strategy, row, close, verdict, memo, settings)
                if signal is not None:
                    out.append(signal)
                    stats["signals"] += 1
                    stats["by_family"][strategy.family] = stats["by_family"].get(strategy.family, 0) + 1
            except Exception as exc:   # one setup on one symbol does nothing this candle; the pass carries on
                stats["failed"] += 1
                _log.warning("my_strategy_evaluation_failed family=%s symbol=%s error=%s", strategy.family, row.symbol,
                             type(exc).__name__, exc_info=True)
    return out, stats


def signal_points(strategy: Strategy, bars: Sequence[Bar], at: datetime, since: datetime) -> list[dict] | None:
    """T-3842: this setup's own signal condition on each of its closed candles after the signal's candle (``since``: that
    candle's close), oldest first: {at, gap, ref, words}, ``gap`` = direction x (fast average - slow average) on the
    evaluator's own candles and averages (> 0: the fast is still on the idea's side), ``ref`` the slow average. A series
    that lags is judged only up to its last closed minute (as ``scan``). None: the setup has no intraday average to
    re-read (ema mode off). The one hysteresis rule over the points is option_lane.signal_hold.walk. Pure."""
    from ideas.clock import ist_hhmm
    af = _af()
    ema = strategy.config["ema"]
    if ema["mode"] == "off":
        return None
    if not bars:
        return []
    known_to = min(at, bars[-1].ts + ONE_MINUTE)
    minutes = strategy.minutes
    candles = af.KnownBars(f"recheck:{strategy.family}", bars, known_to, {}).candles(minutes)
    closes = [c.close for c in candles]
    kind, fast_n, slow_n = ema["average"], ema["fast"], ema["slow"]
    fast, slow = af.average_line(kind, closes, fast_n), af.average_line(kind, closes, slow_n)
    back = "under" if strategy.direction > 0 else "over"
    out = []
    for candle, f, s in zip(candles, fast, slow):
        end = candle.ts + timedelta(minutes=minutes)
        if end <= since or f is None or s is None:
            continue
        out.append({"at": end, "gap": strategy.direction * (f - s), "ref": s,
                    "words": f"signal gone: {kind} {fast_n} {f:,.1f} back {back} {kind} {slow_n} {s:,.1f} at the"
                             f" {ist_hhmm(end)} close"})
    return out


def _facts(row: Row, strategy: Strategy, at: datetime):
    return _af().IdeaFacts(idea_id=f"{strategy.family}:{row.symbol}", symbol=row.symbol, direction=strategy.direction, at=at,
                        is_index=row.is_index, expiry=row.expiry, closed_days=row.closed_days)


# ── what an idea carries ─────────────────────────────────────────────────────────────────────────────────────────
def detail_of(strategy: Strategy, line: str, graded: dict | None = None) -> dict:
    """Stamped on the idea's first event: the card, the alert and the ledger's reader name it from here. ``graded``: the setup's
    library_grade now (T-3588: the one grade, the priority list's); None or empty: not graded."""
    g = graded or {}
    return {"id": strategy.id, "family": strategy.family, "name": strategy.name, "line": line, "note": strategy.live_note, "weight": strategy.weight,
            "grade": g.get("grade") or "", "grade_word": g.get("word") or "", "grade_line": g.get("line") or ""}


def grade_label(word: str | None, line: str | None) -> str:
    """T-3233: "Small edge: <its record>", the one way a grade is said; "" when the row is not graded."""
    return f"{word}: {line}" if word and line else ""


def alert_lines(detail: dict | None) -> list[str]:
    """The plain lines of an alert of this idea: the owner's one line, the setup's name, its grade with its record (T-3233), its
    weight, what differs live."""
    if not isinstance(detail, dict) or not detail.get("line"):
        return []
    graded = grade_label(detail.get("grade_word"), detail.get("grade_line"))
    return [str(detail["line"]), f"{NAME_LINE}{detail.get('name') or detail.get('family')}",
            *([graded] if graded else []),
            *([f"{WEIGHT_LINE}{detail['weight']}"] if detail.get("weight") else []),
            *([str(detail["note"])] if detail.get("note") else [])]


def name_in_lines(lines: Iterable[str] | None) -> str | None:
    """The setup's name from an alert's stored plain lines."""
    for text in lines or ():
        if str(text).startswith(NAME_LINE):
            return str(text)[len(NAME_LINE):]
    return None


@dataclass
class Forward:
    """One setup's forward record, from the paper ledger's rows."""
    trades: int = 0
    wins: int = 0
    net_r: list = field(default_factory=list)
    rupees: float = 0.0
    sessions: set = field(default_factory=set)
    unpriced: int = 0
    timed: list = field(default_factory=list)   # (when, net R), for the record's two halves in time order
    by_market: dict = field(default_factory=dict)   # T-3205: market type at entry -> [net R]

    def t(self) -> float | None:
        """Mean net R over its standard error; None under two trades or with no spread."""
        n = len(self.net_r)
        if n < 2:
            return None
        mean = sum(self.net_r) / n
        sd = (sum((x - mean) ** 2 for x in self.net_r) / (n - 1)) ** 0.5
        return round(mean / (sd / n ** 0.5), 2) if sd > 0 else None

    def halves(self) -> list[float] | None:
        """Mean net R of the earlier and the later half of its trades; None under two trades."""
        ordered = [r for _, r in sorted(self.timed, key=lambda x: x[0])]
        if len(ordered) < 2:
            return None
        cut = len(ordered) // 2
        return [round(sum(part) / len(part), 3) for part in (ordered[:cut], ordered[cut:])]


def profit_factor(net_r: Iterable[float]) -> float | None:
    """Gross net-R of the winning trades over the gross net-R of the losing ones (after costs); None with no losing trade."""
    gain = sum(x for x in net_r if x > 0)
    loss = -sum(x for x in net_r if x < 0)
    return round(gain / loss, 2) if loss > 0 else None


def forward_results(rows: Iterable[dict]) -> dict[str, dict]:
    """{family: {trades, wins, win_pct, mean_net_r, net_rupees, profit_factor, sessions, unpriced, t, halves}} over LIVE paper rows of My strategy
    families. A row priced with no recorded quote (MODELLED) is counted apart, never in the result. Counts only; the numbers are the
    ledger's."""
    from ideas import paper_scores
    from shared.contracts.provenance import counts_as_paper_proof
    kept: dict[str, Forward] = {}
    for row in rows:
        family = row.get("family")
        if not is_mine(family) or row.get("provenance") != paper_scores.LIVE:
            continue
        one = kept.setdefault(family, Forward())
        priced = row.get("net_r") is not None and row.get("net_rupees_1_lot") is not None
        if not priced or not counts_as_paper_proof(paper_scores.proof_provenance(row)):
            one.unpriced += 1
            continue
        one.trades += 1
        one.wins += row["net_r"] > 0
        one.net_r.append(row["net_r"])
        one.rupees += row["net_rupees_1_lot"]
        one.sessions.add(row.get("session"))
        one.timed.append((str(row.get("exit_at") or row.get("session") or ""), row["net_r"]))
        one.by_market.setdefault(market_of_label(row.get("regime_label")), []).append(row["net_r"])
    return {family: {"trades": f.trades, "wins": f.wins, "win_pct": round(100 * f.wins / f.trades, 1) if f.trades else None,
                     "mean_net_r": round(sum(f.net_r) / f.trades, 3) if f.trades else None, "net_rupees": round(f.rupees),
                     "profit_factor": profit_factor(f.net_r),
                     "sessions": len(f.sessions), "unpriced": f.unpriced, "t": f.t(), "halves": f.halves(),
                     "by_market": {k: {"trades": len(v), "wins": sum(1 for x in v if x > 0), "mean_net_r": round(sum(v) / len(v), 3)}
                                   for k, v in sorted(f.by_market.items())}} for family, f in kept.items()}


def nightly_of(family: str, view: dict | None = None) -> dict:
    """T-3244: the row's nightly backtest figure from the research rule library (its row is named by the family, backtest/studies/
    research_rules.yaml): {state, session, built_at, tier, n, win_pct, mean_net_pct, t, forward_n, reason}. RESEARCH, on the underlying
    after costs; a label beside the grade, never a gate. UNAVAILABLE with the reason when the night has not run or the row cannot run."""
    body = rr.view() if view is None else view
    if body.get("state") != "OK":
        return {"state": "UNAVAILABLE", "reason": body.get("reason") or "the research rules have not run yet"}
    rule = next((r for r in body.get("rules") or [] if r.get("name") == family), None)
    if rule is None:
        return {"state": "UNAVAILABLE", "reason": f"{family} is not in the research rule library yet"}
    out = {"state": rule.get("state"), "session": body.get("session"), "built_at": body.get("built_at"), "reason": rule.get("reason"),
           "survivorship": survivorship_of(rule, body)}
    key, line = next(iter((rule.get("tiers") or {}).items()), (None, None))
    if rule.get("state") in ("OK", "WAITING_BUDGET") and line:
        p, f = line.get("primary") or {}, line.get("forward") or {}
        market = ((rule.get("lines") or {}).get(key) or {}).get("market") or {}
        out.update({"tier": line.get("tier"), "n": p.get("n"), "win_pct": p.get("win_pct"), "mean_net_pct": p.get("mean"), "t": p.get("t"),
                    "forward_n": f.get("n"), "span": (rule.get("development") or {}).get("span"),
                    "by_market": {market_of_label(k): {"n": m.get("n"), "mean_net_pct": m.get("mean"), "t": m.get("t"), "win_pct": m.get("win_pct")}
                                  for k, m in sorted(market.items()) if isinstance(m, dict)}})
    return out


# ── T-3205 (owner 7 Nov 2026: "perform similar in uptrend, downtrend and sideways"): each setup's record split by market type ─────────
# A labelled tilt, UNCALIBRATED: it never switches a setup off, ranks, sizes, gates or changes which alerts fire. The backtest cell is the
# research library's own split of the row's primary line (backtest.research_rules.score ``market``: the one backtest regime label, NIFTY's
# daily trend as of the previous close, T-3346, in these words through market_of_label); the live cell is the paper ledger's regime_label, the canonical regime stored on the entry event (the vocabulary the
# options lane router reads, qualify.REGIME_WORDS). The two are different readings of the market and are said apart, never mixed.
MARKETS = ("up", "sideways", "down")
MARKET_OF_LABEL = {"TREND_UP": "up", "TREND_DOWN": "down", "RANGE": "sideways"}
TILT_HOLDS, TILT_UNCLEAR, TILT_LOSES = "holds up", "not clear", "loses"
TILTS = (TILT_LOSES, TILT_UNCLEAR, TILT_HOLDS)
TILT_LABEL = "UNCALIBRATED"
TILT_BASIS = (f"By market type, {TILT_LABEL}: a label, never a gate. Backtest: the nightly research figure split by NIFTY's daily trend up to "
              f"the signal day; a type holds up with {rr.MIN_N} or more trades, a mean above zero and t {rr.EDGE_T:g} or more, loses with "
              f"{rr.MIN_N} or more and a mean at or below zero, otherwise not clear (no multiple-test adjustment: hence uncalibrated). "
              f"Live: paper trades with a recorded quote, by the market type stored at entry; {rr.MIN_N} or more with a mean at or below "
              "zero lower the tilt one step; the live record alone never raises it.")


# T-3500 (review 13 Nov 2026): the research library grades a stock rule on TODAY's F&O list for every past date while
# backtest.yaml fo_membership.research_rules is off (the dated history covers Jan 2018 onward, T-3524; development starts June 2016, so it is not on yet):
# stocks that left F&O are missing and the ones that joined late are read back in time. Every tilt of such a row says so.
SURVIVORSHIP_WORDS = ("Stocks: graded on today's F&O list for every past date (survivorship: stocks that left F&O are missing), "
                      "so a stock figure may read better than it was.")
POINT_IN_TIME = "POINT_IN_TIME_FO_MEMBERSHIP"   # backtest.research_rules Data.fo_basis()["basis"] when the switch is on


def survivorship_of(rule: dict, body: dict) -> bool:
    """True when ``rule`` reads F&O stocks and the night's stock universe was not the dated F&O membership (T-3448)."""
    if "FNO_STOCKS" not in (rule.get("universe") or ()):
        return False
    basis = body.get("fo_stock_universe")
    return not (isinstance(basis, dict) and basis.get("basis") == POINT_IN_TIME)


def market_of_label(label: str | None) -> str:
    """The market type word of a canonical regime label (TREND_UP / TREND_DOWN / RANGE); anything else is "unknown", never guessed."""
    return MARKET_OF_LABEL.get(str(label or ""), "unknown")


def _cell_tilt(bt: dict | None, live: dict | None) -> str:
    n, mean, t = (bt or {}).get("n") or 0, (bt or {}).get("mean_net_pct"), (bt or {}).get("t")
    tilt = TILT_UNCLEAR
    if n >= rr.MIN_N and mean is not None:
        tilt = TILT_LOSES if mean <= 0 else TILT_HOLDS if t is not None and t >= rr.EDGE_T else TILT_UNCLEAR
    lm = (live or {}).get("mean_net_r")
    if int((live or {}).get("trades") or 0) >= rr.MIN_N and lm is not None and lm <= 0 and tilt != TILT_LOSES:
        tilt = TILTS[TILTS.index(tilt) - 1]
    return tilt


def market_tilt(forward: dict | None, nightly: dict | None) -> dict:
    """T-3205: {label, basis, cells: [{market, tilt, backtest, live}], line}: one cell per market type (up, sideways, down), the backtest
    cell from ``nightly_of``'s ``by_market``, the live cell from ``forward_results``'s ``by_market``. Pure; a label only."""
    bt_all, live_all = (nightly or {}).get("by_market") or {}, (forward or {}).get("by_market") or {}
    cells, parts = [], []
    for m in MARKETS:
        bt, live = bt_all.get(m), live_all.get(m)
        tilt = _cell_tilt(bt, live)
        cells.append({"market": m, "tilt": tilt, "backtest": bt, "live": live})
        bt_said = (f"backtest {bt['mean_net_pct']:+.3f} % on {bt['n']}" + (f", t {bt['t']:.1f}" if bt.get("t") is not None else "")
                   if bt and bt.get("n") and bt.get("mean_net_pct") is not None else "backtest none")
        live_said = (f"live {live['mean_net_r']:+.3f} R on {live['trades']}" if live and live.get("trades") else "live none yet")
        parts.append(f"{m}: {tilt} ({bt_said}; {live_said})")
    basis = TILT_BASIS + (" " + SURVIVORSHIP_WORDS if (nightly or {}).get("survivorship") else "")
    return {"label": TILT_LABEL, "basis": basis, "cells": cells,
            "line": f"By market type ({TILT_LABEL}, a label): " + "; ".join(parts) + "."}


def library_view() -> dict:
    """The research rule library's latest night (backtest.research_rules.view: parsed once per file state), the one grader
    ``nightly_of`` and ``library_grade`` read."""
    return rr.view()


def library_grade(nightly: dict | None, forward: dict | None) -> dict:
    """Committee review 13 Nov 2026, action 1, and T-3588: THE grade of a setup, on its alert, the Desk, the card, the night's record
    and the priority lane. The research library's own tier for the row (``nightly_of``: the one grader, backtest.research_rules) joined
    to the forward record (paper trades with a recorded quote, after costs) by the library's walk-forward rule (_joined): a forward
    record of rr.MIN_N or more trades with a mean at or below zero lowers it one tier; the forward record alone never raises it. A row
    the library has not scored has no grade (""), never an assumed one. A label: it never switches a row off, sizes or gates anything.
    {grade, word, label, forward, moved, line, t}: ``label`` "<word>: <line>", ``line`` the library's record, ``t`` the library's t
    (it orders two setups on one bet)."""
    n = nightly or {}
    tier = n.get("tier") if n.get("state") in ("OK", "WAITING_BUDGET") else None
    if tier not in GRADES:
        return {"grade": "", "word": "", "label": "", "forward": "", "moved": False, "line": "", "t": None}
    mean, t = n.get("mean_net_pct"), n.get("t")
    line = (f"research library ({n.get('session') or 'last night'}): {n.get('n') or 0} signals, "
            f"{'mean not known' if mean is None else f'{mean:+.3f} % a trade'} after costs, t {'not known' if t is None else f'{t:.1f}'}")
    return {**_joined(tier, line, forward), "line": line, "t": t}


def _joined(base: str, grade_line: str, forward: dict | None) -> dict:
    """The one join of the library's tier and its forward record (library_grade's rule). Pure."""
    out = {"grade": base, "word": GRADES.get(base, ""), "label": grade_label(GRADES.get(base), grade_line), "forward": "", "moved": False}
    if not base:
        return out
    f = forward or {}
    trades = int(f.get("trades") or 0)
    if trades < rr.MIN_N:
        out["forward"] = (f"Going forward: {trades} trade{'' if trades == 1 else 's'} with a recorded quote; "
                          f"{rr.MIN_N} are needed before that record can move the grade.")
        return out
    mean, t, halves = f.get("mean_net_r"), f.get("t"), f.get("halves") or [None, None]
    said = lambda x: "not known" if x is None else f"{x:+.3f} R"   # noqa: E731
    record = (f"{said(mean)} a trade on {trades} trades with a recorded quote, t {'not known' if t is None else f'{t:.1f}'}, "
              f"earlier half {said(halves[0])}, later half {said(halves[1])}")
    grade = base
    if base != rr.NO_EDGE and mean is not None and mean <= 0:
        grade = rr.TIERS[rr.TIERS.index(base) - 1]
    word = "is at or below zero: one grade lower" if grade != base else "does not move it"
    return {"grade": grade, "word": GRADES[grade], "label": grade_label(GRADES[grade], grade_line),
            "forward": f"Going forward its record {word}: {record}.", "moved": grade != base}
