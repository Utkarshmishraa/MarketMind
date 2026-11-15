"""The options lane's qualification config hash, as the running service computes it (T-3291 parity, owner 10 Nov 2026):
qualify.version of config/ideas.yaml ``option_lane.qualification`` read the way the ideas service reads it
(IdeasService.params: load_params, an edit applies without a restart). Every lane log row records the same hash
(``version``), so the deployed hash can be compared with the tested one after a deploy:

    docker exec marketmind-prod-ideas python -m ideas.ideas.option_lane.config_hash

prints ``option_lane.qualification version=<12 hex> regime_bars=<N> by_regime=<on|off>`` (``disabled`` when the block is
absent or switched off); exit 2 when the block is invalid (the lane fails closed). Reads one file, writes nothing.

``--scenarios`` (MM-MVP-026, T-3299) prints instead one JSON line: the scenario registry's facts as the lane computes
them (option_lane.scenarios: strategy id, the frozen baseline, and each entry's id, name, engine, version, maturity,
regimes, content config hash and problem). It is the contract the research registry's nightly scenario sync
(backtest.research.registry --sync-scenarios) reads in its own process, so the hash rule lives once, here.
"""
from __future__ import annotations

import json
import sys


def line(params: dict) -> str:
    from ideas.ideas.option_lane import qualify
    cfg = qualify.settings(params)
    if cfg is None:
        return "option_lane.qualification disabled"
    return (f"option_lane.qualification version={cfg['version']} regime_bars={int(cfg['regime_bars'])} "
            f"by_regime={'on' if cfg.get('by_regime') is not None else 'off'}")


def scenario_facts(params: dict) -> dict:
    """The scenario registry's facts (JSON-safe); ``scenarios`` empty when the block is absent."""
    from ideas.ideas.option_lane.scenarios import registry
    book = registry.load(params)
    if book is None:
        return {"strategy_id": None, "baseline": None, "scenarios": []}
    rows = []
    for s in sorted(book.scenarios.values(), key=lambda x: x.scenario_id):
        regimes = s.settings.get("regimes") or ([s.settings["regime"]] if s.settings.get("regime") else [])
        rows.append({**s.facts(), "regimes": list(regimes), "problem": s.problem})
    base = book.baseline
    return {"strategy_id": book.strategy_id,
            "baseline": {"strategy_id": base["strategy_id"], "config_hash": base["config_hash"],
                         "live_hash": base["live_hash"]},
            "scenarios": rows}


def main(argv=None) -> int:
    from ideas.ideas.option_lane.qualify import QualifyConfigError
    from ideas.ideas.option_lane.scenarios.registry import ScenarioConfigError
    from shared.contracts.ideas_params import load_params
    args = list(sys.argv[1:] if argv is None else argv)
    if "--scenarios" in args:
        try:
            print(json.dumps(scenario_facts(load_params()), sort_keys=True))
        except ScenarioConfigError as exc:
            print(f"option_lane.scenarios INVALID: {exc}", file=sys.stderr)
            return 2
        return 0
    try:
        print(line(load_params()))
    except QualifyConfigError as exc:
        print(f"option_lane.qualification INVALID: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
