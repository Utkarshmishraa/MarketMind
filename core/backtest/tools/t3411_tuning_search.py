"""T-3411 (owner 12 Nov 2026: "all strategies and rules with permutations from 2016 to 2026"): the day-candle tuning grid as rows of the nightly
research library (studies/research_rules_t3411_tuning.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED, development only: no
Kite call, no idea, no alert, no order; the live rules are unchanged.

The grids, windows, symbol holdout and pick rule are the pre-registration ``studies/t3411_tuning_preregistration.json`` (written 15 Nov 2026
before any figure of them existed); this module only reads it out. One detector per pre-registered row (``<row name lower>``): every parameter
set of the row's family through the one signal rule (``oscillator_rules.signals``) and the one trade path (``oscillator_rules.trades``) on day
candles, with its declared ``tries`` (set x side x market type x hold), so the trial ledger and the whole-search correction (T-3446) count the
whole grid. Each row also scores, as comparison lines (never a try, never graded), the no-signal control on the same bars.

Windows: the selection run (development) emits only signals up to SELECTION_END; the forward run every signal from the first forward
session; the confirmation (``confirm``, CLI below): the row's top 3 pre-registered picks of its selection result, primary hold only, on the
development sessions from OOS_FROM (2022-01-01) to the embargo, ONCE per row (``once_confirm``: the READ is recorded first in the holdout
ledger, window ``T3411_CONFIRM|<row>``, a second confirm is refused, its tries go to the trial ledger); the holdout is never read.
Stocks: the pre-registered symbol holdout (30 % never tuned, ``tuned``).

    python -m backtest.tools.t3411_tuning_search confirm --rule TUNE_RSI_INDEX --session 2026-11-20
    python -m backtest.tools.t3411_tuning_search tries
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import sys

from backtest import research_rules as rr
from backtest.tools import once_confirm as oc
from backtest.tools import oscillator_rules as osc
from backtest.tools.index_study_common import OOS_FROM, SELECTION_END   # the pre-registration's selection / confirmation spans

PREREG_FILE = "t3411_tuning_preregistration.json"
PREREG = json.loads((rr.STUDIES / PREREG_FILE).read_text(encoding="utf-8"))
SPECS = {s["name"]: s for s in PREREG["rules"]}
HOLDS = dict(PREREG["holds"])
MARKET_TYPES = tuple(PREREG["market_types"])
CONTROL = {"signal": "control", "every": 3}
CONTROL_LINE = "control"
COMPARE = "comparison"            # research_rules T-3351: a comparison line's reading (no primary: never graded, never a try)
SYMBOL_SALT = "T-3411|"
HELD_OUT_TENTHS = 3               # pre-registered: 30 % of F&O stocks never tuned
INDEXES = ("NIFTY 50", "NIFTY BANK")
MODULE = "backtest.tools.t3411_tuning_search"
WINDOW = "T3411_CONFIRM"
CONFIRMATION = oc.Confirmation(WINDOW, PREREG["pick"], "T-3411 backtest.tools.t3411_tuning_search confirm",
                               "owner 12 Nov 2026 21:00 (T-3411: permutations 2016-2026, pre-registered, holdout kept; confirm once)",
                               "tuning_confirm", MODULE)


def tuned(symbol: str) -> bool:
    """The pre-registered symbol holdout: an index always; a stock unless int(sha256('T-3411|' + symbol)[:8], 16) % 10 < 3."""
    return symbol in INDEXES or int(hashlib.sha256((SYMBOL_SALT + symbol).encode()).hexdigest()[:8], 16) % 10 >= HELD_OUT_TENTHS


def _kept(inp: rr.RuleInput, events: list[dict]) -> list[dict]:
    """The development run (readings "all") keeps the selection span's signals only; the forward run every scored one. Read on
    ``readings``, not on ``first_signal``: the development run sets first_signal too, after its warm-up (T-3456)."""
    if inp.readings != "all":
        return events
    return [e for e in events if e["signal_day"] <= SELECTION_END]


def _confirmation(inp: rr.RuleInput, sets: dict, picks: set) -> list[dict]:
    """A confirm run: the picked lines' primary reading only, signals from OOS_FROM; no neighbour hold, no control."""
    out = []
    for name in {line.split("|", 1)[0] for line in picks} & set(sets):
        out += osc.trades(dataclasses.replace(inp, params=sets[name]), name, inp.daily, {rr.PRIMARY: HOLDS[rr.PRIMARY]})
    return [e for e in out if e["line"] in picks and e["signal_day"] >= OOS_FROM]


def builder(spec: dict):
    sets = PREREG["sets"][spec["family"]]

    def detect(inp: rr.RuleInput) -> list[dict]:
        picks = oc.picked(inp)
        if picks is not None:
            return _confirmation(inp, sets, picks)
        out = []
        for name, params in sets.items():
            out += osc.trades(dataclasses.replace(inp, params=params), name, inp.daily, HOLDS)
        if inp.readings == "all":
            out += osc.trades(dataclasses.replace(inp, params=CONTROL), CONTROL_LINE, inp.daily, {COMPARE: HOLDS[rr.PRIMARY]})
        return _kept(inp, out)
    detect.tries = [(f"{name}|{side}|{kind}", reading) for name in sets for side in osc.SIDES.values() for kind in MARKET_TYPES
                    for reading in HOLDS]
    detect.comparisons = [(f"{CONTROL_LINE}|{side}|{kind}", COMPARE) for side in osc.SIDES.values() for kind in MARKET_TYPES]
    detect.cell_fields = ("set", "side", "market_type")
    return detect


for _spec in PREREG["rules"]:
    globals()[_spec["name"].lower()] = builder(_spec)


def spec_of(row: dict) -> dict:
    name = str(row["detector"]).rsplit(":", 1)[-1].upper()
    if name not in SPECS or name != row["name"]:
        raise ValueError(f"detector {row['detector']} is not the pre-registered T-3411 row {row['name']}")
    return SPECS[name]


def check_row(row: dict) -> None:
    """The row is the pre-registration's (name, universe, day candles) and every set is a known oscillator rule."""
    spec = spec_of(row)
    if sorted(spec["universe"]) != sorted(row["universe"]):
        raise ValueError(f"universe {row['universe']} is not the pre-registration's {spec['universe']}")
    if row["timeframe"] != "day":
        raise ValueError("a T-3411 tuning row reads day candles")
    for params in PREREG["sets"][spec["family"]].values():
        osc.check_row({"params": params, "detector": "backtest.tools.oscillator_rules:research_rule"})


def wants_symbol(row: dict, symbol: str) -> bool:
    return tuned(symbol)


def total_tries(registry: dict | None = None) -> dict:
    rows = [r for r in (registry or rr.load_registry())["rules"] if r["detector"].startswith(MODULE + ":")]
    development = sum(len(rr.declared_tries(r)) for r in rows)
    forward = sum(1 for r in rows for _, reading in rr.declared_tries(r) if reading == rr.PRIMARY)
    confirmation = len(rows) * int(PREREG["pick"]["top"])
    return {"rows": len(rows), "development": development, "forward": forward, "confirmation_max": confirmation,
            "total": development + forward + confirmation}


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; once_confirm.confirm carries the logic
    args = oc.parser(__doc__).parse_args(argv)
    registry = rr.load_registry()
    if args.cmd == "tries":
        print(json.dumps(total_tries(registry)))
        return 0
    return oc.cli(CONFIRMATION, args, registry)


if __name__ == "__main__":
    sys.exit(main())
