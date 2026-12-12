"""T-3231 (owner 8 Nov 2026): the research rule library, run every night after the backtest. RESEARCH ONLY: no Kite call, no idea, no alert, no
order; nothing here is read by the live pipeline. A rule becomes an idea family only when it is certified and the owner approves it (CLAUDE.md).

ONE way to plug a pre-registered research rule into the nightly backtest: a row of ``backtest/studies/research_rules.yaml`` (fields documented
there) naming the study's own detector, ``module:function``. The function takes a ``RuleInput`` and returns events built with ``event()``: one per
signal and reading, with its levels and, once the trade is over, its gross % on the rule's side. Each study keeps its detector; this module never
copies a rule.

Per row, every night (``night``):
  development  the rule over its universe on the development sessions of ``backtest.splits`` (``ema_cross_timeframes_study.study_windows``,
               the same split as every study): bars are cut to development BEFORE the detector sees them, and a bar at or past the holdout start
               is refused (``HoldoutReadError``). Every reading the detector declares runs here (the primary and its pre-registered neighbours).
               Cached per rule version and development span, so a night whose span did not move reuses it. A row with `aggregate_first:`
               `true` folds each symbol's trades into per-day sums at once and keeps no events (T-3253: big intraday universes).
  forward      the primary reading on the sessions after the row's ``registered`` day, as they arrive (walk-forward). The detector reads the
               ``warmup_sessions`` before the first forward session as look-back only; ``first_signal`` stops it computing an outcome for any
               earlier signal, so no holdout outcome is ever computed. There is no holdout path in this module at all: a holdout read goes through
               ``backtest.core.holdout_once`` with a recorded owner approval.
  fired today  the forward events whose signal day is the session (symbol, side, level, stop, target, rule), labelled RESEARCH.

Every figure is net after costs (``costs``: one futures round trip, ``tomorrow_watchlist_stretch_study.fee_pct``; or equity delivery through
``option_charges.tariff_round_trip`` on Rs 1,00,000), as % of entry (T-3454: a day-candle futures row's development trades on the dated
front-month futures day bars, ``backtest.research.futures_bars``, FUTURES_DAILY_BARS; intraday rows the labelled cash proxy): n, win rate, mean, median, day-clustered t (``flag_pole_study.line``), both halves of
development, by year and by market type (``market_of``: the one backtest regime label, NIFTY's daily trend as of the previous close).

The tier (owner 8 Nov 2026: "we should not target 100 % accuracy from these results but should look for an edge that can help us"), per line on
development, re-read every night. T-3433 (owner 13 Nov 2026, method audit section C, docs/DECISIONS.md) grades the way sound practice does;
the method pieces are ``backtest.research.grading`` with their sources:
  PROVEN      n >= 30, net mean > 0, t >= 3 (Harvey, Liu and Zhu 2016), both halves > 0, every neighbour reading's mean > 0, AND
              (a) a Deflated Sharpe probability >= 0.95 (Bailey and Lopez de Prado 2014) over the rule family's EFFECTIVE trials: its tries
                  clustered by the correlation of their daily net results, other families' tries not counted; a live My strategy row,
                  mined from the big searches, carries every try the library counted (T-3363's total, in full);
              (b) one untouched confirmation: the forward record (charged as the instrument alerted) over 12+ months, t >= 2, same sign;
              (c) a net mean of at least 1.5x the round trip of the instrument alerted.
              Holm over every try counted (``trial_ledger.one_try_count``, T-3121's 8.2 M included) stays on every line as a label
              (``holm_p``). May become an idea family only with certification and the owner's approval.
  SMALL EDGE  n >= 30, mean > 0, t >= 2, both halves > 0, more than half of the neighbour readings > 0, and a hierarchical BH q <= 0.10
              (Benjamini and Bogomolov 2014: a Simes p per rule family, BH across the families, then BH within the selected ones). Only
              scored lines enter: a registered line not scored yet is NOT SCORED YET, never graded and never a p of 1; the night runs the
              library in seven shards (one first each night) so every rule is scored within a week. A labelled tilt, scored forward.
  NO EDGE     anything else.
  Every grade is on the line's RAW net after costs (the owner trades the money); every line carries its gross edge against its cost a
  trade (``cost_words``) and the round trip of the instrument alerted. Grades are labels and never block an alert (D-013).
  Walk-forward: a forward record of 30 or more trades with a mean <= 0 lowers the tier by one, said in its reasons. The forward record is
  charged as the instrument alerted (an ATM option for index rules and the live My strategy rows: charges, measured spread, theta net of
  the move's convexity; the basis is on every forward figure), not as futures.
  CONTROL (T-3256, owner 8 Nov 2026): a row named CONTROL_* is a no-signal baseline (its detector's ``control``: an entry on every Nth
  candle, both sides, through the same trade path). It is never graded, never a try and never fires. Every rule row with a matching control
  (same universe, bar timeframe and the detector's ``control_group``: its timeframes and hold) shows its EDGE OVER THE CONTROL in each
  line beside the grade, as a label ("does the trigger add information"): mean = the rule's minus the control's same line (mean of per-day
  means); t is Welch's on the two day-clustered standard errors.
p is one-sided from the day-clustered t (normal approximation).

T-3249 market-type cells: a detector may label each signal with the backtest's own regime at signal time (``RuleInput.market_type``,
``Data.market_type``: NIFTY's daily trend as of the previous close, TREND_UP / RANGE / TREND_DOWN, the gate cells' label) and name its lines as
cells (its ``cell_fields``, e.g. timeframe | side | market type). Each cell is then a line with its own tier under the same rules, and
latest.json lists them flat as ``market_cells`` with ``market_cells_basis`` (Holm over every try counted: a big search, said in the label).

T-3446 whole-search correction (``backtest.research.search_correction``, labels only: the grade above and D-014's PROVEN are unchanged and
nothing blocks an alert): Hansen SPA and White's Reality Check max-t over every try whose daily development series is cached, one
synchronized seeded stationary block bootstrap, Benjamini-Yekutieli across the rule families, and an evidence tier per line (RESEARCH,
CONFIRMED, HOLDOUT-PASSED, PAPER-VALIDATED, ROBUST) with the first rung it misses in words.

Every rule x line x reading x layer (development, forward) is a try in the runtime trial ledger (``trial_ledger.register``: once per rule
version, so the nightly re-read of the same rule adds no try; a changed rule is a new version and new tries).

Output under the replay data root: ``backtest/research_rules/latest.json`` (what Backtest > Tuning shows through GET /api/ideas/research-loop
``research_rules``), ``fired/<session>.json`` and the development cache ``dev/<rule>.json``.

    python -m backtest.research_rules night --session 2026-11-09 [--max-minutes 45] [--rule FLAG_POLE]
    python -m backtest.research_rules check          # validate the registry and import every detector (no data read)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import logging
import math
import os
import sys
import time as _time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backtest.research import futures_bars
from shared.contracts.kite_names import INDEX_SPOT_NAMES

REGISTRY = Path(__file__).resolve().parent / "studies" / "research_rules.yaml"
STUDIES = REGISTRY.parent
STRATEGIES = Path(__file__).resolve().parents[1] / "config" / "strategies.yaml"
OUT = Path("backtest") / "research_rules"
SCHEMA = "research_rules/1"
STATUS = "NOT CERTIFIED"
# T-3662 (owner 16 Nov 2026: calibrate and backtest every index): FNO_STOCKS or any index of the one index list
# (shared.contracts.kite_names INDEX_SPOT_NAMES, NSE and BSE), never a second list here
UNIVERSES = ("FNO_STOCKS", *INDEX_SPOT_NAMES)
FNO_STOCKS = UNIVERSES[0]
TIMEFRAMES = {"day": None, "5minute": 5}
COSTS = ("futures", "delivery", "option")   # T-3604: "option" = the option bought, charged on its own premiums
SIDES = ("both", "long", "short")
REQUIRED = ("name", "title", "ticket", "source", "preregistration", "detector", "universe", "timeframe", "sides", "costs", "registered",
            "warmup_sessions", "status")
PRIMARY = "primary"
MIN_N = 30
PROVEN_T, EDGE_T = 3.0, 2.0
HOLM_ALPHA, BH_Q = 0.05, 0.10
DELIVERY_NOTIONAL = 100_000.0
MIN_DEV_BARS = 60
LAYERS = {"development": "UNDERLYING_REPLAY", "forward": "UNDERLYING_FORWARD"}
# review C F-7 (17 Nov 2026): the grade words live in one place (shared.contracts.edge_grade); SMALL EDGE is only ever
# given by ``tier_of`` below, an idea card's positive cell reads POSITIVE SO FAR (card_grade)
from shared.contracts.edge_grade import NO_EDGE, NOT_TESTED, POSITIVE_SO_FAR, PROVEN, SMALL_EDGE, card_grade  # noqa: E402,F401
NOT_SCORED = "NOT SCORED YET"   # T-3433 C2: a registered line with no development result yet: never graded, never a p of 1
CONTROL_PREFIX, CONTROL = "CONTROL_", "CONTROL"   # T-3256: a no-signal control row's name prefix and its result state
TIERS = (NO_EDGE, SMALL_EDGE, PROVEN)
LABEL = ("RESEARCH · NOT CERTIFIED · paper, not advice. Development sessions (holdout never read) and forward sessions after each rule was fixed. "
         "Net after costs (costs.yaml) as % of entry, on the underlying. F&O stocks are the stocks in F&O on each signal day (point in time; a day the "
         "NSE files cannot answer is left out and counted); with that switch off they are today's list and a stock line grades NO EDGE at most. "
         "No idea, alert or order comes from a research rule. Rows marked CONTROL are a no-signal baseline (an entry on every Nth candle, same "
         "stocks, exits and costs), never graded: where a rule has one, its edge over that control is shown beside the grade (the grade is on the rule's own net).")
TIER_BASIS = (f"Every grade is on the line's own net after costs. PROVEN: n >= {MIN_N}, net mean > 0, t >= {PROVEN_T:g}, both halves > 0, every "
              "neighbour reading > 0, a deflated Sharpe of at least 95 % over the rule family's effective tries (similar tries grouped as one), "
              "a forward record of 12+ months with t >= 2 and the same sign, and a net mean of at least 1.5x the round trip of the instrument "
              f"alerted. SMALL EDGE: n >= {MIN_N}, mean > 0, t >= {EDGE_T:g}, both halves > 0, most neighbours > 0, and a false-discovery q <= {BH_Q:g} "
              "by rule family, then within it, over the scored lines; a line not scored yet is never graded. "
              f"A forward record of {MIN_N}+ trades with mean <= 0 lowers the tier one step; it is charged as the option alerted. "
              "Where a rule has a no-signal control, its edge over plain entering is shown beside the grade, not used for it. "
              "A grade is a label: it never blocks an alert.")
_log = logging.getLogger(__name__)


class RegistryError(ValueError):
    """The registry file breaks a rule of its own header."""


# ------------------------------------------------------------------------------------------------- the contract a detector implements

@dataclass(frozen=True)
class RuleInput:
    """What a rule's detector reads. ``daily``: day bars (``session``, ``open``, ``high``, ``low``, ``close``, ``volume``), ascending; for an
    intraday rule ``intraday``: {session: that session's bars} and ``bar_minutes``. ``first_signal``: no event (and no outcome) for a signal before
    this day (the forward run's look-back is detection input only). ``readings``: "all" (development: the primary and its neighbours) or
    "primary" (forward). ``schedule``: shared.session's loaded schedule (intraday rules). ``nifty``: {session: NIFTY's bars} of the same span and
    bar length, only for a row whose params say ``nifty_bars: true`` (a rule that reads NIFTY beside its own symbol, T-3244). ``market_type``:
    day -> the backtest's regime label of that session (TREND_UP / RANGE / TREND_DOWN, None while unknown; ``Data.market_type``, T-3249).
    ``vix``: {session: India VIX day close} of the same sessions, only for a row whose params say ``vix_bars: true`` (T-3450).
    ``fo_eod``: {session: [fo_bhavcopy.ChainRow]} of the symbol's REAL NSE F&O end-of-day closes (T-3449 store: futures and the options of
    each futures-listed expiry within ``FO_EOD_BAND`` of that future) on the same sessions, only for a row whose params say
    ``fo_eod: true`` (T-3603)."""
    symbol: str
    daily: list
    intraday: dict | None = None
    bar_minutes: int | None = None
    first_signal: date | None = None
    readings: str = "all"
    params: dict = field(default_factory=dict)
    schedule: Any = None
    nifty: dict | None = None
    market_type: Callable[[date], str | None] | None = None
    vix: dict | None = None
    fo_eod: dict | None = None

    def wants(self, reading: str) -> bool:
        return self.readings == "all" or reading == PRIMARY

    def scored(self, day: date) -> bool:
        return self.first_signal is None or day >= self.first_signal


def event(line: str, reading: str, side: int, signal_day: date, entry_day: date | None, level: float, stop: float | None, target: float | None,
          gross_pct: float | None, outcome: str, entry_price: float | None = None, exit_price: float | None = None,
          exit_day: date | None = None) -> dict:
    """One signal of one reading. ``line``: what is scored as one result (e.g. "bull", "BREAKOUT|30"); ``reading``: "primary" or a neighbour's
    name; ``side`` +1 long / -1 short; levels in real prices; ``gross_pct`` the trade's % on its side before costs, None while it is open
    (``outcome`` "OPEN"); ``entry_price`` / ``exit_price`` for the delivery cost; ``exit_day`` the session of the exit (T-3454: a day-candle
    futures row is priced on that session's dated futures bar, ``backtest.research.futures_bars``)."""
    out = {"line": line, "reading": reading, "side": int(side), "signal_day": signal_day.isoformat(),
           "entry_day": entry_day.isoformat() if entry_day else None, "level": _round(level), "stop": _round(stop), "target": _round(target),
           "gross_pct": None if gross_pct is None else float(gross_pct), "outcome": outcome,
           "entry_price": _round(entry_price), "exit_price": _round(exit_price)}
    if exit_day is not None:
        out["exit_day"] = exit_day.isoformat()
    return out


def _round(x, digits: int = 4):
    return None if x is None or not math.isfinite(float(x)) else round(float(x), digits)


# ------------------------------------------------------------------------------------------------- the registry

def _parse_yaml(path: Path) -> dict:
    from config_cache import parse_yaml
    return parse_yaml(path.read_bytes(), str(path)) or {}


def load_registry(path: Path = REGISTRY, strategies: Path = STRATEGIES) -> dict:
    """The registry, validated: every field of the header, a unique name, a known universe / timeframe / costs / sides, the pre-registration file
    present, the nearest class a strategies.yaml class, the status NOT CERTIFIED. Raises RegistryError naming the row."""
    body = _parse_yaml(Path(path))
    if body.get("schema") != SCHEMA:
        raise RegistryError(f"{path}: schema must be {SCHEMA}")
    classes = set(((_parse_yaml(strategies).get("classes")) or {}).keys()) if strategies and Path(strategies).is_file() else None
    listed = list(body.get("rules") or [])
    for part in body.get("parts") or []:   # T-3442: a block of rows kept in its own file beside this one (studies/<part>), same fields
        extra = _parse_yaml(Path(path).parent / str(part))
        if extra.get("schema") != SCHEMA:
            raise RegistryError(f"{part}: schema must be {SCHEMA}")
        listed += list(extra.get("rules") or [])
    seen, rows = set(), []
    for i, row in enumerate(listed):
        name = (row or {}).get("name") or f"row {i + 1}"
        missing = [k for k in REQUIRED if k not in (row or {})]
        if missing:
            raise RegistryError(f"{name}: missing {missing}")
        if name in seen or not str(name).replace("_", "").isalnum() or name != str(name).upper():
            raise RegistryError(f"{name}: names are unique UPPER_SNAKE")
        seen.add(name)
        if (not row["universe"] and not row.get("unavailable")) or any(u not in UNIVERSES for u in row["universe"] or ()):
            raise RegistryError(f"{name}: universe must be from {UNIVERSES}")
        if row["timeframe"] not in TIMEFRAMES or row["costs"] not in COSTS or row["sides"] not in SIDES:
            raise RegistryError(f"{name}: timeframe {tuple(TIMEFRAMES)}, costs {COSTS}, sides {SIDES}")
        if row["status"] != STATUS:
            raise RegistryError(f"{name}: status must be {STATUS} (a certified rule is a strategies.yaml family, not a research row)")
        if row["preregistration"] is not None and not (STUDIES / row["preregistration"]).is_file():
            raise RegistryError(f"{name}: pre-registration {row['preregistration']} not found in {STUDIES}")
        if ":" not in str(row["detector"]):
            raise RegistryError(f"{name}: detector is module:function")
        warm = row["warmup_sessions"]
        if not (warm == "all" or (isinstance(warm, int) and not isinstance(warm, bool) and warm >= 0)):
            raise RegistryError(f"{name}: warmup_sessions is a whole number >= 0 or 'all'")
        if "unavailable" in row and not (isinstance(row["unavailable"], str) and row["unavailable"].strip()):
            raise RegistryError(f"{name}: unavailable is the plain reason the rule cannot be evaluated on stored bars")
        if "aggregate_first" in row and not isinstance(row["aggregate_first"], bool):
            raise RegistryError(f"{name}: aggregate_first is true or false (T-3253)")
        reg = row["registered"]
        row = {**row, "registered": reg if isinstance(reg, date) else date.fromisoformat(str(reg)), "params": dict(row.get("params") or {})}
        if row.get("nearest_class") and classes is not None and row["nearest_class"] not in classes:
            raise RegistryError(f"{name}: nearest_class {row['nearest_class']} is not a strategies.yaml class")
        rows.append(row)
    return {"night": dict(body.get("night") or {}), "rules": rows}


def detector(row: dict) -> Callable[[RuleInput], list[dict]]:
    module, fn = str(row["detector"]).split(":", 1)
    return getattr(importlib.import_module(module), fn)


def check_row(row: dict) -> None:
    """T-3249: a detector module's ``check_row(row)`` validates the row's params (no data read); RegistryError naming the row otherwise."""
    if str(row["name"]).startswith(CONTROL_PREFIX) != is_control(row):
        raise RegistryError(f"{row['name']}: a CONTROL_* row runs a control detector (no signal), and only a CONTROL_* row does (T-3256)")
    check = getattr(importlib.import_module(str(row["detector"]).split(":", 1)[0]), "check_row", None)
    if check is None:
        return
    try:
        check(row)
    except (KeyError, TypeError, ValueError) as exc:
        raise RegistryError(f"{row['name']}: {exc}") from exc


def is_control(row: dict) -> bool:
    """T-3256: the row's detector is a no-signal control (its ``control`` attribute)."""
    return bool(getattr(detector(row), "control", False))


def control_key(row: dict) -> str | None:
    """T-3256: what pairs a rule row with its control: universe, bar timeframe and the detector's ``control_group`` (timeframes and hold);
    None for a detector without one (it is graded on its raw mean, "no control")."""
    group = getattr(detector(row), "control_group", None)
    return f"{','.join(sorted(row['universe'] or ()))}|{row['timeframe']}|{group}" if group else None


def declared_tries(row: dict) -> list[tuple[str, str]]:
    """(line, reading) pairs the detector declares (its ``tries`` attribute): every one is a try, whether or not it fires."""
    return [tuple(x) for x in getattr(detector(row), "tries")]


def comparison_lines(row: dict) -> list[tuple[str, str]]:
    """T-3351: (line, reading) pairs a detector scores BESIDE its rule on development (its ``comparisons``, e.g. the same clock on every
    session): scored and reported, never a try, never graded (no primary reading), never in the whole-search series."""
    return [tuple(x) for x in getattr(detector(row), "comparisons", ())]


def _lf(raw: bytes) -> bytes:
    return raw.replace(b"\r\n", b"\n")


def rule_version(row: dict) -> str:
    """Hash of the row, its pre-registration and its detector module's source: any change is a new version (and new tries)."""
    digest = hashlib.sha256(json.dumps({k: v for k, v in row.items()}, sort_keys=True, default=str).encode())
    if row["preregistration"]:
        digest.update(_lf((STUDIES / row["preregistration"]).read_bytes()))
    module = importlib.import_module(str(row["detector"]).split(":", 1)[0])
    source = getattr(module, "__file__", None)
    if source:
        digest.update(_lf(Path(source).read_bytes()))
    extra = getattr(module, "version_of", None)   # T-3244: a detector that reads its rule from a config file hashes that rule too
    if extra is not None:
        digest.update(str(extra(row)).encode())
    return digest.hexdigest()[:12]


# ------------------------------------------------------------------------------------------------- data

class HoldoutReadError(RuntimeError):
    """A bar at or past the holdout start reached a development run."""


class FoMembershipMissing(RuntimeError):
    """T-3448: the point-in-time F&O list is switched on but not built; a stock rule fails rather than read today's list."""


class Data:
    """The read-only view a night runs on: the backtest cache, the development split, the session's schedule."""

    def __init__(self, cache, windows: dict, schedule, root: Path, config: dict | None = None) -> None:
        self.cache, self.windows, self.schedule, self.root = cache, windows, schedule, Path(root)
        self.config = config or {}
        self.development = set(windows["development"])
        self.holdout_from = windows["holdout_from"]
        self._regime: Callable[[date], str | None] | None = None
        # T-3448: the point-in-time F&O stock list (backtest.core.fo_history via the one fo_list_monthly.json); off = today's list
        self.fo_membership = False
        self.fo_history = None
        self.fo_counts: dict[str, int] = defaultdict(int)
        self.fo_missing_bars: list[str] = []
        self.bars_memo: dict[str, dict] = {}   # T-3367: series -> {source file stats, development bars digest} (night's dev/BARS_MEMO)

    def market_type(self, day: date) -> str | None:
        """T-3249: the backtest's own regime label of ``day`` (``backtest.core.engine.regime_labeller``: NIFTY's daily trend as of the
        previous close, the gate cells' TREND_UP / RANGE / TREND_DOWN); None while unknown. It reads only day bars before ``day``, so a
        development day's label never reads a holdout bar. Built once per night, memoised per session."""
        if self._regime is None:
            from types import SimpleNamespace
            from backtest.core.engine import regime_labeller
            self._regime = regime_labeller(SimpleNamespace(config=self.config, cache=self.cache))
        return self._regime(day)

    @classmethod
    def load(cls, root: Path, fo_membership: bool | None = None) -> "Data":
        import shared.session
        from backtest.core import load_config
        from backtest.core.data import Cache
        from backtest.tools import ema_cross_timeframes_study as study
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        config = load_config()
        cache = Cache(root, config)
        data = cls(cache, study.study_windows(cache.bars("5minute", INDEX_SPOT_NAMES["NIFTY"])), shared.session.load(), root, config)
        data.use_fo_membership(fo_membership)
        return data

    def use_fo_membership(self, on: bool | None = None) -> None:
        """T-3448 switch: ``on`` (the night's --fo-membership), else backtest.yaml engine.modelled.fo_membership.research_rules.
        On: FNO_STOCKS are the stocks in F&O on each signal day (``keep_members``), read from the history in the one F&O list
        file; no history = every FNO_STOCKS rule FAILS (fails closed), never today's list in its place."""
        from backtest.core.data import fo_monthly_list
        from backtest.core.engine import modelled_settings
        spec = modelled_settings(self.config).get("fo_membership") or {}
        self.fo_membership = bool(spec.get("research_rules", False) if on is None else on)
        if self.fo_membership:
            fo_list = fo_monthly_list(spec.get("monthly_list"))
            self.fo_history = fo_list.history if fo_list is not None else None

    def symbols(self, universe: str) -> list[str]:
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        if universe in INDEX_SPOT_NAMES:
            return [INDEX_SPOT_NAMES[universe]]
        from backtest.tools import ema_cross_timeframes_study as study
        if not self.fo_membership:
            return [s for s, _, group in study.universe(self.cache, self.root) if group == 1]
        return self._fo_symbols()

    def _fo_symbols(self) -> list[str]:
        """Every stock in F&O on some development or forward day (point in time) whose 5-minute bars are held; the others
        are listed in ``fo_missing_bars`` (left F&O and never fetched: the report names them)."""
        if self.fo_history is None:
            raise FoMembershipMissing("point-in-time F&O membership is switched on but the F&O list file has no history "
                                      "(build it: python -m backtest.tools.fo_monthly_list --dir <daily F&O bhavcopy files>)")
        from backtest.core import file_name
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        dev = sorted(self.development)
        names = self.fo_history.ever(date.fromisoformat(dev[0]), date.max) if dev else set()
        names |= {n for n in self.cache.contracts() if n not in INDEX_SPOT_NAMES}   # forward days after the last file: today's list
        held = {p.name for p in (self.root / "backtest" / "5minute").iterdir()}
        self.fo_missing_bars = sorted(n for n in names if file_name(n) not in held)
        return sorted(n for n in names if file_name(n) in held)

    def keep_members(self, symbol: str, events: list[dict]) -> list[dict]:
        """T-3448: only the events whose signal day had ``symbol`` in F&O (a live stock future that day). A day inside an
        uncertain span, or before the first file, is dropped and counted, never guessed; a day after the last file reads
        today's list (the live app's list). Off: every event."""
        if not self.fo_membership:
            return events
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        if symbol in INDEX_SPOT_NAMES.values():
            return events
        last = max((c.get("last") or "" for c in self.fo_history.coverage.values()), default="")
        out = []
        for ev in events:
            day = date.fromisoformat(str(ev["signal_day"])[:10])
            sure = self.fo_history.members_on(day)
            if sure is None:
                if day.isoformat() <= last:
                    from backtest.core.fo_history import BHAVCOPY
                    first = (self.fo_history.coverage.get(BHAVCOPY) or {}).get("first") or ""
                    # T-3524: a month of the files' span with no file is UNKNOWN: dropped and counted, never bridged
                    why = "no_file_month" if day.isoformat() >= first else "before_first_file"
                else:
                    why = "after_files_todays_list" if symbol in self.cache.contracts() else "after_files_not_listed"
            elif symbol in sure:
                why = "member"
            else:
                why = "uncertain" if symbol in self.fo_history.uncertain_on(day) else "not_member"
            self.fo_counts[why] += 1
            if why in ("member", "after_files_todays_list"):
                out.append(ev)
        return out

    def fo_basis(self) -> dict | None:
        """What the FNO_STOCKS universe was, for the night's result: None when the switch is off (today's list)."""
        if not self.fo_membership:
            return None
        return {"basis": "POINT_IN_TIME_FO_MEMBERSHIP", "coverage": self.fo_history.coverage if self.fo_history else None,
                "events": dict(self.fo_counts), "members_without_bars": self.fo_missing_bars}

    def daily(self, symbol: str) -> list:
        return self._series("day", symbol, lambda: self.cache.daily(symbol))

    def intraday(self, symbol: str, minutes: int) -> list:
        return self._series(f"{minutes}minute", symbol, lambda: self.cache.bars(f"{minutes}minute", symbol))

    def _series(self, kind: str, symbol: str, read: Callable[[], list]) -> list:
        """T-3634: each series is read once per symbol across every rule (the night's work runs symbol by symbol): the index and VIX
        series stay for the night, a stock's only until the next stock is read (memory stays one stock's bars)."""
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        memo = self.__dict__.setdefault("_bars_read", {})
        if (kind, symbol) not in memo:
            kept = set(INDEX_SPOT_NAMES.values()) | {VIX_SYMBOL, symbol}
            for k in [k for k in memo if k[1] not in kept]:
                del memo[k]
            memo[(kind, symbol)] = read()
        return memo[(kind, symbol)]

    def fo_eod(self, name: str, before: str | None) -> dict:
        """T-3603: ``name``'s chain from the T-3449 F&O end-of-day store (``fo_bhavcopy.Store.chain``) on trade dates before ``before``;
        memoised per night. No store: FileNotFoundError (the row FAILS with the reason), never an empty chain in its place."""
        memo = self.__dict__.setdefault("_fo_eod", {})
        if (name, before) not in memo:
            memo[(name, before)] = self._fo_store().chain(name, before, FO_EOD_BAND)
        return memo[(name, before)]

    def fo_eod_files(self, before: str | None) -> list[tuple[str, str, str]]:
        """(trade date, file sha256, layout) of the store's loaded files before ``before`` (the input digest of a fo_eod row)."""
        return self._fo_store().files(before)

    def _fo_store(self):
        from backtest.tools.fo_bhavcopy import Store
        path = Path(self.root) / FO_EOD_STORE
        if not path.is_file():
            raise FileNotFoundError(f"the F&O end-of-day store {path} is missing (python -m backtest.tools.fo_bhavcopy load)")
        return Store(path)

    def nifty_daily(self) -> list:
        from shared.contracts.kite_names import INDEX_SPOT_NAMES
        return self.daily(INDEX_SPOT_NAMES["NIFTY"])


def _iso(b) -> str:
    return b.session.isoformat()


def warmup_days(row: dict, data: Data, symbol: str) -> set[str]:
    """T-3456: the sessions before the first development session (backtest.yaml history_from) the row reads as indicator warm-up only: the
    last ``warmup_sessions`` of the symbol's day bars before it ("all": every one; 0 or no field: none). No signal on them is scored
    (``first_signal``); they lie before the development span, so never in the embargo or holdout."""
    warm = row.get("warmup_sessions", 0)
    if not warm or not data.development:
        return set()
    first = min(data.development)
    before = [_iso(b) for b in data.daily(symbol) if _iso(b) < first]
    return set(before if warm == "all" else before[-int(warm):])


def development_input(row: dict, data: Data, symbol: str) -> RuleInput | None:
    """The symbol's development bars, cut before the detector sees any, with the row's warm-up sessions before them (T-3456: indicators start
    warm on the first development session, as they do live; a warm-up signal is never scored); a bar at or past the holdout start is refused."""
    keep = data.development | warmup_days(row, data, symbol)
    daily = [b for b in data.daily(symbol) if _iso(b) in keep]
    if data.holdout_from and any(_iso(b) >= data.holdout_from for b in daily):
        raise HoldoutReadError(f"{symbol}: a day bar at or past the holdout start {data.holdout_from} reached the development run")
    minutes = TIMEFRAMES[row["timeframe"]]
    intraday = None
    if minutes:
        from backtest.core.data import by_session
        intraday = {d: rows for d, rows in by_session(data.intraday(symbol, minutes)).items() if d.isoformat() in keep}
        if data.holdout_from and any(d.isoformat() >= data.holdout_from for d in intraday):
            raise HoldoutReadError(f"{symbol}: an intraday bar at or past the holdout start reached the development run")
        if not any(d.isoformat() in data.development for d in intraday):
            return None
    elif sum(1 for b in daily if _iso(b) in data.development) < MIN_DEV_BARS:
        return None
    nifty = _nifty(row, data, minutes, lambda d: d.isoformat() in keep)
    vix = _vix(row, data, lambda d: d.isoformat() in keep)
    if vix and data.holdout_from and any(d.isoformat() >= data.holdout_from for d in vix):
        raise HoldoutReadError(f"{symbol}: a VIX bar at or past the holdout start reached the development run")
    fo = _fo_eod(row, data, symbol, data.holdout_from, lambda d: d.isoformat() in keep)
    if fo and data.holdout_from and any(d.isoformat() >= data.holdout_from for d in fo):
        raise HoldoutReadError(f"{symbol}: an F&O end-of-day row at or past the holdout start reached the development run")
    first = date.fromisoformat(min(data.development)) if keep - data.development else None   # T-3456: warm-up signals unscored
    return RuleInput(symbol, daily, intraday, minutes, first, "all", row["params"], data.schedule, nifty, getattr(data, "market_type", None), vix,
                     fo)


def _nifty(row: dict, data: Data, minutes: int | None, keep: Callable[[date], bool]) -> dict | None:
    """NIFTY's bars of the sessions ``keep`` allows (development: development sessions only), for a row that reads them (params
    ``nifty_bars``, T-3244); None for every other row."""
    if not (minutes and row["params"].get("nifty_bars")):
        return None
    from backtest.core.data import by_session
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return {d: rows for d, rows in by_session(data.intraday(INDEX_SPOT_NAMES["NIFTY"], minutes)).items() if keep(d)}


VIX_SYMBOL = "INDIA VIX"


def _vix(row: dict, data: Data, keep: Callable[[date], bool]) -> dict | None:
    """T-3450: India VIX day closes of the sessions ``keep`` allows, for a row whose params say ``vix_bars: true``; None otherwise."""
    if not row["params"].get("vix_bars"):
        return None
    return {b.session: float(b.close) for b in data.daily(VIX_SYMBOL) if keep(b.session)}


FO_EOD_STORE = Path("fo_eod") / "fo_eod.sqlite3"   # under the data root, as fo_bhavcopy.default_paths writes it
FO_EOD_BAND = 0.10   # UNCALIBRATED house value (T-3603): option strikes kept within 10 % of their expiry's future close (reach, not a rule)


def fo_name(symbol: str) -> str:
    """The F&O store's symbol of a library symbol: NIFTY for "NIFTY 50", BANKNIFTY for "NIFTY BANK"; a stock is its own name."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    return next((u for u, spot in INDEX_SPOT_NAMES.items() if spot == symbol), symbol)


def _fo_eod(row: dict, data: Data, symbol: str, before: str | None, keep: Callable[[date], bool]) -> dict | None:
    """T-3603: the symbol's F&O end-of-day chain on the sessions ``keep`` allows, read only before ``before`` (development: the holdout
    start), for a row whose params say ``fo_eod: true``; None otherwise."""
    if not row["params"].get("fo_eod"):
        return None
    return {d: rows for d, rows in data.fo_eod(fo_name(symbol), before).items() if keep(d)}


def forward_input(row: dict, data: Data, symbol: str, session: date) -> RuleInput | None:
    """The primary reading on the sessions after ``registered`` up to ``session``, with ``warmup_sessions`` of look-back before them."""
    reg = row["registered"]
    bars = [b for b in data.daily(symbol) if b.session <= session]
    first = next((i for i, b in enumerate(bars) if b.session > reg), None)
    if first is None:
        return None
    warm = row["warmup_sessions"]
    start = 0 if warm == "all" else max(0, first - int(warm))
    minutes = TIMEFRAMES[row["timeframe"]]
    intraday = None
    since = bars[start].session   # T-3244: an intraday rule's look-back is its warmup sessions too (``first_signal`` still stops any earlier outcome)
    if minutes:
        from backtest.core.data import by_session
        intraday = {d: rows for d, rows in by_session(data.intraday(symbol, minutes)).items() if since <= d <= session}
        if not any(d > reg for d in intraday):
            return None
    nifty = _nifty(row, data, minutes, lambda d: since <= d <= session)
    vix = _vix(row, data, lambda d: since <= d <= session)
    fo = _fo_eod(row, data, symbol, date.fromordinal(session.toordinal() + 1).isoformat(), lambda d: since <= d <= session)
    return RuleInput(symbol, bars[start:], intraday, minutes, bars[first].session, PRIMARY, row["params"], data.schedule, nifty,
                     getattr(data, "market_type", None), vix, fo)


_MARKET: dict = {}


def market_of(nifty: list) -> dict[str, str]:
    """NIFTY's market type per session of ``nifty`` (its day bars): THE backtest regime label (T-3346 / T-3388: one market-type classifier,
    ``shared.contracts.daily_trend.trend`` as of the previous close, the gate cells' and ``Data.market_type``'s TREND_UP / RANGE / TREND_DOWN;
    "unknown" while it is UNAVAILABLE). Reads only bars before each session. Memoised per process on the bars given."""
    if not nifty:
        return {}
    key = (len(nifty), nifty[0].session, nifty[-1].session)
    if _MARKET.get("key") != key:
        from backtest.selection import load_config as selection_config
        from shared.contracts.daily_trend import UNAVAILABLE, trend
        config = selection_config()
        out = {}
        for i, b in enumerate(nifty):
            label = trend(nifty[:i], config)["trend"]
            out[b.session.isoformat()] = "unknown" if label == UNAVAILABLE else label
        _MARKET.clear()
        _MARKET.update(key=key, value=out)
    return dict(_MARKET["value"])


# ------------------------------------------------------------------------------------------------- costs and scoring

def cost_pct(row: dict, ev: dict, costs: dict, memo: dict) -> float:
    """The rule's cost of one trade, % of entry."""
    day = date.fromisoformat(ev["entry_day"] or ev["signal_day"])
    if row["costs"] == "option":
        return option_trade_cost_pct(ev, costs, memo)
    if row["costs"] == "futures":
        if "futures_cost_pct" in ev:   # T-3454: priced on the dated futures day bars, charged on the legs' own prices
            return float(ev["futures_cost_pct"])
        if day not in memo:
            from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
            memo[day] = fee_pct(costs, day)
        return memo[day]
    from option_charges import tariff_round_trip
    entry, exit_price = ev.get("entry_price"), ev.get("exit_price")
    if not entry or not exit_price:
        return float("nan")
    qty = max(int(DELIVERY_NOTIONAL // entry), 1)
    out = tariff_round_trip(entry, exit_price, qty, "BUY" if ev["side"] > 0 else "SELL", costs["equity_delivery"], "equity_delivery")
    return float("nan") if out is None else out["total"] / (entry * qty) * 100   # a missing rate: no figure, never a free trade


def option_trade_cost_pct(ev: dict, costs: dict, memo: dict) -> float:
    """T-3604: one option BOUGHT at ``premium_entry`` and sold at ``premium_exit`` (1 lot of ``lot``), as % of the underlying at entry
    (``level``, the unit of the row's gross): ``option_charges.trade_net`` (the one net of an option trade) on the backtest's cost basis
    (``option_charges.backtest_costs``: the measured friction table and, where its base says so, the T-3370 execution excess), the entry
    date's fee schedule with the STT of the sale date (``schedule_for_trade``: STT on the sell side, stamp duty on the buy). The premiums
    are real, so theta is in the gross already and is not charged. A missing fill, lot or rate gives nan (the trade is left out, never
    priced as free)."""
    from option_charges import backtest_costs, schedule_for_trade, trade_net
    entry, exit_price, lot, spot = ev.get("premium_entry"), ev.get("premium_exit"), ev.get("lot"), ev.get("level")
    if not entry or not exit_price or not lot or not spot:
        return float("nan")
    base = memo.get("option_base")
    if base is None:
        base = memo["option_base"] = backtest_costs(costs)
    d0 = date.fromisoformat(ev["entry_day"] or ev["signal_day"])
    d1 = date.fromisoformat(ev["exit_day"]) if ev.get("exit_day") else None
    out = trade_net(float(entry), float(exit_price), int(lot), schedule_for_trade(base, d0, d1)[0], symbol=str(ev.get("symbol") or ""))
    if out["costs_rupees"] is None:
        return float("nan")
    return float(out["costs_rupees"]) / int(lot) / float(spot) * 100


OPTION, FUTURES, DELIVERY = "option", "futures", "delivery"


def traded_instrument(row: dict, symbol: str | None) -> str:
    """T-3433 C4: what the owner is alerted on for this rule and symbol: an option for every index rule (the owner trades index rules as
    options) and every live My strategy row (option alerts, config/my_strategies.yaml); delivery for a delivery row; futures for a stock
    research row (research only: nothing is alerted on it)."""
    if row["costs"] == "delivery":
        return DELIVERY
    if row["costs"] == "option":
        return OPTION
    from backtest.research.grading import option_class
    return OPTION if live_alert_row(row) or option_class(str(symbol or "")) in ("NIFTY", "BANKNIFTY") else FUTURES


def traded_cost_pct(row: dict, ev: dict, costs: dict, memo: dict) -> float:
    """T-3433 C4: one round trip of the instrument alerted (``traded_instrument``), % of the underlying's entry. An option's hold for theta:
    the event's ``held_sessions`` when its detector gives it, else one session (an intraday rule: an upper bound, open to close; a day rule:
    at least one session). T-3604: a row that trades the option itself (``costs: option``) is charged its own option round trip, never
    theta on top: its gross is the real premium change, which already holds the decay (no double count)."""
    if row["costs"] == "option" or traded_instrument(row, ev.get("symbol")) != OPTION:
        return cost_pct(row, ev, costs, memo)
    from backtest.research.grading import option_cost_pct
    spot = ev.get("entry_price") or ev.get("level")
    if not spot:
        return float("nan")
    day = date.fromisoformat(ev["entry_day"] or ev["signal_day"])
    return option_cost_pct(str(ev.get("symbol") or ""), float(spot), day, float(ev.get("held_sessions") or 1.0), costs,
                           memo.setdefault("option", {}), move_pct=ev.get("gross_pct"))[0]


def traded_basis(row: dict) -> str:
    """The plain basis of a rule's traded-instrument cost (C4)."""
    from backtest.research.grading import OPTION_BASIS
    if row["costs"] == "delivery":
        return "equity delivery on Rs 1,00,000 (costs.yaml), as charged"
    if row["costs"] == "option":
        return OPTION_TRADE_BASIS
    hold = "theta over one session, open to close (an upper bound for an intraday rule)" if TIMEFRAMES.get(row["timeframe"]) else \
        "theta over one session (at least: the record holds no hold length)"
    alerted = "index symbols and every live My strategy row" if not live_alert_row(row) else "every symbol (a live My strategy row)"
    return f"{OPTION_BASIS}; {hold}; option on {alerted}, futures round trip on cash bars (a futures proxy) on a stock research row (nothing alerted)"


OPTION_TRADE_BASIS = ("the option bought, on its real premiums (1 lot of the contract's NSE lot): option_charges.trade_net on the backtest's "
                      "cost basis (charges on the trade date's schedule, STT at the sale date, stamp duty on the buy; the measured spread and "
                      "the execution excess where the friction table charges it); theta is in the premium itself, not charged again")


def priced(row: dict, events: list[dict], costs: dict, charge: str = "registered") -> list[dict]:
    """Each closed event with its ``net_pct`` after costs: ``charge`` "registered" uses the row's ``costs`` (development), "traded" the
    instrument alerted (``traded_cost_pct``, the forward record: T-3433 C4). Every trade also carries ``cost_pct`` (what it was charged) and
    ``traded_cost_pct`` (the alerted instrument's round trip) for the gross-against-cost figures (C5)."""
    memo: dict = {}
    out = []
    for ev in events:
        if ev["gross_pct"] is None:
            continue
        registered = cost_pct(row, ev, costs, memo)
        traded = traded_cost_pct(row, ev, costs, memo) if traded_instrument(row, ev.get("symbol")) == OPTION else registered
        charged = traded if charge == "traded" else registered
        net = ev["gross_pct"] - charged
        if math.isfinite(net):
            out.append({**ev, "net_pct": net, "cost_pct": charged, "traded_cost_pct": traded})
    return out


def _line(values: list[float], days: list[str]) -> dict:
    from backtest.research.grading import moments
    from backtest.tools.flag_pole_study import line
    out = line(values, days)
    if out.get("n"):
        per = _per_day(values, days)
        out["se"] = clustered_se(values, days)
        out["day_mean"] = day_mean(values, days)
        out.update(moments(list(per.values())))
        out.update(_daily_t([per[d] for d in sorted(per)], values))
    return out


def _counts_t(counts: dict) -> float | None:
    """The per-trade t (diagnostic) from a block's value counts (net rounded to MEDIAN_DECIMALS); None without counts."""
    n = sum(counts.values())
    if n < 2:
        return None
    mu = sum(float(v) * c for v, c in counts.items()) / n
    var = sum(c * (float(v) - mu) ** 2 for v, c in counts.items()) / (n - 1)
    return round(mu / math.sqrt(var / n), 4) if var > 0 else None


def _daily_t(series: list[float], values: list[float] | None) -> dict:
    """T-3445: ``t`` (the one graded) on the DAILY net series (per-day means in day order) with a Newey-West HAC standard error
    (``grading``'s companion ``research.inference.newey_west``; lag 0 is the old day-clustered t, kept as ``t_cluster``); ``se`` is that HAC
    standard error, ``lags`` its lag, and ``t_trade`` the per-trade t (every trade independent), a diagnostic only."""
    from backtest.research.inference import newey_west, per_trade_t
    nw, cl = newey_west(series), newey_west(series, lags=0)
    return {"t": None if nw["t"] is None else round(nw["t"], 2), "se": None if nw["se"] is None else round(nw["se"], 6), "lags": nw["lags"],
            "t_cluster": None if cl["t"] is None else round(cl["t"], 2), "t_trade": None if values is None else per_trade_t(values)}


def _per_day(values: list[float], days: list[str]) -> dict:
    """{day: mean of that day's values} (finite values only)."""
    per: dict = defaultdict(list)
    for v, d in zip(values, days):
        if v is not None and math.isfinite(float(v)):
            per[d].append(float(v))
    return {d: sum(v) / len(v) for d, v in per.items()}


def _costs_of(block: dict, trades: list[dict]) -> dict:
    """T-3433 C5: the line's mean gross, mean cost charged and mean round trip of the instrument alerted, % a trade."""
    if not trades or any(t.get(k) is None for t in trades for k in ("gross_pct", "cost_pct", "traded_cost_pct")):
        return block
    n = len(trades)
    block["gross_mean"] = round(sum(t["gross_pct"] for t in trades) / n, 4)
    block["cost_mean"] = round(sum(t["cost_pct"] for t in trades) / n, 4)
    block["traded_cost_mean"] = round(sum(t["traded_cost_pct"] for t in trades) / n, 4)
    return block


def day_mean(values: list[float], days: list[str]) -> float | None:
    """Audit 13 Nov 2026: the mean of per-day means, the estimator the day-clustered t and ``se`` belong to (``mean`` is per trade)."""
    per: dict = defaultdict(list)
    for v, d in zip(values, days):
        if v is not None and math.isfinite(float(v)):
            per[d].append(float(v))
    means = [sum(v) / len(v) for v in per.values()]
    return round(sum(means) / len(means), 6) if means else None


def clustered_se(values: list[float], days: list[str]) -> float | None:
    """T-3256: the standard error of the mean of per-day means (the day-clustered t's denominator); None with fewer than two days."""
    per: dict = defaultdict(list)
    for v, d in zip(values, days):
        if v is not None and math.isfinite(float(v)):
            per[d].append(float(v))
    means = [sum(v) / len(v) for v in per.values()]
    k = len(means)
    if k < 2:
        return None
    mu = sum(means) / k
    sd = math.sqrt(sum((m - mu) ** 2 for m in means) / (k - 1))
    return round(sd / math.sqrt(k), 6)


def score(trades: list[dict], half_cut: str | None, market: dict[str, str]) -> dict:
    """n, days, mean, median, win %, t of the net; both halves; by year; by market type."""
    net, days = [t["net_pct"] for t in trades], [t["signal_day"] for t in trades]
    out = {"all": _costs_of(_line(net, days), trades), "outcomes": dict(sorted(_count(t["outcome"] for t in trades).items()))}
    if half_cut:
        first = [t for t in trades if t["signal_day"] < half_cut]
        second = [t for t in trades if t["signal_day"] >= half_cut]
        out["halves"] = {"first": _line([t["net_pct"] for t in first], [t["signal_day"] for t in first]),
                         "second": _line([t["net_pct"] for t in second], [t["signal_day"] for t in second]), "second_from": half_cut}
    by_year, by_market = defaultdict(list), defaultdict(list)
    for t in trades:
        by_year[t["signal_day"][:4]].append(t)
        by_market[market.get(t["signal_day"], "unknown")].append(t)
    out["years"] = {y: _line([t["net_pct"] for t in v], [t["signal_day"] for t in v]) for y, v in sorted(by_year.items())}
    out["market"] = {k: _line([t["net_pct"] for t in v], [t["signal_day"] for t in v]) for k, v in sorted(by_market.items())}
    return out


# T-3253 aggregate-first score path: a row with ``aggregate_first: true`` (a big universe on intraday timeframes, e.g. an oscillator on the
# F&O stocks' 5-minute bars: ~20 million events per row) never keeps its events. Each symbol's priced trades fold at once into, per
# (line, reading): per signal day [n, sum of net, wins] (exact n, mean, win %, day-clustered t and se, both halves, years and market type,
# all of which group by signal day), each block's net values counted at MEDIAN_DECIMALS (the median, within 0.5 x 10^-MEDIAN_DECIMALS of
# the event path's before its 3-decimal rounding) and the outcome counts. The per-symbol part on disk is that fold, not the events.
MEDIAN_DECIMALS = 4


def _key(line: str, reading: str) -> str:
    return f"{line}\t{reading}"


def _blocks_of(day: str, half_cut: str | None, market: dict[str, str]) -> list[str]:
    out = ["all", f"year:{day[:4]}", f"market:{market.get(day, 'unknown')}"]
    if half_cut:
        out.append("first" if day < half_cut else "second")
    return out


def fold_trades(trades: list[dict], half_cut: str | None, market: dict[str, str]) -> dict:
    """T-3253: priced trades folded per (line, reading) into what ``score_fold`` needs (JSON-ready)."""
    out: dict = {}
    for t in trades:
        net = float(t["net_pct"])
        a = out.setdefault(_key(t["line"], t["reading"]), {"days": {}, "values": {}, "outcomes": {}})
        day = a["days"].setdefault(t["signal_day"], [0, 0.0, 0, 0.0, 0.0, 0.0])
        day[0] += 1
        day[1] += net
        day[2] += 1 if net > 0 else 0
        day[3] += float(t.get("gross_pct") or 0.0)   # T-3433 C5: gross, cost charged, round trip of the instrument alerted
        day[4] += float(t.get("cost_pct") or 0.0)
        day[5] += float(t.get("traded_cost_pct") or 0.0)
        value = f"{round(net, MEDIAN_DECIMALS):.{MEDIAN_DECIMALS}f}"
        for bucket in _blocks_of(t["signal_day"], half_cut, market):
            counts = a["values"].setdefault(bucket, {})
            counts[value] = counts.get(value, 0) + 1
        a["outcomes"][t["outcome"]] = a["outcomes"].get(t["outcome"], 0) + 1
    return out


def merge_folds(into: dict, part: dict) -> dict:
    """Adds ``part`` (one symbol's ``fold_trades``) into ``into``; returns ``into``."""
    for key, a in part.items():
        b = into.setdefault(key, {"days": {}, "values": {}, "outcomes": {}})
        for day, sums in a["days"].items():
            got = b["days"].setdefault(day, [0, 0.0, 0] + [0.0] * (len(sums) - 3))
            for i, v in enumerate(sums[:len(got)]):
                got[i] += v
        for bucket, counts in a["values"].items():
            mine = b["values"].setdefault(bucket, {})
            for value, c in counts.items():
                mine[value] = mine.get(value, 0) + c
        for outcome, c in a["outcomes"].items():
            b["outcomes"][outcome] = b["outcomes"].get(outcome, 0) + c
    return into


def _median_of(counts: dict) -> float | None:
    total = sum(counts.values())
    if not total:
        return None
    ordered = sorted((float(v), c) for v, c in counts.items())
    want, seen, picks = ((total - 1) // 2, total // 2), 0, []
    for value, c in ordered:
        while len(picks) < 2 and seen <= want[len(picks)] < seen + c:
            picks.append(value)
        seen += c
        if len(picks) == 2:
            break
    return (picks[0] + picks[1]) / 2


def _agg_line(days: dict, counts: dict | None) -> dict:
    """``_line`` from per-day [n, sum, wins] (and the block's value counts for the median)."""
    n = sum(v[0] for v in days.values())
    if not n:
        return {"n": 0}
    total, wins = sum(v[1] for v in days.values()), sum(v[2] for v in days.values())
    means = [v[1] / v[0] for v in days.values() if v[0]]
    k = len(means)
    sd = math.sqrt(sum((m - sum(means) / k) ** 2 for m in means) / (k - 1)) if k >= 2 else None
    t = round(float((sum(means) / k) / (sd / math.sqrt(k))), 2) if n >= 2 and sd else None
    median = _median_of(counts or {})
    from backtest.research.grading import moments
    out = {"n": int(n), "days": k, "mean": round(total / n, 3), "median": None if median is None else round(median, 3),
           "win_pct": round(wins / n * 100, 1), "t": t, "se": None if sd is None else round(sd / math.sqrt(k), 6),
           "day_mean": round(sum(means) / k, 6), **moments(means)}
    if n >= 2:
        out.update(_daily_t([days[d][1] / days[d][0] for d in sorted(days) if days[d][0]], None))
        out["t_trade"] = _counts_t(counts or {})
    if all(len(v) >= 6 for v in days.values()):   # T-3433 C5 (a fold written before it has no cost sums)
        out.update({"gross_mean": round(sum(v[3] for v in days.values()) / n, 4), "cost_mean": round(sum(v[4] for v in days.values()) / n, 4),
                    "traded_cost_mean": round(sum(v[5] for v in days.values()) / n, 4)})
    return out


def score_fold(a: dict | None, half_cut: str | None, market: dict[str, str]) -> dict:
    """``score`` from one (line, reading)'s ``fold_trades``: the same blocks (all, outcomes, halves, years, market type)."""
    a = a or {"days": {}, "values": {}, "outcomes": {}}
    days, values = a["days"], a["values"]

    def block(name: str, keep) -> dict:
        return _agg_line({d: v for d, v in days.items() if keep(d)}, values.get(name))

    out = {"all": block("all", lambda d: True), "outcomes": dict(sorted(a["outcomes"].items()))}
    if half_cut:
        out["halves"] = {"first": block("first", lambda d: d < half_cut), "second": block("second", lambda d: d >= half_cut), "second_from": half_cut}
    out["years"] = {y: block(f"year:{y}", lambda d, y=y: d[:4] == y) for y in sorted({d[:4] for d in days})}
    kinds = sorted({market.get(d, "unknown") for d in days})
    out["market"] = {k: block(f"market:{k}", lambda d, k=k: market.get(d, "unknown") == k) for k in kinds}
    return out


def _count(items) -> dict:
    out: dict = defaultdict(int)
    for x in items:
        out[x] += 1
    return out


def one_sided_p(t: float | None) -> float | None:
    return None if t is None else 0.5 * math.erfc(t / math.sqrt(2))


def _positive(block: dict | None) -> bool:
    return bool(block and block.get("n") and (block.get("mean") or 0) > 0)


def _se(block: dict) -> float | None:
    """A block's day-clustered standard error; from mean / t for a block scored before T-3256 kept it."""
    if block.get("se") is not None:
        return float(block["se"])
    t, mean = block.get("t"), block.get("mean")
    return abs(float(mean) / float(t)) if t and mean is not None else None


def _center(block: dict) -> float | None:
    """Audit 13 Nov 2026: the mean the day-clustered ``se`` belongs to: ``day_mean`` (per-day means averaged); a block scored before it was kept
    falls back to its per-trade ``mean`` (the same when every day has one trade, as on the index lines)."""
    v = block.get("day_mean")
    if v is None:
        v = block.get("mean")
    return None if v is None else float(v)


def edge_over_control(line: dict, control: dict | None) -> dict | None:
    """T-3256: the rule line's EDGE OVER the control's same line, shaped as a line for ``tier_of``: ``all`` (the rule's n and days; mean =
    rule mean minus control mean, each the mean of per-day means (``_center``: the estimator the se belongs to); t = Welch's on the two day-clustered standard errors) and both halves' differences. None when the control
    has no trade in this line."""
    a, c = (line or {}).get("all") or {}, ((control or {}).get("all") or {})
    if not a.get("n") or not c.get("n") or _center(a) is None or _center(c) is None:
        return None
    diff = _center(a) - _center(c)
    se_a, se_c = _se(a), _se(c)
    se = math.sqrt(se_a ** 2 + se_c ** 2) if se_a is not None and se_c is not None else None
    t = round(diff / se, 2) if se else None
    halves = {}
    for half in ("first", "second"):
        h, ch = ((line or {}).get("halves") or {}).get(half) or {}, ((control or {}).get("halves") or {}).get(half) or {}
        ok = h.get("n") and ch.get("n") and _center(h) is not None and _center(ch) is not None
        halves[half] = {"n": h.get("n") or 0, "mean": round(_center(h) - _center(ch), 3) if ok else None}
    return {"all": {"n": a["n"], "days": a.get("days"), "mean": round(diff, 3), "t": t, "control_mean": c["mean"], "control_n": c["n"]},
            "halves": halves}


def tier_of(line: dict, neighbours: list[dict], holm_p: float | None, bh_q: float | None, forward: dict | None, proof: dict | None = None) -> dict:
    """The line's tier with every check and the reasons it is not higher. T-3433: PROVEN also needs every check of ``proof`` (``proof_checks``:
    the Deflated Sharpe over the family's effective trials, one untouched out-of-sample confirmation, net >= 1.5x the traded round trip);
    without it (a caller with no library context) PROVEN is out of reach. ``holm_p`` (Holm over every try counted) is a label, no check."""
    a = line.get("all") or {}
    halves = line.get("halves") or {}
    t = a.get("t")
    both = _positive(halves.get("first")) and _positive(halves.get("second"))
    pos = sum(1 for n in neighbours if _positive(n))
    common = {"n>=30": (a.get("n") or 0) >= MIN_N, "mean>0": (a.get("mean") or 0) > 0 and bool(a.get("n")), "both halves>0": both}
    proven = {**common, "t>=3": t is not None and t >= PROVEN_T, "every neighbour>0": bool(neighbours) and pos == len(neighbours),
              **(proof if proof else {"deflated Sharpe, out-of-sample and cost checks": False})}
    edge = {**common, "t>=2": t is not None and t >= EDGE_T, "most neighbours>0": bool(neighbours) and pos * 2 > len(neighbours),
            f"BH q<={BH_Q:g}": bh_q is not None and bh_q <= BH_Q}
    tier = PROVEN if all(proven.values()) else SMALL_EDGE if all(edge.values()) else NO_EDGE
    missing = [k for k, ok in (proven if tier == SMALL_EDGE else edge).items() if not ok] if tier != PROVEN else []
    reasons = [f"not {k}" for k in missing]
    f = (forward or {}).get("all") or {}
    if tier != NO_EDGE and (f.get("n") or 0) >= MIN_N and (f.get("mean") or 0) <= 0:
        tier = TIERS[TIERS.index(tier) - 1]
        reasons.append(f"forward record of {f['n']} trades has mean {f.get('mean')} % <= 0: one tier lower")
    return {"tier": tier, "neighbours_positive": f"{pos}/{len(neighbours)}", "holm_p": holm_p, "bh_q": bh_q, "checks": {"proven": proven, "small_edge": edge},
            "reasons": reasons}


def _sr(block: dict) -> float | None:
    if block.get("sr") is not None:
        return float(block["sr"])
    t, days = block.get("t"), block.get("days") or block.get("n")
    return float(t) / math.sqrt(days) if t is not None and days else None


def family_trials(result: dict, library_tries: int) -> dict:
    """T-3433 C1(a): {"trials", "sr_var", "basis"} the Deflated Sharpe of a rule's lines is taken over. The family's EFFECTIVE trials (its
    tries clustered, ``development.family``); a family scored before T-3433 has no clusters, so every declared try counts as independent
    (more trials: a higher bar). A live My strategy row was mined from the big searches (T-3121's 8.2 M grid and others): it carries every
    try the library counted, in full (the parent-search penalty, committee F7)."""
    from backtest.research.grading import sharpe_variance
    dev = result.get("development") or {}
    lines = dev.get("lines") or {}
    srs = {_key(line, reading): _sr((b or {}).get("all") or {}) for line, readings in lines.items() if PRIMARY in readings
           for reading, b in readings.items()}   # T-3351: a comparison line (no primary reading) is no trial
    fam = dev.get("family") or {}
    clusters = fam.get("clusters") or []
    if clusters:
        reps = []
        for c in clusters:
            v = [srs[k] for k in c if srs.get(k) is not None]
            if v:
                reps.append(sum(v) / len(v))
        trials = int(fam.get("effective") or len(clusters))
        basis = f"{trials} effective trials of {fam.get('tries')} tries ({fam.get('method')})"
    else:
        reps = [v for v in srs.values() if v is not None]
        trials, basis = max(len(srs), 1), f"{len(srs)} tries, each counted as independent (scored before the clustering: a higher bar)"
    sr_var = sharpe_variance(reps) if len(reps) >= 2 else sharpe_variance([v for v in srs.values() if v is not None])
    if str(result.get("detector") or "").startswith(LIVE_DETECTORS):
        trials = max(int(library_tries), trials)
        basis = f"every try the library counted ({library_tries}): this rule was chosen from the big searches, so their tries count in full"
    return {"trials": trials, "sr_var": sr_var, "basis": basis}


def proof_checks(result: dict, block: dict, forward: dict | None, family: dict) -> tuple[dict, dict]:
    """T-3433 C1: the three PROVEN checks of one line beyond the common ones, and the figures behind them.
    (a) Deflated Sharpe probability >= 0.95 over the family's trials (``family_trials``; Bailey and Lopez de Prado 2014).
    (b) one untouched confirmation: the forward record (charged as the instrument alerted) over at least 12 months, t >= 2 with the
        development sign. The holdout read once (backtest.core.holdout_once, with the owner's approval) is not wired into the library, so
        the forward record is the confirmation.
    (c) net mean a trade >= 1.5 x the round trip of the instrument alerted (development, the cost measured on the line)."""
    from backtest.research.grading import COST_MULTIPLE, DSR_MIN, OOS_DAYS, OOS_T, deflated
    a = block.get("all") or {}
    dsr = deflated(a, family["trials"], family["sr_var"])
    f = (forward or {}).get("all") or {}
    fwd = result.get("forward") or {}
    try:
        span = (date.fromisoformat(str(fwd.get("to"))) - date.fromisoformat(str(fwd.get("from")))).days
    except ValueError:
        span = 0
    same_sign = (f.get("mean") or 0) > 0 and (a.get("mean") or 0) > 0
    oos = span >= OOS_DAYS and f.get("t") is not None and f["t"] >= OOS_T and same_sign
    traded = a.get("traded_cost_mean")
    cost_ok = traded is not None and a.get("mean") is not None and float(a["mean"]) >= COST_MULTIPLE * float(traded)
    checks = {f"deflated Sharpe>={DSR_MIN:g}": dsr.get("state") == "OK" and dsr["dsr"] >= DSR_MIN,
              f"out-of-sample t>={OOS_T:g} over {OOS_DAYS}+ days": bool(oos),
              f"net>={COST_MULTIPLE:g}x traded cost": bool(cost_ok)}
    figures = {"deflated_sharpe": dsr.get("dsr"), "dsr_sr0": dsr.get("sr0"), "dsr_trials": family["trials"], "dsr_basis": family["basis"],
               "dsr_moments": dsr.get("moments"), "forward_days": span,
               "cost_check": None if traded is None else f"net {float(a['mean']):+.3f} % against {COST_MULTIPLE:g} x {float(traded):.3f} %"}
    return checks, figures


def cost_words(block: dict, row_costs: str | None) -> str:
    """T-3433 C5: the plain gross-against-cost line shown beside every grade."""
    a = block or {}
    g, c, tc = a.get("gross_mean"), a.get("cost_mean"), a.get("traded_cost_mean")
    if g is None or c is None:
        return "gross edge and cost a trade: measured on this rule's next development run"
    out = f"gross {float(g):+.3f} % a trade, cost {float(c):.3f} % ({row_costs or 'as charged'})"
    if tc is not None and abs(float(tc) - float(c)) > 1e-9:
        out += f"; the option alerted costs about {float(tc):.3f} %"
    return out + ("; the edge is eaten by costs" if 0 < float(g) <= float(c) else "")


# ------------------------------------------------------------------------------------------------- tries

def trial_rows(row: dict, version: str, evaluated_at: str) -> list[dict]:
    from backtest import trial_ledger
    names = [f"{line} · {reading}" for line, reading in declared_tries(row)]
    rows = trial_ledger.study_rows_for(row["ticket"], f"backtest.research_rules:{row['name']}", [LAYERS["development"]], evaluated_at, version,
                                       row["name"], names)
    rows += trial_ledger.study_rows_for(row["ticket"], f"backtest.research_rules:{row['name']}", [LAYERS["forward"]], evaluated_at, version,
                                        row["name"], [f"{line} · {PRIMARY}" for line, reading in declared_tries(row) if reading == PRIMARY])
    return [{**r, "source": "RESEARCH_RULE"} for r in rows]


# ------------------------------------------------------------------------------------------------- one rule

def run_events(row: dict, inputs) -> list[dict]:
    fn = detector(row)
    out = []
    for inp in inputs:
        if inp is None:
            continue
        for ev in fn(inp):
            if inp.scored(date.fromisoformat(str(ev["signal_day"])[:10])):   # T-3456: a look-back (warm-up) signal is never an event
                out.append({**ev, "symbol": inp.symbol})
    return out


def _members(data: Data, symbol: str, events: list[dict]) -> list[dict]:
    """T-3448: the events of days ``symbol`` was in F&O (``Data.keep_members``); a stand-in Data without it keeps them all."""
    keep = getattr(data, "keep_members", None)
    return keep(symbol, events) if keep is not None else events


def rule_symbols(row: dict, data: Data) -> list[str]:
    """The row's universe; a detector module's ``wants_symbol(row, symbol)`` (T-3244: a watchlist) skips the others before any bar is read."""
    module = importlib.import_module(str(row["detector"]).split(":", 1)[0])
    wanted = getattr(module, "wants_symbol", None)
    return [s for u in row["universe"] for s in data.symbols(u) if wanted is None or wanted(row, s)]


class DevelopmentUnfinished(RuntimeError):
    """T-3244: the night's budget ran out inside a rule's development run; the symbols done are kept and the rest run first next night."""


def _symbol_file(folder: Path, symbol: str) -> Path:
    return folder / ("".join(ch if ch.isalnum() else "_" for ch in symbol) + ".json")


def development_block(row: dict, data: Data, costs: dict, market: dict, parts: Path | None = None, key: str | None = None,
                      deadline: float | None = None) -> dict:
    """Every line x reading on development, scored. T-3244: with ``parts`` each symbol's events are kept under ``parts`` for this ``key``
    (rule version and development span), so a rule too heavy for one night's budget (``deadline``, monotonic seconds) finishes over several
    nights (DevelopmentUnfinished) instead of overrunning the job's timeout."""
    dev = sorted(data.development)
    half_cut = dev[len(dev) // 2] if dev else None
    symbols = rule_symbols(row, data)
    if row.get("aggregate_first"):
        return _development_aggregated(row, data, costs, market, parts, key, deadline, dev, half_cut, symbols)
    events: list[dict] = []
    basis = None
    for done, s in enumerate(symbols):
        part = _symbol_file(parts, s) if parts is not None else None
        kept = _read_json(part) if part is not None else None
        if kept and kept.get("key") == key:
            events += kept["events"]
            basis = futures_bars.merge(basis, kept.get("futures"))
            continue
        if deadline is not None and _time.monotonic() >= deadline:
            raise DevelopmentUnfinished(f"development {done}/{len(symbols)} symbols done when tonight's budget ran out: the symbols done are kept and it carries on")
        got = symbol_part(row, data, s, costs, market, half_cut)
        if part is not None:
            _write_json(part, {"key": key, **got})
        events += got["events"]
        basis = futures_bars.merge(basis, got["futures"])
    trades = priced(row, events, costs)
    groups: dict = defaultdict(list)
    for t in trades:
        groups[(t["line"], t["reading"])].append(t)
    lines: dict = {}
    for line, reading in declared_tries(row) + comparison_lines(row):
        lines.setdefault(line, {})[reading] = score(groups.get((line, reading), []), half_cut, market)
    series = {_key(line, reading): _per_day([t["net_pct"] for t in groups.get((line, reading), [])],
                                            [t["signal_day"] for t in groups.get((line, reading), [])]) for line, reading in declared_tries(row)}
    return {"span": [dev[0], dev[-1]] if dev else None, "sessions": len(dev), "holdout_from": data.holdout_from, "symbols": len(symbols),
            "signals": len(events), "lines": lines, "family": family_of(series), "series": _series_rounded(series),
            "futures_basis": futures_bars.summary(basis)}


def futures_daily(row: dict) -> bool:
    """T-3454: a day-candle row charged as futures: its development trades are priced on the dated futures day bars."""
    return row.get("costs") == FUTURES and row.get("timeframe") in TIMEFRAMES and not TIMEFRAMES[row["timeframe"]]


def _development_events(row: dict, data: Data, symbol: str, costs: dict) -> tuple[list[dict], dict | None]:
    """One symbol's development events (F&O members only) and, for a day futures row, priced on its dated futures day bars
    (``futures_bars.reprice``: the trades and their counts); any other row: the events as detected, no counts."""
    got = _members(data, symbol, run_events(row, [development_input(row, data, symbol)]))
    if not futures_daily(row):
        return got, None
    return futures_bars.reprice(got, data, symbol, fo_name(symbol), costs)


def symbol_part(row: dict, data: Data, symbol: str, costs: dict, market: dict, half_cut: str | None) -> dict:
    """One symbol's development part, as kept under the rule's parts folder (with its key): its events, or for an ``aggregate_first`` row its
    priced fold and signal count (T-3253); the futures day-bar counts either way. T-3634: the night's workers write these, symbol by symbol."""
    got, counts = _development_events(row, data, symbol, costs)
    if row.get("aggregate_first"):
        return {"signals": len(got), "aggregate": fold_trades(priced(row, got, costs), half_cut, market), "futures": counts}
    return {"events": got, "futures": counts}


def part_done(parts: Path, symbol: str, key: str, row: dict) -> bool:
    """True when ``symbol``'s development part of this ``key`` is kept (what ``development_block`` reads back instead of running it)."""
    kept = _read_json(_symbol_file(parts, symbol))
    return bool(kept) and kept.get("key") == key and (not row.get("aggregate_first") or "aggregate" in kept)


def dev_context(data: Data) -> tuple[dict, str | None]:
    """The development market types (``market_of`` NIFTY's development day bars) and the halves' cut, once per night."""
    memo = data.__dict__.get("_dev_context")
    if memo is None:
        dev = sorted(data.development)
        memo = (market_of([b for b in data.nifty_daily() if _iso(b) in data.development]), dev[len(dev) // 2] if dev else None)
        data.__dict__["_dev_context"] = memo
    return memo


def _series_rounded(series: dict) -> dict:
    """T-3446: every try's daily net development series, kept in the rule's development cache (never in latest.json) for the whole-search
    correction (``backtest.research.search_correction``)."""
    return {k: {d: round(float(v), 6) for d, v in sorted(days.items())} for k, days in series.items()}


def family_of(series: dict) -> dict:
    """T-3433 C1(a): the rule family's tries clustered by their daily net results (``grading.effective_trials``): the effective number of
    independent trials the Deflated Sharpe Ratio counts, and the clusters (try keys "line<TAB>reading")."""
    from backtest.research.grading import effective_trials
    return effective_trials(series)


def _development_aggregated(row: dict, data: Data, costs: dict, market: dict, parts: Path | None, key: str | None, deadline: float | None,
                            dev: list[str], half_cut: str | None, symbols: list[str]) -> dict:
    """T-3253: ``development_block`` for an ``aggregate_first`` row: each symbol's events are priced and folded (``fold_trades``) at once and
    dropped; the per-symbol part keeps the fold and the signal count, never the events."""
    total: dict = {}
    signals = 0
    basis = None
    for done, s in enumerate(symbols):
        part = _symbol_file(parts, s) if parts is not None else None
        kept = _read_json(part) if part is not None else None
        if kept and kept.get("key") == key and "aggregate" in kept:
            merge_folds(total, kept["aggregate"])
            signals += int(kept.get("signals") or 0)
            basis = futures_bars.merge(basis, kept.get("futures"))
            continue
        if deadline is not None and _time.monotonic() >= deadline:
            raise DevelopmentUnfinished(f"development {done}/{len(symbols)} symbols done when tonight's budget ran out: the symbols done are kept and it carries on")
        got = symbol_part(row, data, s, costs, market, half_cut)
        if part is not None:
            _write_json(part, {"key": key, **got})
        merge_folds(total, got["aggregate"])
        signals += got["signals"]
        basis = futures_bars.merge(basis, got["futures"])
    lines: dict = {}
    for line, reading in declared_tries(row) + comparison_lines(row):
        lines.setdefault(line, {})[reading] = score_fold(total.get(_key(line, reading)), half_cut, market)
    series = {_key(line, reading): {d: v[1] / v[0] for d, v in ((total.get(_key(line, reading)) or {}).get("days") or {}).items() if v[0]}
              for line, reading in declared_tries(row)}
    return {"span": [dev[0], dev[-1]] if dev else None, "sessions": len(dev), "holdout_from": data.holdout_from, "symbols": len(symbols),
            "signals": signals, "lines": lines, "family": family_of(series), "series": _series_rounded(series),
            "futures_basis": futures_bars.summary(basis), "scored": "aggregate-first (T-3253): exact n, mean, win %, t; median at "
                                                         f"{MEDIAN_DECIMALS}-decimal net values"}


def forward_events(row: dict, data: Data, symbol: str, session: date) -> list[dict]:
    """One symbol's forward events of the primary reading (F&O members only)."""
    return _members(data, symbol, run_events(row, [forward_input(row, data, symbol, session)]))


def forward_block(row: dict, data: Data, costs: dict, market: dict, session: date) -> tuple[dict, list[dict]]:
    """The primary reading after ``registered``, scored, and the session's signals."""
    symbols = rule_symbols(row, data)
    done = data.__dict__.get("_forward_done")   # T-3634: the night's workers read each symbol's forward events for every rule at once
    if done is None:
        events = [ev for s in symbols for ev in forward_events(row, data, s, session)]
    else:
        missing = [s for s in symbols if (row["name"], s) not in done]
        if missing:
            raise DevelopmentUnfinished(f"forward {len(symbols) - len(missing)}/{len(symbols)} symbols read when tonight's budget ran out: "
                                        "it carries on next night")
        events = [ev for s in symbols for ev in done[(row["name"], s)]]
    trades = priced(row, events, costs, charge="traded")   # T-3433 C4: charged as the instrument alerted
    lines, series = {}, {}
    for line, reading in declared_tries(row):
        if reading == PRIMARY:
            mine = [t for t in trades if t["line"] == line]
            lines[line] = score(mine, None, market)
            # T-3451: the primary line's daily forward net series, read by the decay monitor (backtest.research.decay)
            series[line] = {d: round(v, 6) for d, v in sorted(_per_day([t["net_pct"] for t in mine], [t["signal_day"] for t in mine]).items())}
    fired = [ev for ev in events if ev["signal_day"] == session.isoformat()]
    still_open = sum(1 for ev in events if ev["gross_pct"] is None)
    return {"from": (row["registered"]).isoformat(), "to": session.isoformat(), "signals": len(events), "open": still_open, "lines": lines,
            "series": series, "cost_basis": traded_basis(row)}, fired


# T-3367 (review 12 Nov, F10: the cached development figure was keyed on the rule version and the dev span only, so a costs.yaml change,
# re-adjusted bars or an edited shared helper served a stale figure). The key also holds three input digests, each only of what that
# rule's development run reads, so an unrelated change reruns nothing:
#   costs: the cost the row's own model charges (futures: fee_pct of every development session; delivery: the equity_delivery block and
#          tariff_round_trip on fixed probes), so a cost edit of another instrument or a forward-only charge keeps the figure;
#   bars:  the development bars themselves (sessions in the split only) of every symbol and bar size the row reads, plus NIFTY's day
#          bars (market type). Never file mtimes as the key: a file's (size, mtime_ns) only says when its digest must be computed again
#          (BARS_MEMO), so a rewrite with the same bars (another job's fetch, a later-year append) keeps the figure;
#   code:  the detector module's import closure (backtest.core.closure) hashed by meaning (gate_store: comments and docstrings do not
#          count), stopped at the library runner and the bar reader (CODE_STOP: their output is the bars digest).
BARS_MEMO = "bars_digest.json"
CODE_STOP = ("backtest.research_rules", "backtest.core", "backtest.core.data", "backtest.trial_ledger")
EQUITY_PROBES = ((100.0, 102.0), (1000.0, 980.0), (5000.0, 5100.0))
_CODE_DIGESTS: dict[str, str] = {}


def code_digest(row: dict) -> str:
    """sha256 (16 hex) of the meaning of every repository file the row's detector module imports (CODE_STOP not entered)."""
    module = str(row["detector"]).split(":", 1)[0]
    if module not in _CODE_DIGESTS:
        from backtest.core import closure, gate_store
        files = closure.import_closure((module,), stop=CODE_STOP, cut=gate_store.NOT_RESULT_INPUTS, root=closure.ROOT)
        digest = hashlib.sha256(module.encode() + b"\n")
        for rel in files:
            digest.update(rel.encode() + b"\n")
            digest.update(hashlib.sha256(gate_store._versioned_source(rel, (closure.ROOT / rel).read_bytes())).digest())
        _CODE_DIGESTS[module] = digest.hexdigest()[:16]
    return _CODE_DIGESTS[module]


def costs_digest(row: dict, data: Data, costs: dict) -> str:
    """sha256 (16 hex) of the cost the row's development run charges (``cost_pct``): only its own instrument's figures; once per instrument
    and night (T-3634)."""
    memo = data.__dict__.setdefault("_costs_digests", {})   # cleared at the start of every night (one costs table a night)
    friction = None
    if row["costs"] == "option":   # the option charge reads the measured spread table per file state: the digest follows it
        from option_charges import load_friction
        friction = load_friction()
    held = memo.get(row["costs"])
    if held is None or held[0] is not friction:
        held = memo[row["costs"]] = (friction, _costs_digest(row, data, costs, friction))
    return held[1]


def _costs_digest(row: dict, data: Data, costs: dict, friction: dict | None) -> str:
    if row["costs"] == "option":
        from option_charges import backtest_costs
        body: Any = [backtest_costs(costs), friction]   # every rate and the measured spread table the option charge reads
    elif row["costs"] == "futures":
        from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
        body = [[d, round(fee_pct(costs, date.fromisoformat(d)), 10)] for d in sorted(data.development)]
    else:
        from option_charges import tariff_round_trip
        block = costs["equity_delivery"]
        probes = []
        for entry, exit_price in EQUITY_PROBES:
            qty = max(int(DELIVERY_NOTIONAL // entry), 1)
            probes += [(lambda o: None if o is None else round(o["total"], 8))(tariff_round_trip(entry, exit_price, qty, side, block, "equity_delivery"))
                       for side in ("BUY", "SELL")]
        body = [block, probes]
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _source_stats(data: Data, kind: str, symbol: str) -> list | None:
    """(path, size, mtime_ns) of the files the bar cache reads for (kind, symbol), without year partitions after the holdout start
    (they hold no development bar); None when the data has no file cache (a test's bars)."""
    paths = getattr(getattr(data, "cache", None), "_paths", None)
    if paths is None:
        return None
    last_year = int(str(data.holdout_from)[:4]) if data.holdout_from else None
    out = []
    for path in paths(kind, symbol):
        if last_year is not None and path.name.endswith(".json.gz") and path.name[:4].isdigit() and int(path.name[:4]) > last_year:
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        out.append([path.as_posix(), st.st_size, st.st_mtime_ns])
    return out


def series_digest(data: Data, kind: str, symbol: str) -> str:
    """sha256 (16 hex) of (kind, symbol)'s development bars (sessions in the split, and the warm-up span before it), memoised per night and, by its source files' stats,
    across nights (``data.bars_memo``): stats that differ only mean the bars are read and hashed again."""
    memo = data.__dict__.setdefault("_series_digests", {})
    name = f"{kind}|{symbol}"
    if name in memo:
        return memo[name]
    stats, stored = _source_stats(data, kind, symbol), getattr(data, "bars_memo", {}).get(name)
    if stats is not None and stored and stored.get("stats") == stats:
        memo[name] = stored["digest"]
        return memo[name]
    bars = data.daily(symbol) if kind == "day" else data.intraday(symbol, int(kind[:-len("minute")]))
    digest = hashlib.sha256(name.encode() + b"\n")
    first = min(data.development) if data.development else ""
    for b in bars:   # T-3456: the bars before the development span too (a row's warm-up reads the last of them)
        if b.session.isoformat() in data.development or b.session.isoformat() < first:
            stamp = getattr(b, "ts", None)
            digest.update(repr((stamp.isoformat() if stamp else b.session.isoformat(), b.open, b.high, b.low, b.close,
                                getattr(b, "volume", None))).encode())
    memo[name] = digest.hexdigest()[:16]
    if stats is not None:
        data.__dict__.setdefault("bars_memo", {})[name] = {"stats": stats, "digest": memo[name]}
    return memo[name]


def row_series(row: dict, data: Data, symbols: list[str] | None = None) -> list[tuple[str, str]]:
    """(kind, symbol) of every development series the row reads, sorted: day bars (and its bar size) of each symbol, NIFTY's day bars,
    NIFTY's bars of its size (``nifty_bars``) and India VIX's day bars (``vix_bars``) when it reads them."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    minutes = TIMEFRAMES[row["timeframe"]]
    nifty = INDEX_SPOT_NAMES["NIFTY"]
    series = [("day", nifty)]
    for symbol in (rule_symbols(row, data) if symbols is None else symbols):
        series += [("day", symbol)] + ([(f"{minutes}minute", symbol)] if minutes else [])
    if minutes and (row.get("params") or {}).get("nifty_bars"):
        series.append((f"{minutes}minute", nifty))
    if (row.get("params") or {}).get("vix_bars"):
        series.append(("day", VIX_SYMBOL))
    return sorted(set(series))


def bars_digest(row: dict, data: Data) -> str:
    """sha256 (16 hex) of every development series the row reads: day bars (and its bar size) of each symbol, NIFTY's day bars (market type)
    and NIFTY's bars of the row's size when it reads them (``nifty_bars``), India VIX's day bars when it reads them (``vix_bars``), and the
    F&O end-of-day store's development files (each day's file sha256 and layout, and the strike band) when it reads them (``fo_eod``)."""
    parts = [[kind, symbol, series_digest(data, kind, symbol)] for kind, symbol in row_series(row, data)]
    if (row.get("params") or {}).get("fo_eod"):
        files = [f for f in data.fo_eod_files(data.holdout_from) if f[0] in data.development]
        parts.append(["fo_eod", FO_EOD_BAND, hashlib.sha256(json.dumps(files).encode()).hexdigest()[:16]])
    if futures_daily(row):   # T-3454: the dated futures day bars it is priced on (the store's development files) and the pricing's meaning
        try:
            files = [f for f in data.fo_eod_files(data.holdout_from) if f[0] in data.development]
        except FileNotFoundError:
            files = None   # no store: priced as the labelled cash proxy; the store's arrival reruns it
        from backtest.core.nse_adjustments import load as adjustments
        parts.append(["futures_daily", futures_bars.PRICING_VERSION, hashlib.sha256(json.dumps([files, adjustments()], sort_keys=True,
                                                                                                default=str).encode()).hexdigest()[:16]])
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def dev_inputs(row: dict, data: Data, costs: dict) -> dict[str, str]:
    """T-3367: the input digests of a row's development figure (costs, bars, code). A row graded against the option alerted adds the
    option round-trip model (12 Dec 2026: the corrected cost left the saved figures standing)."""
    out = {"costs": costs_digest(row, data, costs), "bars": bars_digest(row, data), "code": code_digest(row)}
    if row["costs"] != OPTION and any(traded_instrument(row, s) == OPTION for s in rule_symbols(row, data)):
        from backtest.research.grading import option_model_digest
        out["option_model"] = option_model_digest()
    return out


def _holdout_summary() -> list[dict]:
    from backtest.core import holdout_once
    return holdout_once.summary()


# T-3446: the development cache's format. "series/1" adds every try's daily net series (the whole-search correction reads it); a figure
# cached before it has no series, so its key differs and it reruns once ("cache format" in development_rerun_because).
# "series/2" (T-3346 / T-3388): the market-type split reads the one regime label (market_of), not the cup-and-handle study's average
# rule, so every cached figure reruns once (the planned recompute; the per-row night share spreads it over nights).
# "series/3" (T-3456): a development run reads the row's warmup_sessions before the development span as indicator warm-up (signals on them
# never scored), so every cached figure reruns once.
DEV_FORMAT = "series/3"


def _dev_key(row: dict, version: str, data: Data, inputs: dict | None = None) -> str:
    dev = sorted(data.development)
    parts = [version, dev[:1], dev[-1:], len(dev), data.holdout_from, DEV_FORMAT]
    if inputs is not None:
        parts.append(sorted(inputs.items()))
    if getattr(data, "fo_membership", False):   # T-3448: kept events were cut to the members of that history
        history = data.fo_history
        parts.append(["fo_membership", history.coverage if history else None, len(history.rows) if history else 0])
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


def row_key(row: dict, data: Data, costs: dict) -> tuple[str, dict, str]:
    """(rule version, input digests, development cache key) of a row, once per night (the night's plan and ``run_rule`` share it)."""
    memo = data.__dict__.setdefault("_row_keys", {})   # cleared at the start of every night
    version = rule_version(row)
    if (row["name"], version) not in memo:
        inputs = dev_inputs(row, data, costs)
        memo[(row["name"], version)] = (version, inputs, _dev_key(row, version, data, inputs))
    return memo[(row["name"], version)]


def run_rule(row: dict, data: Data, costs: dict, session: date, out_dir: Path, deadline: float | None = None) -> dict:
    started = _time.monotonic()
    nifty = data.nifty_daily()
    dev_market = dev_context(data)[0]
    fwd_market = market_of([b for b in nifty if b.session <= session])
    version, inputs, key = row_key(row, data, costs)
    cache_file = out_dir / "dev" / f"{row['name']}.json"
    cached = _read_json(cache_file)
    rerun_because = None
    if cached and cached.get("key") == key:
        dev, reused = cached["development"], True
    else:
        if cached:   # T-3367: which input made the cached figure stale, in the night's result
            old = cached.get("inputs") or {}
            rerun_because = ([k for k in sorted(inputs) if old.get(k) != inputs[k]] if old else ["inputs not recorded"]) \
                + (["rule version"] if cached.get("version") != version else []) \
                + (["cache format"] if cached.get("format") != DEV_FORMAT else [])
        parts = out_dir / "dev" / row["name"]
        dev, reused = development_block(row, data, costs, dev_market, parts, key, deadline), False
        series = dev.pop("series", None)
        _write_json(cache_file, {"key": key, "version": version, "inputs": inputs, "format": DEV_FORMAT, "development": dev, "series": series})
        for part in (parts.glob("*.json") if parts.is_dir() else ()):   # the whole figure is cached now: its per-symbol parts go
            part.unlink()
    fwd, fired = forward_block(row, data, costs, fwd_market, session)
    pass_rule = getattr(detector(row), "pass_rule", None)   # T-3351: a pre-registration's development pass rule, a label
    return {"pass_rule": pass_rule(dev) if pass_rule else None,"name": row["name"], "title": row["title"], "ticket": row["ticket"], "source": row["source"], "preregistration": row["preregistration"],
            "detector": row["detector"], "universe": row["universe"], "timeframe": row["timeframe"], "sides": row["sides"], "costs": row["costs"],
            "registered": row["registered"].isoformat(), "nearest_class": row.get("nearest_class"), "status": STATUS, "version": version,
            "state": "OK", "development": dev, "development_reused": reused, "development_rerun_because": rerun_because,
            "development_inputs": inputs, "forward": fwd, "fired": fired, "futures_proxy": _futures_proxy(row, data, dev),
            "cell_fields": cell_fields(row), "seconds": round(_time.monotonic() - started, 1)}


def _futures_proxy(row: dict, data: Data, dev: dict | None = None) -> dict | None:
    """T-3454: a futures-cost row scored on cash / index bars (an intraday row; a day row while the F&O store is missing): its label and the
    measured basis drift (backtest.research.futures_proxy). A day row priced on the dated futures day bars has none (its development
    figure's ``futures_basis`` says FUTURES_DAILY_BARS; its forward record stays the cash proxy, ``forward.cost_basis``)."""
    if row["costs"] != FUTURES:
        return None
    if futures_daily(row) and ((dev or {}).get("futures_basis") or {}).get("basis") == futures_bars.FUTURES_DAILY:
        return None
    from backtest.research.futures_proxy import measured
    return measured(data, rule_symbols(row, data), fo_name)


def cell_fields(row: dict) -> list[str] | None:
    """T-3249: the names of the ``|``-separated parts of the detector's lines (its ``cell_fields``), when each line is one cell of a split
    (e.g. timeframe | side | market type); None for a detector whose lines are not cells."""
    fields = getattr(detector(row), "cell_fields", None)
    return list(fields) if fields else None


def cells_basis(tries: int, cells: int) -> str:
    """The plain label of the market-type cells (T-3249)."""
    return (f"RESEARCH · NOT CERTIFIED. {cells} cells: rule x timeframe x side x market type at signal time (the backtest's regime label: "
            "NIFTY's daily trend as of the previous close, backtest.selection.regime, the gate cells' TREND_UP / RANGE / TREND_DOWN). "
            f"A big search: every cell is a try of its rule family, so PROVEN's deflated Sharpe counts the family's effective tries; SMALL "
            f"EDGE needs a false-discovery q <= {BH_Q:g} by rule family over the scored lines. Holm over every try the library counted "
            f"({tries}) is shown as a label. A cell with a no-signal CONTROL (same universe, timeframe and hold) shows its edge over the "
            "control's same cell beside the grade (edge_over_control_pct, edge_t); the grade is the cell's own net. Net after costs on the "
            "underlying, paper, not advice.")


def market_cells(results: list[dict]) -> list[dict]:
    """T-3249: one row per cell (rule x every cell field, e.g. timeframe x side x market type) of every rule whose lines are cells, with the
    primary reading's development n, win %, after-cost mean and t, its forward n and mean, and the line's tier (Holm over every try counted,
    BH over every registered primary line). RESEARCH, NOT CERTIFIED."""
    out = []
    for r in results:
        fields = r.get("cell_fields")
        if not fields:
            continue
        for line, t in (r.get("tiers") or {}).items():
            parts = line.split("|")
            if len(parts) != len(fields):
                continue
            p, f = t.get("primary") or {}, t.get("forward") or {}
            out.append({"rule": r["name"], "line": line, **dict(zip(fields, parts)), "n": p.get("n"), "win_pct": p.get("win_pct"), "mean_net_pct": p.get("mean"),
                        "t": p.get("t"), "tier": t.get("tier"), "holm_p": t.get("holm_p"), "bh_q": t.get("bh_q"),
                        "neighbours_positive": t.get("neighbours_positive"), "forward_n": f.get("n"), "forward_mean_net_pct": f.get("mean"),
                        "control_mean_net_pct": t.get("control_mean_net_pct"), "edge_over_control_pct": t.get("edge_over_control_pct"),
                        "edge_t": t.get("edge_t"), "graded_on": t.get("graded_on"), "basis": t.get("basis")})
    order = {PROVEN: 0, SMALL_EDGE: 1, NO_EDGE: 2}
    return sorted(out, key=lambda x: (order.get(x["tier"], 3), x["rule"], x["line"]))


# ------------------------------------------------------------------------------------------------- the library's tiers

def registered_primary_lines(registry: dict) -> list[tuple[str, str]]:
    """T-3363: (rule, line) of every registered rule's primary reading, scored tonight or not (controls are no rules). A row whose detector
    cannot be read still counts as one line, so the BH denominator never shrinks with the night's budget or a broken detector."""
    out = []
    for row in registry["rules"]:
        if _is_control(row["name"]):
            continue
        try:
            lines = sorted({line for line, reading in declared_tries(row) if reading == PRIMARY})
        except Exception:  # noqa: BLE001 - counted, never dropped: one line for the row
            lines = []
        out += [(row["name"], line) for line in lines] or [(row["name"], "")]
    return out


def tiers(results: list[dict], library_tries: int, controls: dict[str, dict] | None = None,
          registered: list[tuple[str, str]] | None = None, survivors: bool = False) -> None:
    """Adds ``tiers`` to every rule result (T-3433, method audit 13 Nov 2026 section C):
    * graded on the line's RAW net after costs (C3: the owner trades the money); where a no-signal control matches, its edge over the control
      is shown beside as a label (``edge_over_control_pct``, ``edge_t``), never a check;
    * SMALL EDGE's q is hierarchical BH over the rule families (C2, ``grading.hierarchical_bh``): only SCORED lines enter; a registered line
      with no development result yet is NOT SCORED YET (never a p of 1, never a grade);
    * PROVEN adds the Deflated Sharpe over the family's effective trials, one untouched out-of-sample confirmation and net >= 1.5x the
      traded round trip (C1, ``proof_checks``); Holm over every try counted (``library_tries``) stays as a label (``holm_p``);
    * every line carries its gross edge against its cost a trade (C5, ``cost_words``);
    * T-3368: ``survivors`` (the F&O stocks are today's list for every date, point-in-time membership off) caps a FNO_STOCKS
      line at NO EDGE ("survivors only"): stocks that left F&O are missing, so a stock figure is biased upward."""
    from backtest.baseline import holm
    from backtest.research.grading import hierarchical_bh
    controls = controls or {}
    primary_p, families, graded = {}, defaultdict(dict), {}
    for r in results:
        control = controls.get(r.get("control_key")) if r.get("control_key") else None
        control_lines = ((control or {}).get("development") or {}).get("lines") or {}
        for line, readings in ((r.get("development") or {}).get("lines") or {}).items():
            if PRIMARY not in readings:
                continue
            edge = edge_over_control(readings[PRIMARY], (control_lines.get(line) or {}).get(PRIMARY)) if control else None
            if edge is not None:
                basis = (f"graded on its own net after costs; beside it, the edge over {control['name']} (no signal: an entry every Nth candle, "
                         f"same line {line}), a label only")
            elif control:
                basis = f"graded on its own net after costs ({control['name']} has no trade in this line)"
            elif r.get("control_missing"):
                basis = f"graded on its own net after costs (its control {r['control_missing']} has no result yet)"
            else:
                basis = "graded on its own net after costs (no control)"
            key = (r["name"], line)
            graded[key] = (edge, control["name"] if edge is not None else None, basis)
            primary_p[key] = one_sided_p((readings[PRIMARY].get("all") or {}).get("t"))
            families[r["name"]][key] = primary_p[key]
    adjusted = holm(primary_p, HOLM_ALPHA, m=library_tries)   # a label: every counted try is in m; the unscored ones at p = 1
    q = hierarchical_bh(families, BH_Q)
    names = {r.get("name") for r in results}
    waiting = defaultdict(list)
    for name, line in registered or []:
        if name in names:
            waiting[name].append(line)
    for r in results:
        r["tiers"] = {}
        lines = ((r.get("development") or {}).get("lines") or {})
        family = family_trials(r, library_tries) if lines else None
        for line, readings in lines.items():
            if PRIMARY not in readings:
                continue
            key = (r["name"], line)
            neighbours = [(v.get("all") or {}) for k, v in readings.items() if k != PRIMARY]
            fwd = ((r.get("forward") or {}).get("lines") or {}).get(line)
            edge, control_name, basis = graded[key]
            checks, proof = proof_checks(r, readings[PRIMARY], fwd, family)
            hb = q.get(key) or {}
            got = tier_of(readings[PRIMARY], neighbours, (adjusted.get(key) or (None,))[0], hb.get("q"), fwd, checks)
            if survivors and FNO_STOCKS in (r.get("universe") or ()) and got["tier"] != NO_EDGE:
                got["reasons"].append(f"survivors only: today's F&O list for every date, so at most {NO_EDGE} (was {got['tier']})")
                got["tier"] = NO_EDGE
            got["primary"] = readings[PRIMARY].get("all")
            got["forward"] = (fwd or {}).get("all")
            e = (edge or {}).get("all") or {}
            a = readings[PRIMARY].get("all") or {}
            matched = ((r.get("matched_control") or {}).get(line))   # T-3444: the MAIN baseline (research run), a label like the rest
            got.update({"graded_on": "raw net", "control": control_name, "basis": basis, "matched_control": matched,
                        "baseline": "matched random-entry control" if matched else ("every-Nth-candle control (diagnostic)" if control_name else None),
                        "t_basis": "daily net series, Newey-West HAC (T-3445)", "t_trade": a.get("t_trade"), "t_cluster": a.get("t_cluster"),
                        "trades": a.get("n"), "sessions": a.get("days"),
                        "control_mean_net_pct": e.get("control_mean"), "edge_over_control_pct": e.get("mean"), "edge_t": e.get("t"),
                        "family_q": hb.get("family_q"), "family_selected": hb.get("selected"), "bh_families": hb.get("families"),
                        **proof, "gross_mean_pct": a.get("gross_mean"), "cost_mean_pct": a.get("cost_mean"),
                        "traded_cost_mean_pct": a.get("traded_cost_mean"), "cost_words": cost_words(a, r.get("costs")),
                        "forward_cost_basis": (r.get("forward") or {}).get("cost_basis")})
            r["tiers"][line] = got
        for line in waiting.get(r.get("name"), []):
            if line and line not in r["tiers"]:
                r["tiers"][line] = {"tier": NOT_SCORED, "reasons": ["not scored yet: its development run waits for a night's budget"],
                                    "basis": "not scored yet: never graded until scored"}


SEARCH_CACHE = "search_correction.json"
SEARCH_KEEP = ("state", "reason", "trials", "sessions", "reps_asked", "reps_done", "seed", "mean_block", "block_rule", "alpha", "max_t", "best",
               "best_naive_t", "max_naive_t", "spa_p", "spa_lower_p", "spa_upper_p", "white_rc_p", "critical_t", "significant", "threshold",
               "seconds", "reused", "basis", "sources")


def whole_search(results: list[dict], out: Path, library_tries: int, lines_registered: int, cfg: dict | None = None,
                 deadline: float | None = None) -> dict:
    """T-3446: the whole-search correction over every scored rule's tries, added to each line's tier as labels (``evidence_tier``,
    ``by_q``, ``spa_t``, ``beats_search``); the grade itself (``tier``, D-014's PROVEN) is never touched. Reads each rule's daily series
    from its development cache (``dev/<rule>.json``), so a rule not run tonight still counts; the bootstrap is reused when no rule's
    development key changed (``search_correction.run_cached``) and is cut to the night's remaining budget. Returns the summary for
    latest.json (the per-try table stays in ``search_correction.json``)."""
    from backtest.core import holdout_once
    from backtest.research import search_correction as sc
    from backtest.research.grading import COST_MULTIPLE
    cfg = sc.settings() if cfg is None else {**sc.DEFAULTS, **cfg}
    series, parts, missing = {}, [], []
    for r in results:
        cached = _read_json(out / "dev" / f"{r['name']}.json") or {}
        got = cached.get("series") if cached.get("format") == DEV_FORMAT else None
        if not got:
            missing.append(r["name"])
            continue
        parts.append([r["name"], cached.get("key")])
        for k, days in got.items():
            series[f"{r['name']}\t{k}"] = days
    if deadline is not None:   # never past the night's research budget (at least one chunk runs; a short run is PARTIAL)
        cfg = {**cfg, "max_seconds": min(float(cfg["max_seconds"]), max(0.0, deadline - _time.monotonic()))}
    got = sc.run_cached(series, sorted(parts), cfg, out / SEARCH_CACHE) if series else \
        {"state": "UNAVAILABLE", "reason": "no rule has a daily series on file yet"}
    primary_p = {(r["name"], line): one_sided_p((t.get("primary") or {}).get("t")) for r in results
                 for line, t in (r.get("tiers") or {}).items() if t.get("tier") != NOT_SCORED}
    by = sc.benjamini_yekutieli(primary_p, m=lines_registered)
    holdouts = holdout_once.ledger_rows()
    per = got.get("per_try") or {}
    for r in results:
        dev_lines = ((r.get("development") or {}).get("lines") or {})
        for line, t in (r.get("tiers") or {}).items():
            if t.get("tier") == NOT_SCORED:
                continue
            readings = dev_lines.get(line) or {}
            a = (readings.get(PRIMARY) or {}).get("all") or {}
            neighbours = [(v.get("all") or {}) for k, v in readings.items() if k != PRIMARY]
            halves = (readings.get(PRIMARY) or {}).get("halves") or {}
            traded = a.get("traded_cost_mean")
            try_key = f"{r['name']}\t{_key(line, PRIMARY)}"
            t.update(sc.evidence_tier(search=got, line_try=try_key, by_q=by.get((r["name"], line)), fdr_q=float(cfg["fdr_q"]),
                                      holdout=sc.holdout_result(r["name"], line, holdouts), forward=t.get("forward"),
                                      halves_positive=_positive(halves.get("first")) and _positive(halves.get("second")),
                                      neighbours_positive=all((n.get("mean") or 0) > 0 for n in neighbours),
                                      cost_ok=traded is not None and a.get("mean") is not None
                                      and float(a["mean"]) >= COST_MULTIPLE * float(traded), min_n=MIN_N, t_min=EDGE_T))
            t.update({"by_q": by.get((r["name"], line)), "spa_t": (per.get(try_key) or {}).get("t"),
                      "beats_search": (per.get(try_key) or {}).get("beats_search")})
    q = float(cfg["fdr_q"])
    summary = {k: got.get(k) for k in SEARCH_KEEP if k in got}
    words = (f"best try t {got.get('max_t')} (read alone t {got.get('best_naive_t')}), SPA p {got.get('spa_p')}, Reality Check p "
             f"{got.get('white_rc_p')}" if got.get("state") in ("OK", "PARTIAL") else str(got.get("reason") or got.get("state")))
    summary.update({"tries_counted": library_tries, "tries_in_bootstrap": len(series), "tries_without_series": max(0, library_tries - len(series)),
                    "rules_waiting_for_series": sorted(missing),
                    "fdr": {"method": "Benjamini-Yekutieli across rule families", "q": q, "lines": len(primary_p),
                            "m": max(len(primary_p), lines_registered), "passed": sum(1 for v in by.values() if v <= q)},
                    "tiers": list(sc.LADDER), "status": "UNCALIBRATED settings (validation.yaml search_correction); labels only",
                    "words": (f"Whole-search check over {len(series)} tries with a daily series ({library_tries} tries counted in all; tries "
                              f"with no stored daily results are not in the bootstrap): {words}.")})
    return summary


def coverage_of(results: list[dict], registered: list[tuple[str, str]], shard: int) -> dict:
    """T-3433 C2: how much of the library is scored: registered primary lines, how many carry a grade, how many wait (NOT SCORED YET), the
    oldest run and tonight's shard, in plain words."""
    graded = {(r.get("name"), line) for r in results for line, t in (r.get("tiers") or {}).items() if t.get("tier") != NOT_SCORED}
    total = len(registered)
    scored = sum(1 for k in registered if k in graded)
    runs = sorted(r["ran_at"] for r in results if r.get("ran_at"))
    from backtest.research.grading import SHARDS
    return {"lines_registered": total, "lines_scored": scored, "lines_not_scored": total - scored, "oldest_run": runs[0] if runs else None,
            "shard_tonight": shard, "shards": SHARDS,
            "words": (f"{scored} of {total} registered lines scored; {total - scored} not scored yet (never graded until scored). The library "
                      f"runs in {SHARDS} shards, one first each night, so each rule is meant to run within a week.")}


def fired_rows(results: list[dict]) -> list[dict]:
    """The session's signals of every rule (primary reading), with the line's tier, n, after-cost mean and t. RESEARCH."""
    out = []
    for r in results:
        for ev in r.get("fired") or []:
            t = (r.get("tiers") or {}).get(ev["line"]) or {}
            p = t.get("primary") or {}
            out.append({"label": "RESEARCH", "rule": r["name"], "title": r["title"], "symbol": ev["symbol"], "line": ev["line"],
                        "side": "long" if ev["side"] > 0 else "short", "level": ev["level"], "stop": ev["stop"], "target": ev["target"],
                        "signal_day": ev["signal_day"], "entry_day": ev["entry_day"], "outcome": ev["outcome"], "tier": t.get("tier", NO_EDGE),
                        "n": p.get("n"), "mean_net_pct": p.get("mean"), "t": p.get("t")})
    order = {PROVEN: 0, SMALL_EDGE: 1, NO_EDGE: 2}
    return sorted(out, key=lambda x: (order.get(x["tier"], 3), x["rule"], x["symbol"]))


# ------------------------------------------------------------------------------------------------- the night

def _is_control(name: str | None) -> bool:
    return str(name or "").startswith(CONTROL_PREFIX)


def out_dir(root: Path | None = None) -> Path:
    if root is None:
        from backtest.tools.forward_paper_trial import default_root
        root = default_root()
    return Path(root) / OUT


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


LIVE_DETECTOR = "backtest.tools.my_strategy_rules:"   # T-3244: the rows that back a live-alert My strategy (tools/my_strategy_rules.py)
LIVE_DETECTORS = (LIVE_DETECTOR, "backtest.tools.my_late_day_rule:", "backtest.tools.my_strategy_neighbours:")   # T-4333: the live My strategy rows with their pre-registered neighbours


def live_alert_row(row: dict) -> bool:
    """T-3244: a row whose detector is the live My strategy pass: its figure is on a live alert card, so it runs before every research row."""
    return str(row.get("detector") or "").startswith(LIVE_DETECTORS)


def night(session: date, data: Data, *, registry: dict, costs: dict, out: Path, ledger: Path, max_minutes: float | None = None,
          only: str | None = None, now: Callable[[], datetime] | None = None, try_sources: dict | None = None,
          search_settings: dict | None = None) -> dict:
    """Every registry row inside the night's budget (``max_minutes``, else ``night_work.night_minutes``: longer before a day with no session):
    the work is planned and run by ``backtest.research.night_work.prepare`` (T-3634: bars read once a symbol, parallel workers, development
    scheduled over the week by measured cost), then each row's result is assembled here, the live-alert My strategy rows first (T-3244), then
    the research rows, each group least recently run first; a rule left over keeps its last result (WAITING_BUDGET); a failed rule is recorded
    FAILED with its reason and the next one still runs. Writes latest.json (``work``: per-rule and per-step minutes, the schedule and its
    projected nights to full coverage) and fired/<session>.json; registers the tries.
    T-3244 root cause (live 9-12 Nov): least-recently-run first put the ~60 never-run research rows (ran_at "") ahead of a live row that ran
    once, so a live card's figure waited behind weeks of research development."""
    from backtest import trial_ledger
    clock = now or (lambda: datetime.now(timezone.utc))
    started = _time.monotonic()
    from backtest.research import night_work
    budget, budget_basis = night_work.night_minutes(session, registry["night"], None, max_minutes)   # shared.session's own schedule
    previous = {r["name"]: r for r in ((_read_json(out / "latest.json") or {}).get("rules") or [])}
    rows = [r for r in registry["rules"] if not only or r["name"] == only]
    from backtest.research.grading import shard_of, shard_tonight
    shard = shard_tonight(session)
    # T-3433 C2: the live rows first; then tonight's shard (one seventh of the library by name, a different seventh each night, so every
    # rule runs first at least once a week); then the rest least recently run
    rows.sort(key=lambda r: (not live_alert_row(r), shard_of(r["name"]) != shard, (previous.get(r["name"]) or {}).get("ran_at") or "",
                             r["name"]))
    for memo in ("_costs_digests", "_row_keys", "_forward_done", "_bars_read", "_dev_context"):   # one night's memos
        data.__dict__.pop(memo, None)
    data.bars_memo = _read_json(out / "dev" / BARS_MEMO) or {}   # T-3367
    night_end = started + budget * 60
    # T-3634 (13 Nov: 90.19 of 90 min, 35 of 1,335 lines scored): the night's work is planned and run symbol by symbol in parallel
    # (backtest.research.night_work: one bar read a symbol across every rule, the heaviest rules spread over the week, development parts
    # kept by key); each rule's result is then assembled from it below. The whole-search check keeps its own reserve of the budget.
    reserve = float(night_work.settings(registry["night"])["search_minutes"]) * 60
    lines_registered = registered_primary_lines(registry)
    lines_of: dict[str, int] = defaultdict(int)
    for name, _ in lines_registered:
        lines_of[name] += 1
    plan = night_work.prepare(rows, data, costs, session, out, registry["night"], night_end - reserve - _time.monotonic(),
                              {r["name"] for r in rows if live_alert_row(r)}, lines_of)
    slots: dict[str, dict] = {}

    def waiting(row: dict, reason: str) -> dict:
        kept = previous.get(row["name"]) or {"name": row["name"], "title": row["title"], "status": STATUS}
        return {**kept, "state": "WAITING_BUDGET", "reason": reason, "fired": []}

    def attempt(row: dict, deadline: float) -> bool:
        """Runs the row; False when its development is unfinished at ``deadline`` (its symbols done are kept)."""
        try:
            got = run_rule(row, data, costs, session, out, deadline)
        except HoldoutReadError:
            raise
        except DevelopmentUnfinished as exc:
            slots[row["name"]] = waiting(row, str(exc))
            return False
        except Exception as exc:  # noqa: BLE001 - one broken rule is recorded and the library goes on; the job still exits 1
            _log.warning("research_rule_failed rule=%s error=%s", row["name"], type(exc).__name__)
            slots[row["name"]] = {"name": row["name"], "title": row["title"], "status": STATUS, "state": "FAILED",
                                  "reason": f"{type(exc).__name__}: {exc}", "fired": []}
            return True
        got["ran_at"] = clock().isoformat(timespec="seconds")
        got["minutes"] = {**plan.minutes(row["name"]), "assembly": round(got["seconds"] / 60, 3)}   # T-3634: per-rule minutes tonight
        if _is_control(row["name"]):   # T-3256: a control is no rule: never a try, never fired, never graded
            got.update({"state": CONTROL, "fired": [], "params": row["params"]})
        else:
            trial_ledger.register(trial_rows(row, got["version"], session.isoformat()), ledger)
        slots[row["name"]] = got
        print(f"{row['name']}: {got['seconds']} s, development {'reused' if got['development_reused'] else 'run'}, "
              f"{len(got['fired'])} fired on {session}", flush=True)
        return True

    stopped, ran = None, False
    for row in rows:
        if row.get("unavailable"):   # T-3244: listed so the library is whole, never run: its live rule cannot be evaluated on stored bars
            slots[row["name"]] = {"name": row["name"], "title": row["title"], "ticket": row["ticket"], "status": STATUS,
                                  "state": "UNAVAILABLE", "reason": row["unavailable"], "universe": row["universe"],
                                  "timeframe": row["timeframe"], "costs": row["costs"], "registered": row["registered"].isoformat(), "fired": []}
            continue
        if row["name"] in plan.failed:
            _log.warning("research_rule_failed rule=%s error=%s", row["name"], plan.failed[row["name"]].split(":", 1)[0])
            slots[row["name"]] = {"name": row["name"], "title": row["title"], "status": STATUS, "state": "FAILED",
                                  "reason": plan.failed[row["name"]], "fired": []}
            continue
        if row["name"] in plan.waiting:
            slots[row["name"]] = waiting(row, plan.waiting[row["name"]])
            continue
        if stopped is None and ran and _time.monotonic() >= night_end:
            stopped = f"tonight's {budget:g}-minute budget is spent: this rule runs first next night"
        if stopped:
            slots[row["name"]] = waiting(row, stopped)
            continue
        ran = True
        attempt(row, 0.0)   # development only from its cache or tonight's parts: a part not written tonight waits for the next night
    data.__dict__.pop("_forward_done", None)
    results = [slots[r["name"]] for r in rows]
    _write_json(out / "dev" / BARS_MEMO, data.bars_memo)
    counted = trial_ledger.one_try_count(runtime=ledger, **(try_sources if try_sources is not None else trial_ledger.default_sources()))
    library = counted["total"]
    keys = {r["name"]: control_key(r) for r in registry["rules"] if not r.get("unavailable")}
    controls = {keys[r["name"]]: r for r in results
                if _is_control(r.get("name")) and keys.get(r["name"]) and ((r.get("development") or {}).get("lines"))}
    registered = {keys[r["name"]]: r["name"] for r in registry["rules"] if _is_control(r["name"]) and keys.get(r["name"])}
    for k, name in registered.items():   # a control not run tonight (--rule, a failure): its last scored result still serves
        last = previous.get(name) or {}
        if k not in controls and (last.get("development") or {}).get("lines"):
            controls[k] = last
    scored = [r for r in results if r.get("state") in ("OK", "WAITING_BUDGET") and not _is_control(r.get("name"))]
    for r in scored:
        r["control_key"] = keys.get(r["name"])
        r["control_missing"] = registered.get(r["control_key"]) if r["control_key"] not in controls else None
    tiers(scored, library, controls, lines_registered, survivors=(data.fo_basis() if hasattr(data, "fo_basis") else None) is None)
    search = whole_search(scored, out, library, len(lines_registered), search_settings, deadline=started + budget * 60)
    fired = fired_rows([r for r in results if r.get("state") == "OK"])
    coverage = coverage_of(results, lines_registered, shard)
    cells = market_cells(scored)
    body = {"schema": SCHEMA, "label": LABEL, "status": STATUS, "session": session.isoformat(), "built_at": clock().isoformat(timespec="seconds"),
            "minutes": round((_time.monotonic() - started) / 60, 2), "budget_minutes": budget, "budget_basis": budget_basis,
            "work": plan.summary, "tries_counted": library,
            "tries": {k: counted[k] for k in ("parts", "missing", "unit")}, "tier_basis": TIER_BASIS,
            "development": {"span": [min(data.development), max(data.development)] if data.development else None, "holdout_from": data.holdout_from,
                            "holdout": "never read",
                            # T-3366: what other analyses already read (holdout_once ledger): a rule designed after a read has no clean holdout
                            "holdout_reads": _holdout_summary()},
            "rules": [{k: v for k, v in r.items() if k != "fired"} | {"fired_today": len(r.get("fired") or [])} for r in results],
            "fired": fired, "orders": "none: research rules never make an idea, an alert or an order",
            "market_cells": cells, "market_cells_basis": cells_basis(library, len(cells)), "coverage": coverage, "search_correction": search,
            "fo_stock_universe": (data.fo_basis() if hasattr(data, "fo_basis") else None)
                                 or "TODAY'S F&O LIST for every date (survivorship: T-3448 switch off)",
            "controls": [{"name": r["name"], "key": k, "state": r.get("state"), "every": (r.get("params") or {}).get("every")}
                         for k, r in sorted(controls.items())]}
    _write_json(out / "latest.json", body)
    _write_json(out / "fired" / f"{session.isoformat()}.json", {"schema": SCHEMA, "label": "RESEARCH", "session": session.isoformat(), "fired": fired})
    return body


# ------------------------------------------------------------------------------------------------- the read (Backtest > Tuning)

def view(root: Path | None = None) -> dict:
    """What GET /api/ideas/research-loop carries as ``research_rules``: per rule its tiers (n, after-cost mean, t), development and forward
    figures, and the session's fired list. Read only; UNAVAILABLE with the reason when the night has not run. Parsed once per file state
    (config_cache.memo_by_stat); callers never change the result."""
    from config_cache import memo_by_stat
    path = out_dir(root) / "latest.json"
    decay = out_dir(root) / "decay.json"   # T-3451: the CUSUM decay monitor's night (backtest.research.decay), a label on each line
    return memo_by_stat(("t3231_research_rules_view", str(path)), [path, decay], lambda: _view_of(_read_json(path), _read_json(decay)))


def _decay_of(decay: dict | None, name: str | None, line: str) -> dict | None:
    """T-3451: one line's decay monitor figures (state, CUSUM, threshold, breach day, days), None when the monitor has not judged it."""
    got = (((decay or {}).get("rules") or {}).get(name) or {}).get(line)
    return {k: got.get(k) for k in ("state", "s", "h", "breach_on", "days", "masked", "control")} if got else None


def _view_of(body: dict | None, decay: dict | None = None) -> dict:
    if not body or body.get("schema") != SCHEMA:
        return {"state": "UNAVAILABLE", "label": LABEL, "reason": "the research rules have not run yet (nightly job research_rules)"}
    rules = []
    for r in body.get("rules") or []:
        dev = r.get("development") or {}
        rules.append({"name": r.get("name"), "title": r.get("title"), "ticket": r.get("ticket"), "state": r.get("state"), "reason": r.get("reason"),
                      "status": r.get("status", STATUS), "universe": r.get("universe"), "timeframe": r.get("timeframe"), "sides": r.get("sides"), "costs": r.get("costs"),
                      "registered": r.get("registered"), "nearest_class": r.get("nearest_class"), "seconds": r.get("seconds"),
                      "development": {k: dev.get(k) for k in ("span", "sessions", "symbols", "signals")},
                      "forward": {k: (r.get("forward") or {}).get(k) for k in ("from", "to", "signals", "open")},
                      "tiers": {line: {**t, "decay": _decay_of(decay, r.get("name"), line)} for line, t in (r.get("tiers") or {}).items()}, "lines": {line: {"years": (x.get(PRIMARY) or {}).get("years"), "market": (x.get(PRIMARY) or {}).get("market"),
                                                                       "halves": (x.get(PRIMARY) or {}).get("halves")}
                                                                for line, x in (dev.get("lines") or {}).items()},
                      "fired_today": r.get("fired_today", 0)})
    return {"state": "OK", **{k: body.get(k) for k in ("label", "status", "session", "built_at", "minutes", "budget_minutes", "tries_counted",
                                                        "tries", "tier_basis", "development", "fired", "orders")}, "rules": rules,
            "market_cells": body.get("market_cells") or [], "market_cells_basis": body.get("market_cells_basis"),
            "controls": body.get("controls") or [], "coverage": body.get("coverage"), "fo_stock_universe": body.get("fo_stock_universe"),
            "search_correction": body.get("search_correction"),
            "decay": ({k: decay.get(k) for k in ("session", "label", "citation", "masked_days", "mask_sources", "portfolio")} if decay else None)}


# ------------------------------------------------------------------------------------------------- entry

def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; night() carries the logic
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("night")
    n.add_argument("--session", required=True, type=date.fromisoformat)
    n.add_argument("--max-minutes", type=float)
    n.add_argument("--rule")
    n.add_argument("--fo-membership", choices=("on", "off"),
                   help="T-3448: FNO_STOCKS point in time (on) or today's list (off); default backtest.yaml fo_membership.research_rules")
    sub.add_parser("check")
    args = parser.parse_args(argv)
    registry = load_registry()
    if args.cmd == "check":
        for row in registry["rules"]:
            check_row(row)
            print(f"{row['name']}: {len(declared_tries(row))} tries declared, version {rule_version(row)}")
        return 0
    from backtest.core import data_root, load_config
    from backtest.tools import ema_cross_timeframes_study as study
    from backtest import trial_ledger
    from option_charges import load_costs
    root = data_root(load_config())
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    study.lower_priority()
    membership = None if args.fo_membership is None else args.fo_membership == "on"
    from shared.observability.progress import Progress
    Progress("research rules").start(f"session {args.session}, loading the replay data; one line per rule follows")
    body = night(args.session, Data.load(root, membership), registry=registry, costs=load_costs(), out=out_dir(root), ledger=trial_ledger.ledger_path(root),
                 max_minutes=args.max_minutes, only=args.rule)
    print(f"research rules: {len(body['rules'])} rules in {body['minutes']} min, {len(body['fired'])} fired on {body['session']}, "
          f"{body['tries_counted']} tries counted", flush=True)
    return 1 if any(r.get("state") == "FAILED" for r in body["rules"]) else 0


if __name__ == "__main__":
    sys.exit(main())
