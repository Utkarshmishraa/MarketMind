"""T-3144 (OWNER DECISION 6 Nov 2026, docs/DECISIONS.md): the owner's named setups (config/my_strategies.yaml) as live alerts.

The owner approved these fully informed that nothing here beat the luck test: this overrides "certified first" for these families
only. Each alert and card says so in one plain line (``Settings.line``). Nothing here approves, sizes or orders anything, and no
family here is Ready, verified unless the one proof rule says so (card_readiness.type_proof: a family has no backtest row, so it
stays RESEARCH until the owner's rule moves it).

Detection: a pass in the ideas service on bars it already holds (why not the collector: docs/DECISIONS.md). The rule is the
research evaluator itself (backtest.alert_filter, the same ``crossed``, Supertrend floor, volume-off-for-an-index and session-open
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
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

import yaml

import shared.session
from config_cache import load_yaml
from ideas.ideas.series import IST, Bar
from shared.contracts import indicators as ind

_log = logging.getLogger(__name__)
CONFIG_ENV = "MIA_MY_STRATEGIES_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "my_strategies.yaml"
FAMILY_PREFIX = "MY_"
SOURCE = "MY_STRATEGY"
DETAIL_KEY = "my_strategy"
FAMILY = re.compile(r"^MY_[A-Z0-9_]{1,40}$")
NAME_LINE = "Strategy: "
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
    config: dict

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


def _af():
    """The research evaluator, imported when a setup is read or judged: the store and the route's label reads stay light."""
    from backtest import alert_filter
    return alert_filter


def is_mine(family: str | None) -> bool:
    """A My strategy family, also one no longer in the file: its open ideas are still followed to their exit."""
    return str(family or "").startswith(FAMILY_PREFIX)


def _strategy(key: str, raw: dict) -> Strategy:
    af = _af()
    family = str(raw["family"])
    if not FAMILY.match(family):
        raise ValueError(f"family {family!r} must match {FAMILY.pattern}")
    if raw["direction"] not in af.DIRECTIONS:
        raise ValueError(f"direction {raw['direction']!r}: one of {list(af.DIRECTIONS)}")
    universe = str(raw["universe"])
    if universe != "all" and universe not in af.WHO:
        raise ValueError(f"universe {universe!r}: all or one of {list(af.WHO)}")
    return Strategy(key, str(raw["name"]), family, raw["enabled"] is True, af.DIRECTIONS[raw["direction"]], universe,
                    str(raw["evidence"]), dict(raw.get("backtest") or {}), af.validate_config(raw["config"]))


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
    for key, item in (raw.get("strategies") or {}).items():
        try:
            strategy = _strategy(str(key), item)
            if strategy.family in families:
                raise ValueError(f"family {strategy.family} is used twice")
            families.add(strategy.family)
            strategies.append(strategy)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:   # that strategy alone is left out
            problems.append(f"{key}: {exc}"[:300])
    roots = tuple(str(r).upper() for r in raw.get("index_roots") or ())
    return Settings(raw["enabled"] is True, line, roots, strategies=tuple(strategies), problems=tuple(problems), **numbers)


def load(path: Path | str | None = None) -> Settings:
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
def latest_close(minutes: int, at: datetime) -> datetime | None:
    """The close of the last candle of ``minutes`` closed by ``at``, counted from the session's real open; None before the first."""
    local = at.astimezone(IST)
    opened = shared.session.fetch_start(local.date()).astimezone(IST)
    count = (local - opened) // timedelta(minutes=minutes)
    return opened + timedelta(minutes=minutes * count) if count >= 1 else None


def due(settings: Settings, at: datetime) -> bool:
    """A live strategy's candle closed within the last ``run_minutes_after_close``: all other minutes this costs nothing."""
    window = timedelta(minutes=settings.run_minutes_after_close)
    for strategy in settings.live():
        close = latest_close(strategy.minutes, at)
        if close is not None and at - close <= window:
            return True
    return False


def entry_window(settings: Settings, params: dict, day: date) -> tuple[datetime, datetime] | None:
    """(the session's open, the last moment a candle's close may make an idea); None when the day cannot say (fails closed)."""
    from ideas.ideas.lifecycle import plan_exit_time
    opened = shared.session.session_open_at(day, "CM_CAS")   # None on a day that is not a verified session
    try:
        cut = plan_exit_time(params, day)
    except (KeyError, TypeError, ValueError):
        return None
    if opened is None or cut is None:
        return None
    return opened.astimezone(IST), datetime.combine(day, cut, IST) - timedelta(minutes=settings.entry_until_minutes_before_exit)


# ── bars ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def series_of(closed_15m: Iterable[Bar], today_1m: Iterable[Bar], day: date) -> list[Bar]:
    """Closed sessions' 15-minute bars, then today's 1-minute bars, in time order. A closed session's bar that opens before that
    session's real open (the 09:15 grid against a Muhurat 14:20 open) is moved onto it, so its candles anchor as the session did."""
    out: list[Bar] = []
    opens: dict[date, datetime] = {}
    for bar in sorted((b for b in closed_15m if b.session < day), key=lambda b: b.ts):
        opened = opens.setdefault(bar.session, shared.session.fetch_start(bar.session))
        out.append(bar if bar.ts >= opened else Bar(opened, bar.open, bar.high, bar.low, bar.close, bar.volume))
    out += sorted((b for b in today_1m if b.session == day), key=lambda b: b.ts)
    return out


