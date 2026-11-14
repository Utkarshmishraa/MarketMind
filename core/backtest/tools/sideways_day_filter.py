"""T-3388: a sideways-day filter and a late-entry cut-off on the intraday crossover My strategies, as rows of the nightly research rule
library (studies/research_rules_t3388_t3389.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no idea, no alert, no order; the
live My strategy rows stay unchanged.

Pre-registration: ``studies/t3388_sideways_day_filter_preregistration.json`` (written 14 Nov 2026 before any figure of these lines). The
signals and their plan are the T-3244 row's own (``my_strategy_rules.live_signals``: the live pass and the row's exit plan); the sideways
classifier is the options lane's live one (``regime_report.RegimeAt``: NIFTY's closed 5-minute bars, one preparation). T-3442 already splits
these rows by the DAILY market type; these lines add the INTRADAY regime at the signal and a cut-off only.

Lines: ``all`` (control), ``skip_range``, ``cutoff``, ``skip_range_cutoff``; readings per the pre-registration.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import shared.session
from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr

PREREG_FILE = "t3388_sideways_day_filter_preregistration.json"
PREREG = json.loads((rr.STUDIES / PREREG_FILE).read_text(encoding="utf-8"))
ROWS = PREREG["rows"]
BARS = int(PREREG["classifier"]["regime_bars"])
CUTOFF = int(PREREG["cutoff"]["minutes"])
SIDEWAYS = PREREG["classifier"]["sideways"]
TREND = ("TREND_UP", "TREND_DOWN")
# (line, reading) -> (regime_bars or None = no regime filter, cut-off minutes or None = no cut-off)
READINGS: dict[tuple[str, str], tuple[int | None, int | None]] = {
    ("all", rr.PRIMARY): (None, None),
    ("skip_range", rr.PRIMARY): (BARS, None), ("skip_range", "regime_bars=200"): (200, None), ("skip_range", "regime_bars=320"): (320, None),
    ("cutoff", rr.PRIMARY): (None, CUTOFF), ("cutoff", "cutoff_minutes=285"): (None, 285), ("cutoff", "cutoff_minutes=345"): (None, 345),
    ("skip_range_cutoff", rr.PRIMARY): (BARS, CUTOFF), ("skip_range_cutoff", "cutoff_minutes=285"): (BARS, 285),
    ("skip_range_cutoff", "cutoff_minutes=345"): (BARS, 345),
}
_REGIME: dict = {}


def regime_of(nifty: dict | None):
    """THE classifier on these NIFTY 5-minute bars ({session: bars}), prepared once per process and span."""
    from backtest.core.regime_report import RegimeAt
    if not nifty:
        return None
    days = sorted(nifty)
    key = (days[0], days[-1], len(days))
    if _REGIME.get("key") != key:
        _REGIME.clear()
        _REGIME.update(key=key, value=RegimeAt([b for d in days for b in nifty[d]]))
    return _REGIME["value"]


def kept(regime, at, day: date, bars: int | None, cutoff: int | None) -> bool:
    """Whether a signal at ``at`` passes a reading's filters: a trend regime (RANGE and unknown skipped) and before the cut-off."""
    if cutoff is not None and at >= shared.session.fetch_start(day) + timedelta(minutes=cutoff):
        return False
    if bars is not None and (regime is None or regime(at, bars) not in TREND):
        return False
    return True


def check_row(row: dict) -> None:
    spec = ROWS.get(row.get("name"))
    if spec is None or str(row.get("detector")).split(":", 1)[-1] != "research_rule":
        raise ValueError(f"not a row of {PREREG_FILE}")
    if row.get("preregistration") != PREREG_FILE or (row.get("params") or {}) != {"my_strategy": spec["my_strategy"], "nifty_bars": True}:
        raise ValueError(f"params must be {{my_strategy: {spec['my_strategy']}, nifty_bars: true}} and preregistration {PREREG_FILE}")
    msr.strategy_of(spec["my_strategy"])


def wants_symbol(row: dict, symbol: str) -> bool:
    return msr.wants_symbol(row, symbol)


def version_of(row: dict) -> str:
    """The live My strategy row is part of the rule (as T-3244's): a tuned value there is a new version."""
    return msr.version_of(row)


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Each live signal of the row's My strategy once per line x reading it passes."""
    settings, strategy = msr.strategy_of(inp.params["my_strategy"])
    if not inp.intraday or not inp.bar_minutes:
        return []
    exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    regime = regime_of(inp.nifty)
    wanted = [(k, v) for k, v in READINGS.items() if inp.wants(k[1])]
    out = []
    for day, at, _, ev in msr.live_signals(inp, settings, strategy, exits):
        for (line, reading), (bars, cutoff) in wanted:
            if kept(regime, at, day, bars, cutoff):
                out.append({**ev, "line": line, "reading": reading})
    return out


research_rule.tries = list(READINGS)
