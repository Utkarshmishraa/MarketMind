"""T-4333 (owner 21 Nov 2026: "test all 7 switched-off lane scenarios on paper"): the options lane's switched-off scenarios B2, S2B, B3, R1, R2 and R3
(and the transition policy T1, as a policy, never alone) replayed over stored history as one row of the nightly research rule library
(studies/research_rules_t4333_lane.yaml, backtest/research_rules.py). RESEARCH ONLY, NOT CERTIFIED: no idea, no alert, no order; every switch of
config/ideas.yaml stays as it is.

Pre-registration: ``studies/t4333_lane_scenarios_preregistration.json`` (written 21 Nov 2026 before any figure of these lines). The scenario logic is
the live code (``ideas.ideas.option_lane.scenarios.evaluate.judge`` with the entry's settings from the live registry), on the same research view of
closed 5-minute candles as T-3516 (``bearish_lane_scenarios``: Trend, ResearchView, the exit walk). The regime STATE is the lane's own reading
(``regime_state.environment``: the router classifier at the close and at the six 5-minute closes before it; settled, a transition named by its
direction, uncertain, unknown): without T1 a scenario runs only in a settled regime it lists; with T1 it also runs in the transitions T1's own
``allow`` lists name for it (B3 and R3 in a bullish transition). T1 is a policy and is never a line of its own: every setup is read both ways.

Costs are the library's traded-instrument cost (an index row is charged the modelled option round trip, ``research_rules.traded_cost_pct``: theta over one
session, an upper bound for an intraday hold). The underlying's move is the recorded bars; no option premium is modelled here.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace
from datetime import date, datetime, timedelta
from pathlib import Path

import shared.session
from backtest import research_rules as rr
from backtest.tools import bearish_lane_scenarios as bls

PREREG_FILE = "t4333_lane_scenarios_preregistration.json"
PREREG = json.loads((rr.STUDIES / PREREG_FILE).read_text(encoding="utf-8"))
LINES: dict = PREREG["lines"]
SCENARIOS = tuple(PREREG["scenarios"])
BARS = bls.BARS
STEP = bls.STEP
LOOKBACK = int(PREREG["regime_state"]["lookback_bars"])
MAX_CHANGES = int(PREREG["regime_state"]["max_changes"])
EXTRA = {int(m) for m in PREREG["readings"]["neighbours_minutes"]}
ROWS = ("LANE_SCENARIOS_OFF_REPLAY",)
PARAMS = {"nifty_bars": True}
RANK = {"downtrend": -1, "sideways": 0, "uptrend": 1}
TRANSITIONS = ("bullish_transition", "bearish_transition")


def live_scenarios() -> dict:
    """{scenario id: the live registry's Scenario} for the six scenarios and T1 (config/ideas.yaml option_lane.scenarios)."""
    from ideas.ideas.option_lane.scenarios import registry
    from shared.contracts.ideas_params import load_params
    book = registry.load(load_params())
    if book is None:
        raise ValueError("option_lane.scenarios is absent from config/ideas.yaml")
    out = {}
    for sid in (*SCENARIOS, "T1"):
        s = book.scenarios.get(sid)
        if s is None or not s.available:
            raise ValueError(f"scenario {sid} is not a valid entry of option_lane.scenarios")
        out[sid] = s
    return out


def words() -> dict:
    """The router classifier's label in the owner's words (the lane's own table; read when needed, as the live-registry reads are)."""
    from ideas.ideas.option_lane import qualify
    return qualify.REGIME_WORDS


def state_of(labels: list[str]) -> str:
    """The lane's environment state from the classifier's labels, the read at the close first then each earlier 5-minute close
    (``regime_state.environment`` on the same labels; the parity test runs both). A label is uptrend / downtrend / sideways / unknown."""
    current = labels[0]
    if current not in RANK:
        return "unknown"
    changes = sum(1 for a, b in zip(labels, labels[1:]) if a != b)
    if changes == 0:
        return current
    if any(x not in RANK for x in labels):
        return "uncertain"
    if changes > MAX_CHANGES:
        return "uncertain"
    move = RANK[current] - RANK[labels[-1]]
    if move == 0:
        return "uncertain"
    return "bullish_transition" if move > 0 else "bearish_transition"


class LaneView(bls.ResearchView):
    """The research view plus the 1-minute bars R2 reads: every 5-minute candle stands in for its five minutes at the same extremes. R2's windows
    (15, 30 and 60 minutes) start and end on candle boundaries, so the window's high and low are exactly the 1-minute bars' (an index has no volume)."""

    @property
    def minutes(self) -> list:
        out = []
        for c in self._c:
            for k in range(5):   # the lane's 1-minute bars are read by ``ts`` (rules.r2), a research candle by ``at``
                out.append(SimpleNamespace(ts=c.at + timedelta(minutes=k), open=c.open, high=c.high, low=c.low, close=c.close, volume=0.0))
        return out


def allowed(scenario, policy, state: str, t1: bool) -> bool:
    """Whether ``scenario`` runs in ``state`` without T1 (a settled regime it lists) or with it (also the transitions T1 allows it)."""
    if state in scenario.settings["regimes"]:
        return True
    return t1 and state in TRANSITIONS and scenario.scenario_id in policy.settings["allow"].get(state, ())


def own_minutes(scenario) -> int:
    return int(scenario.settings["exits"]["time_exit_minutes"])


def readings(scenario) -> dict[str, int]:
    """{reading: exit minutes}: primary is the entry's own time exit, the neighbours move only that exit."""
    own = own_minutes(scenario)
    return {rr.PRIMARY: own, **{f"time_exit={m}": m for m in sorted(EXTRA - {own})}}


def setups(inp: rr.RuleInput, live: dict, regime) -> dict[str, list]:
    """{line: [(day, candles, entry candle, entry, stop)]}: every qualified setup of a line, in time order, in a state the line allows."""
    from ideas.ideas.option_lane.scenarios.evaluate import SETUP, judge
    anchor = live[SCENARIOS[0]].settings
    trend = bls.Trend(inp.intraday, anchor)
    policy = live["T1"]
    days = sorted(inp.intraday)
    found: dict[str, list] = {line: [] for line in LINES}
    by_setup: dict[tuple[str, str], list[str]] = {}
    for line, spec in LINES.items():
        by_setup.setdefault((spec["scenario"], spec["side"]), []).append(line)
    word = words()
    for k, day in enumerate(days):
        rows = sorted(inp.intraday[day], key=lambda b: b.ts)
        opened = shared.session.fetch_start(day)
        if not inp.scored(day) or not rows or rows[0].ts != opened:
            continue
        candles = [bls.Candle(b.ts, b.open, b.high, b.low, b.close, b.volume or 0.0) for b in rows]
        prev = inp.intraday[days[k - 1]] if k else None
        previous = (max(b.high for b in prev), min(b.low for b in prev)) if prev else None
        for i in range(len(candles)):
            at = candles[i].at + STEP
            view = LaneView(inp.symbol, day, opened, candles[:i + 1], previous, trend.at(at))
            state = None
            for (sid, side), lines in by_setup.items():
                s = live[sid]
                o = judge(s, view, side)
                if o.kind != SETUP or o.invalidation is None:
                    continue
                if state is None:
                    labels = [word.get(regime(at - j * STEP, BARS), "unknown") if regime is not None else "unknown" for j in range(LOOKBACK + 1)]
                    state = state_of(labels)
                entry = candles[i].close
                if (side == "CE") != (o.invalidation < entry):
                    continue
                for line in lines:
                    if allowed(s, policy, state, LINES[line]["t1"]):
                        found[line].append((day, candles, i, entry, float(o.invalidation)))
    return found


def check_row(row: dict) -> None:
    if row.get("name") not in ROWS or str(row.get("detector")).split(":", 1)[-1] != "research_rule":
        raise ValueError(f"not a row of {PREREG_FILE}")
    if row.get("preregistration") != PREREG_FILE or (row.get("params") or {}) != PARAMS or row.get("sides") != "both":
        raise ValueError(f"params must be {PARAMS}, sides both and preregistration {PREREG_FILE}")
    live_scenarios()


def version_of(row: dict) -> str:
    """The live entries of the six scenarios and T1 and the scenario rule code are part of the rule: a change there is a new version."""
    from ideas.ideas.option_lane.scenarios import evaluate, rules
    live = live_scenarios()
    digest = hashlib.sha256("|".join(live[s].config_hash for s in (*SCENARIOS, "T1")).encode())
    for module in (rules, evaluate):
        digest.update(Path(module.__file__).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def research_rule(inp: rr.RuleInput) -> list[dict]:
    """Each line's setups walked once per reading (at most the entry's session risk a session, none while one is open)."""
    from backtest.tools.sideways_day_filter import regime_of
    if not inp.intraday or int(inp.bar_minutes or 0) != 5:
        return []
    live = live_scenarios()
    found = setups(inp, live, regime_of(inp.nifty))
    out = []
    for line, items in found.items():
        spec = LINES[line]
        s = live[spec["scenario"]]
        side = 1 if spec["side"] == "CE" else -1
        budget = int(s.settings["risk"]["max_alerts_per_session"])
        for reading, minutes in readings(s).items():
            if not inp.wants(reading):
                continue
            taken: dict[date, tuple[int, int]] = {}
            for day, candles, ei, entry, stop in items:
                n, busy = taken.get(day, (0, -1))
                if n >= budget or ei <= busy:
                    continue
                xi, price, outcome = bls.walk(candles, ei, entry, stop, minutes, side)
                taken[day] = (n + 1, xi)
                out.append(rr.event(line, reading, side, day, day, entry, stop, None, side * (price - entry) / entry * 100, outcome, entry, price))
    return out


research_rule.tries = [(line, reading) for line in LINES for reading in (rr.PRIMARY, *[f"time_exit={m}" for m in sorted(EXTRA)])]


def register(evaluated_at: str, path=None) -> int:
    """Add the 54 tries (18 lines x 3 readings) of the pre-registration to the study register (research_trials.jsonl)."""
    from backtest import trial_ledger
    rows = trial_ledger.study_rows_for("T-4333", "backtest.tools.lane_scenarios_replay", ["UNDERLYING_REPLAY"], evaluated_at, version_of({}),
                                       ROWS[0], [f"{line}|{reading}" for line, reading in research_rule.tries])
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


if __name__ == "__main__":   # python -m backtest.tools.lane_scenarios_replay <evaluated-at>
    import sys
    print(register(sys.argv[1]), "tries registered")