# ── the pass ─────────────────────────────────────────────────────────────────────────────────────────────────────
def signal_id(family: str, symbol: str, side: str, cross_at: datetime) -> str:
    """One signal per cross: a setup that allows the cross some candles ago still says it once."""
    return hashlib.sha256(f"{family}|{symbol}|{side}|{cross_at.isoformat()}".encode()).hexdigest()[:32]


def _condition(row: dict) -> dict:
    af = _af()
    value = row["value"] if isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool) else None
    return {"id": row["key"], "label": row["key"].replace("_", " "), "ok": True if row["state"] == af.PASS else None, "value": value}


def _signal(strategy: Strategy, row: Row, at_close: datetime, verdict: dict, memo: dict, settings: Settings) -> dict | None:
    """The route's signal of a candle that qualified, None when it has no ATR to place the stop."""
    af = _af()
    minutes = strategy.minutes
    view = af._Known(row.symbol, row.bars, at_close, memo)
    candles = view.candles(minutes)
    last = candles[-1]
    atr = ind.atr(*af._hlc(candles), ATR_PERIOD)[-1]
    if atr is None or atr <= 0:
        return None
    side = SIDES[strategy.direction]
    since = verdict["conditions"][0]["value"]["candles_since_cross"]
    cross_at = candles[-1 - since].ts
    held = sum(1 for b in view.bars if last.ts <= b.ts < last.ts + timedelta(minutes=minutes))
    day = at_close.astimezone(IST).date()
    gap = last.session == day and held < settings.min_minute_share * minutes
    stop = last.close - strategy.direction * settings.stop_atr * atr
    if stop <= 0:
        return None
    return {"schema_version": 1, "source": SOURCE, "mode": "LIVE", "signal_id": signal_id(strategy.family, row.symbol, side, cross_at),
            "family": strategy.family, "family_status": "UNPROVEN", "calibrated": False, "symbol": row.symbol, "token": row.token,
            "side": side, "session": day.isoformat(),
            "trigger_bar": {"tf": f"{minutes}m", "ts_open": last.ts.isoformat(), "o": last.open, "h": last.high, "l": last.low,
                            "c": last.close, "v": last.volume or 0, "source": "BARS"},
            "trigger_close": last.close, "invalidation": round(stop, 2), "conditions": [_condition(c) for c in verdict["conditions"]],
            "config_hash": hashlib.sha256(json.dumps(strategy.config, sort_keys=True).encode()).hexdigest()[:16],
            "engine_version": "my-strategies-1", "gateway_mode": "submit",
            "data_quality": {"gap_open": bool(gap), "warm": True, "minutes_held": held}}


def scan(settings: Settings, rows: Iterable[Row], nifty: Sequence[Bar] | None, at: datetime,
         seen: dict[tuple[str, str], datetime]) -> tuple[list[dict], dict]:
    """The signals of the candles that closed since this symbol and setup were last judged, and the pass's counts. ``seen``: the
    caller's (family, symbol) -> last candle close judged (a restart judges one candle again; the route's signal id repeats it)."""
    af = _af()
    live = settings.live()
    stats = {"symbols": 0, "judged": 0, "signals": 0, "no_data": 0, "failed": 0, "no_bars_today": 0, "by_family": {}}
    out: list[dict] = []
    day = at.astimezone(IST).date()
    for row in rows:
        stats["symbols"] += 1
        if not row.bars or row.bars[-1].session != day:
            stats["no_bars_today"] += 1
            continue
        known_to = min(at, row.bars[-1].ts + ONE_MINUTE)   # a series that lags judges only what it has closed
        memo: dict = {}
        for strategy in live:
            if strategy.universe != "all" and not af._who_matches(strategy.universe, _facts(row, strategy, known_to)):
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


def _facts(row: Row, strategy: Strategy, at: datetime):
    return _af().IdeaFacts(idea_id=f"{strategy.family}:{row.symbol}", symbol=row.symbol, direction=strategy.direction, at=at,
                        is_index=row.is_index, expiry=row.expiry)


# ── what an idea carries ─────────────────────────────────────────────────────────────────────────────────────────
def detail_of(strategy: Strategy, line: str) -> dict:
    """Stamped on the idea's first event: the card, the alert and the ledger's reader name it from here."""
    return {"id": strategy.id, "family": strategy.family, "name": strategy.name, "line": line}


def alert_lines(detail: dict | None) -> list[str]:
    """The plain lines of an alert of this idea: the owner's one line, then the setup's name."""
    if not isinstance(detail, dict) or not detail.get("line"):
        return []
    return [str(detail["line"]), f"{NAME_LINE}{detail.get('name') or detail.get('family')}"]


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


def forward_results(rows: Iterable[dict]) -> dict[str, dict]:
    """{family: {trades, wins, win_pct, mean_net_r, net_rupees, sessions, unpriced}} over LIVE paper rows of My strategy families. A
    row priced with no recorded quote (MODELLED) is counted apart, never in the result. Counts only; the numbers are the ledger's."""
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
    return {family: {"trades": f.trades, "wins": f.wins, "win_pct": round(100 * f.wins / f.trades, 1) if f.trades else None,
                     "mean_net_r": round(sum(f.net_r) / f.trades, 3) if f.trades else None, "net_rupees": round(f.rupees),
                     "sessions": len(f.sessions), "unpriced": f.unpriced} for family, f in kept.items()}
