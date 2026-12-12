"""T-3367 (review 12 Nov, F10): the research library's cached development figure is keyed on what that rule's development run reads:
the cost its own instrument is charged, its development bars, and its detector's helper code. Fails on the old code: ``_dev_key`` held
only the rule version and the dev span, so a costs.yaml change (or re-adjusted bars) reused the stale figure.

Mocked day bars and a fixed session (test_t3231's fixtures); no market data, no Kite, no orders.
"""
from __future__ import annotations

import copy
import os
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from option_charges import load_costs

from backtest import research_rules as rr
from test_t3231_research_rules import FIXED, SESSION, _registry, _row, data  # noqa: F401 - fixture; pytest's own module (one toy registry)


def _night(tmp_path, d, registry, costs):
    out = tmp_path / "root" / rr.OUT
    return rr.night(SESSION, d, registry=registry, costs=costs, out=out, ledger=tmp_path / "trials.jsonl", now=FIXED)


def _futures_costs_raised(costs: dict) -> dict:
    """The futures exchange rate doubled (no dated schedule overrides it): the futures fee of every development session changes."""
    raised = copy.deepcopy(costs)
    raised["futures"]["nse_txn_pct"] = float(raised["futures"]["nse_txn_pct"]) * 2
    return raised


def test_a_cost_change_reruns_the_development_and_an_unrelated_cost_does_not(tmp_path, data):
    registry, costs = _registry(tmp_path, [_row()]), load_costs()
    first = _night(tmp_path, data, registry, costs)["rules"][0]
    assert first["development_reused"] is False   # the toy universe holds NIFTY, so it is graded against the option too
    assert set(first["development_inputs"]) == {"costs", "bars", "code", "option_model"}
    unrelated = copy.deepcopy(costs)
    unrelated["equity_delivery"] = {**unrelated["equity_delivery"], "t3367_unread": 1}   # a futures row never reads delivery costs
    assert _night(tmp_path, data, registry, unrelated)["rules"][0]["development_reused"] is True
    changed = _night(tmp_path, data, registry, _futures_costs_raised(costs))["rules"][0]
    assert changed["development_reused"] is False and changed["development_rerun_because"] == ["costs"]


def test_a_row_graded_as_an_option_reruns_when_the_option_model_changes(monkeypatch):
    from backtest.research import grading
    for name in ("costs_digest", "bars_digest", "code_digest"):
        monkeypatch.setattr(rr, name, lambda *a: "x")
    monkeypatch.setattr(rr, "rule_symbols", lambda row, data: row["universe"])
    index = {"costs": "futures", "universe": ["NIFTY 50"], "detector": "m:f"}
    first = rr.dev_inputs(index, None, {})
    assert "option_model" in first
    assert "option_model" not in rr.dev_inputs({**index, "universe": ["AAA"]}, None, {})   # a stock research row: no option charged
    monkeypatch.setattr(grading, "DELTA", 0.6)
    assert rr.dev_inputs(index, None, {})["option_model"] != first["option_model"]


def test_changed_development_bars_rerun_and_a_bar_after_the_split_does_not(tmp_path, data):
    registry, costs = _registry(tmp_path, [_row()]), load_costs()
    _night(tmp_path, data, registry, costs)
    later = next(b for b in data.bars["AAA"] if b.session.isoformat() not in data.development)
    later.close *= 1.05                                                    # a forward / holdout bar: not a development input
    assert _night(tmp_path, data, registry, costs)["rules"][0]["development_reused"] is True
    data.__dict__.pop("_series_digests")                                   # the next night
    early = next(b for b in data.bars["AAA"] if b.session.isoformat() in data.development)
    early.close *= 1.05                                                    # a re-adjusted development bar
    changed = _night(tmp_path, data, registry, costs)["rules"][0]
    assert changed["development_reused"] is False and changed["development_rerun_because"] == ["bars"]


def test_the_code_digest_covers_the_detectors_helpers_by_meaning(tmp_path, monkeypatch):
    root = tmp_path / "core"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text('"""doc only."""\n', encoding="utf-8")
    (root / "pkg" / "helper.py").write_text("def edge():\n    return 1\n", encoding="utf-8")
    (root / "pkg" / "other.py").write_text("X = 1\n", encoding="utf-8")
    (root / "pkg" / "rule.py").write_text("from pkg.helper import edge\n", encoding="utf-8")
    from backtest.core import closure
    monkeypatch.setattr(closure, "ROOT", root)
    row = {"detector": "pkg.rule:research_rule"}
    def digest():
        rr._CODE_DIGESTS.clear()
        return rr.code_digest(row)
    first = digest()
    (root / "pkg" / "helper.py").write_text('def edge():\n    """a docstring changes no result."""\n    return 1  # note\n', encoding="utf-8")
    (root / "pkg" / "other.py").write_text("X = 2\n", encoding="utf-8")   # not imported by the rule
    assert digest() == first
    (root / "pkg" / "helper.py").write_text("def edge():\n    return 2\n", encoding="utf-8")
    assert digest() != first


def test_unchanged_file_stats_reuse_the_stored_digest_and_a_rewrite_with_the_same_bars_keeps_it(tmp_path):
    files = [tmp_path / "2023.json.gz", tmp_path / "2025.json.gz"]
    for f in files:
        f.write_bytes(b"x")
    bars = [SimpleNamespace(session=date(2023, 5, 2), open=1.0, high=2.0, low=0.5, close=1.5, volume=10)]
    reads = []

    class D(rr.Data):
        def daily(self, symbol):
            reads.append(symbol)
            return bars

    d = D(SimpleNamespace(_paths=lambda kind, symbol: files), {"development": {"2023-05-02"}, "holdout_from": "2024-04-30"}, None, tmp_path)
    first = rr.series_digest(d, "day", "AAA")
    stats = d.bars_memo["day|AAA"]["stats"]
    assert [Path(s[0]).name for s in stats] == ["2023.json.gz"]            # a year after the holdout start holds no development bar
    d.__dict__.pop("_series_digests")
    assert rr.series_digest(d, "day", "AAA") == first and reads == ["AAA"]   # same stats: not read again
    files[0].write_bytes(b"xy")                                           # another job rewrote the file: read again, same bars
    os.utime(files[0], ns=(1, 1))
    d.__dict__.pop("_series_digests")
    assert rr.series_digest(d, "day", "AAA") == first and reads == ["AAA", "AAA"]
