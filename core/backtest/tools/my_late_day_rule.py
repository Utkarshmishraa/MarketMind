"""T-4333 (owner 21 Nov 2026: "pre-register neighbour readings for MY_LATE_DAY_INDEX_CALLS so the library can grade it"): the live My strategy
"Late-day index calls" as a row of the nightly research rule library WITH pre-registered neighbour readings. RESEARCH ONLY: no Kite call, no
idea, no alert, no order.

Why: the row is the only line of the library that passes the whole-search correction (development t 6.3 on 2,162 trades, positive in 2018-21 and in
2022-24), yet the library graded it NO EDGE for one reason: it declared one reading, so "most neighbour readings above zero" could not be met. A
neighbour is the same rule with one setting moved a little; a rule whose edge lives on one exact setting is not an edge (Bailey and Lopez de
Prado 2014; Harvey, Liu and Zhu 2016: a result must survive its neighbourhood). The neighbours below are fixed here, BEFORE any result of them was
read (pre-registered 21 Nov 2026), each moves exactly one thing the live file sets:

  window_from_225   the entry window opens 225 instead of 255 minutes after the open (30 minutes earlier)
  window_from_285   the entry window opens 285 instead of 255 minutes after the open (30 minutes later)
  dema_8_18         the DEMA pair 8 / 18 instead of 9 / 20
  dema_10_22        the DEMA pair 10 / 22 instead of 9 / 20

The PRIMARY reading is the live setup itself, byte for byte the generic detector's (``my_strategy_rules.live_signals``): its figure, its forward
record since 8 Nov 2026 and its tries are unchanged; only the four neighbours are new tries (counted in the trial ledger). Nothing here
changes the live strategy file, an alert or a grade rule: the library's own ``tier_of`` reads the five readings.
"""
from __future__ import annotations

import copy
import dataclasses

from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr
from backtest.tools.my_strategy_rules import LINE, version_of, wants_symbol   # noqa: F401 - the library reads these module hooks

NEIGHBOURS: dict[str, tuple[tuple[str, ...], object]] = {
    "window_from_225": (("extras", "time_window", "from_minutes_after_open"), 225),
    "window_from_285": (("extras", "time_window", "from_minutes_after_open"), 285),
    "dema_8_18": (("ema",), {"fast": 8, "slow": 18}),
    "dema_10_22": (("ema",), {"fast": 10, "slow": 22}),
}


def moved(strategy, path: tuple[str, ...], value):
    """``strategy`` with the one setting at ``path`` of its config moved to ``value`` (a dict value merges into the block); the original is
    never touched."""
    cfg = copy.deepcopy(strategy.config)
    node = cfg
    for key in path[:-1]:
        node = node[key]
    if isinstance(value, dict):
        node[path[-1]] = {**node[path[-1]], **value}
    else:
        node[path[-1]] = value
    return dataclasses.replace(strategy, config=cfg)


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """The primary reading (the live setup) and each pre-registered neighbour, one event per live signal, scored on the row's own plan."""
    settings, strategy = msr.strategy_of(inp.params["my_strategy"])
    if not inp.intraday or not inp.bar_minutes:
        return []
    exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)
    out = [ev for _, _, _, ev in msr.live_signals(inp, settings, strategy, exits)]
    for name, (path, value) in NEIGHBOURS.items():
        if not inp.wants(name):   # the forward run reads the primary only (readings "primary")
            continue
        near = moved(strategy, path, value)
        out += [{**ev, "reading": name} for _, _, _, ev in msr.live_signals(inp, settings, near, exits)]
    return out


research_rule.tries = [(LINE, rr.PRIMARY), *[(LINE, name) for name in NEIGHBOURS]]
