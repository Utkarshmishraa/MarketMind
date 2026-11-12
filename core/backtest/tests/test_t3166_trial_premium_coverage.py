"""T-3166: 19-47 % of the paper trials' planned trades had no premium bars to price them, and the backtest result never
said so (only their rejection rows did, in a separate file). The run's result now carries, per layer and trial family,
the trades planned, priced and left unpriced (stats.json ``trial_premium_coverage``). Plain rows, no data, no clock."""
from __future__ import annotations

import json

from backtest.core import engine
from backtest.core.cli import RejectedWriter
from ideas.ideas import paper_trials

TRIAL = sorted(paper_trials.FAMILIES)[0]
OTHER = "EMA44_NOT_A_TRIAL"


def _rejection(layer: str, family: str, code: str, reason: str = "why") -> str:
    return json.dumps({"layer": layer, "family": family, "reason_code": code, "reason": reason})


def test_the_writer_counts_unpriced_trades_by_layer_and_family(tmp_path):
    with RejectedWriter(tmp_path / "rejected.jsonl") as rows:
        rows.extend_serialized([
            _rejection("REAL_OPTION", TRIAL, engine.PREMIUM_UNAVAILABLE),
            _rejection("REAL_OPTION", TRIAL, engine.PREMIUM_UNAVAILABLE),
            _rejection("MODELLED", TRIAL, engine.PREMIUM_UNAVAILABLE),
            _rejection("REAL_OPTION", TRIAL, "NO_LEVELS", reason="after PREMIUM_UNAVAILABLE_OR_STALE elsewhere"),
            _rejection("REAL_OPTION", TRIAL, "NO_CONTRACT", reason='"PREMIUM_UNAVAILABLE_OR_STALE"'),
        ])
    assert rows.count == 5
    assert rows.no_premium == {("REAL_OPTION", TRIAL): 2, ("MODELLED", TRIAL): 1}


def test_coverage_says_planned_priced_and_unpriced_per_trial_family():
    trades = [{"layer": "REAL_OPTION", "family": TRIAL}] * 3 + [{"layer": "REAL_OPTION", "family": OTHER}] * 4
    no_premium = {("REAL_OPTION", TRIAL): 1, ("MODELLED", TRIAL): 2, ("REAL_OPTION", OTHER): 9}
    assert engine.trial_premium_coverage(trades, no_premium) == {
        "MODELLED": {TRIAL: {"planned": 2, "priced": 0, "no_premium": 2, "priced_share": 0.0}},
        "REAL_OPTION": {TRIAL: {"planned": 4, "priced": 3, "no_premium": 1, "priced_share": 0.75}},
    }
    assert engine.trial_premium_coverage([], {}) == {}


def test_the_run_result_carries_the_coverage(tmp_path, monkeypatch):
    from backtest.core import cli, stats

    def fake_run(config, root, symbols, intervals, layers, progress, regime_rows, rejected_candidates,
                 not_evaluated, **compute):
        rejected_candidates.extend_serialized([_rejection("REAL_OPTION", TRIAL, engine.PREMIUM_UNAVAILABLE)])
        return [{"layer": "REAL_OPTION", "family": TRIAL, "session": "2026-11-06", "symbol": "NIFTY"}]

    written = {}
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BATCH_RESULT_FILE", str(tmp_path / "result.json"))
    monkeypatch.setattr(engine, "run", fake_run)
    monkeypatch.setattr(stats, "build", lambda trades, config, meta: {**meta, "layers": {}, "universe": {},
                                                                       "regime": {}, "symbols": {}})
    monkeypatch.setattr(stats, "write", lambda result, path: written.update(result))
    assert cli.main(["run", "--layers", "REAL_OPTION"]) == 0
    assert written["trial_premium_coverage"] == {
        "REAL_OPTION": {TRIAL: {"planned": 2, "priced": 1, "no_premium": 1, "priced_share": 0.5}}}
