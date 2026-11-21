"""T-3446: the research library's whole-search correction (backtest/research/search_correction.py) and its evidence tiers, on synthetic
daily series with fixed seeds (no market data, no Kite, no orders).

Fails on the old code: there was no whole-search test (the module did not exist), the library's development cache kept no daily series,
and a line carried no evidence tier.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from backtest import research_rules as rr
from backtest.research import search_correction as sc
from test_t3231_research_rules import FIXED, SESSION, _registry, _row, data  # noqa: F401 - fixture; the one toy registry

DAYS = [f"d{i:04d}" for i in range(600)]


def _search(rng, tries: int, planted: dict | None = None, common: float = 0.3) -> dict:
    """``tries`` daily series over 600 sessions: pure noise sharing a market factor (the tries are dependent, as a real search's are), plus
    ``planted`` {key: daily mean} real edges."""
    market = rng.normal(0, 1, len(DAYS))
    out = {}
    for k in range(tries):
        x = common * market + rng.normal(0, 1, len(DAYS))
        out[f"noise{k:03d}"] = dict(zip(DAYS, x))
    for key, mean in (planted or {}).items():
        out[key] = dict(zip(DAYS, mean + rng.normal(0, 1, len(DAYS))))
    return out


def test_a_pure_noise_search_is_not_significant_although_its_best_naive_t_is():
    series = _search(np.random.default_rng(11), 300)
    got = sc.reality_check(series, reps=500, seed=7)
    assert got["state"] == "OK" and got["trials"] == 300 and got["sessions"] == 600 and got["reps_done"] == 500
    assert got["max_naive_t"] > 1.96                      # read alone, the best of 300 noise tries looks significant
    assert got["spa_p"] > 0.05 and got["white_rc_p"] > 0.05 and not got["significant"]
    assert not any(v["beats_search"] for v in got["per_try"].values())
    assert got["spa_lower_p"] <= got["spa_p"] <= got["spa_upper_p"]   # Hansen's liberal <= consistent <= conservative


def test_a_planted_real_edge_survives_the_whole_search():
    series = _search(np.random.default_rng(12), 300, planted={"edge": 0.25})
    got = sc.reality_check(series, reps=500, seed=7)
    assert got["best"] == "edge" and got["significant"] and got["spa_p"] <= 0.01 and got["white_rc_p"] <= 0.05
    assert got["per_try"]["edge"]["beats_search"]
    assert sum(v["beats_search"] for v in got["per_try"].values()) <= 3


def test_the_bootstrap_is_synchronized_seeded_and_reproducible():
    series = _search(np.random.default_rng(13), 20, planted={"edge": 0.1})
    a, b = sc.reality_check(series, reps=300, seed=5), sc.reality_check(series, reps=300, seed=5)
    assert a["spa_p"] == b["spa_p"] and a["per_try"] == b["per_try"]
    # synchronized: two identical tries get identical bootstrap means, so the same t (an independent draw per try would not)
    twin = {**series, "twin": dict(series["edge"])}
    got = sc.reality_check(twin, reps=300, seed=5)
    assert got["per_try"]["twin"]["t"] == got["per_try"]["edge"]["t"]
    assert got["mean_block"] == float(max(1, round(600 ** (1 / 3))))   # max(hold, round(n^(1/3)))


def test_a_short_time_cap_is_partial_and_gives_no_verdict():
    series = _search(np.random.default_rng(14), 10, planted={"edge": 0.5})
    got = sc.reality_check(series, reps=1000, seed=5, max_seconds=0.0, min_reps=200)
    assert got["state"] == "PARTIAL" and got["reps_done"] == sc.CHUNK and not got["significant"]
    assert sc.reality_check({"a": {"d1": 1.0}}, reps=10)["state"] == "UNAVAILABLE"


def test_benjamini_yekutieli_controls_the_fdr_on_a_known_mix():
    """100 hypotheses, 20 true effects, equicorrelated nulls (rho 0.5): the BY-selected set's false share averages at most q."""
    from math import erf, sqrt
    rng = np.random.default_rng(21)
    q, fdp, power = 0.10, [], []
    for _ in range(300):
        common = rng.normal()
        z = sqrt(0.5) * common + sqrt(0.5) * rng.normal(size=100)
        z[:20] += 4.0
        p = {i: 0.5 * (1 - erf(v / sqrt(2))) for i, v in enumerate(z)}
        adj = sc.benjamini_yekutieli(p)
        sel = [i for i, v in adj.items() if v <= q]
        fdp.append(sum(1 for i in sel if i >= 20) / max(len(sel), 1))
        power.append(sum(1 for i in sel if i < 20) / 20)
    assert np.mean(fdp) <= q and np.mean(power) > 0.3
    # BH times c(m); unscored registered lines (m larger) only raise q
    one = sc.benjamini_yekutieli({"a": 0.01, "b": 0.04})
    assert one == {"a": pytest.approx(0.03), "b": pytest.approx(0.06)}   # c(2) = 1.5: 0.01 x 2 x 1.5 / 1, 0.04 x 2 x 1.5 / 2
    assert sc.benjamini_yekutieli({"a": 0.01}, m=10)["a"] > sc.benjamini_yekutieli({"a": 0.01})["a"]


def _ok_search(key):
    return {"state": "OK", "significant": True, "alpha": 0.05, "spa_p": 0.001, "critical_t": 3.0, "per_try": {key: {"t": 5.0, "beats_search": True}}}


def test_the_evidence_ladder_climbs_one_rung_at_a_time_and_says_what_is_missing():
    kw = dict(line_try="R\tup\tprimary", fdr_q=0.1, halves_positive=True, neighbours_positive=True, cost_ok=True)
    assert sc.evidence_tier(search={"state": "OK", "significant": False, "spa_p": 0.4, "alpha": 0.05}, by_q=0.01, holdout=None,
                            forward=None, **kw)["evidence_tier"] == sc.RESEARCH
    got = sc.evidence_tier(search=_ok_search(kw["line_try"]), by_q=0.01, holdout=None, forward=None, **kw)
    assert got["evidence_tier"] == sc.CONFIRMED and "holdout" in got["evidence_reasons"][0]
    held = {"holdout_mean": 0.2, "holdout_t": 2.5}
    got = sc.evidence_tier(search=_ok_search(kw["line_try"]), by_q=0.01, holdout=held, forward={"n": 10, "mean": 0.1, "t": 1.0}, **kw)
    assert got["evidence_tier"] == sc.HOLDOUT_PASSED and "paper" in got["evidence_reasons"][0]
    fwd = {"n": 40, "mean": 0.1, "t": 2.4}
    assert sc.evidence_tier(search=_ok_search(kw["line_try"]), by_q=0.01, holdout=held, forward=fwd, **kw)["evidence_tier"] == sc.ROBUST
    kw["cost_ok"] = False
    assert sc.evidence_tier(search=_ok_search(kw["line_try"]), by_q=0.01, holdout=held, forward=fwd, **kw)["evidence_tier"] == sc.PAPER_VALIDATED
    # a passed holdout without the search confirmation does not skip a rung
    assert sc.evidence_tier(search=_ok_search(kw["line_try"]), by_q=0.5, holdout=held, forward=fwd, **kw)["evidence_tier"] == sc.RESEARCH
    rows = [{"detail": {"rule": "R", "holdout_mean": 0.2, "holdout_t": 2.5}, "spent_at": "2026-11-14"}, {"detail": {"ticket": "T-1"}}]
    assert sc.holdout_result("R", "up", rows)["holdout_t"] == 2.5 and sc.holdout_result("S", "up", rows) is None


def test_the_night_adds_the_labels_beside_the_grade_and_reuses_the_bootstrap(tmp_path, data):
    from option_charges import load_costs
    registry, costs, out = _registry(tmp_path, [_row()]), load_costs(), tmp_path / "root" / rr.OUT
    cfg = {"bootstrap_reps": 200, "min_reps": 200, "seed": 3}
    body = rr.night(SESSION, data, registry=registry, costs=costs, out=out, ledger=tmp_path / "trials.jsonl", now=FIXED, search_settings=cfg)
    s = body["search_correction"]
    assert s["state"] == "OK" and s["tries_in_bootstrap"] == len(rr.declared_tries(registry["rules"][0])) and s["reused"] is False
    assert s["tries_counted"] == body["tries_counted"] and "per_try" not in s and s["fdr"]["method"].startswith("Benjamini-Yekutieli")
    line = body["rules"][0]["tiers"]["up"]
    assert line["tier"] in rr.TIERS and line["evidence_tier"] in sc.LADDER and line["by_q"] is not None and "spa_t" in line
    cache = json.loads((out / "dev" / "TOY_BREAK.json").read_text(encoding="utf-8"))
    assert cache["format"] == rr.DEV_FORMAT and cache["series"] and "series" not in cache["development"]
    assert "series" not in json.dumps(json.loads((out / "latest.json").read_text(encoding="utf-8"))["rules"][0]["development"])
    again = rr.night(SESSION, data, registry=registry, costs=costs, out=out, ledger=tmp_path / "trials.jsonl", now=FIXED, search_settings=cfg)
    assert again["search_correction"]["reused"] is True and again["search_correction"]["spa_p"] == s["spa_p"]
    assert rr.view(tmp_path / "root")["search_correction"]["state"] == "OK"


def test_a_development_cache_from_before_the_series_reruns_once(tmp_path, data):
    """T-3367 cache key: DEV_FORMAT is part of the key, so a figure cached without the daily series reruns ("cache format")."""
    from option_charges import load_costs
    registry, costs, out = _registry(tmp_path, [_row()]), load_costs(), tmp_path / "root" / rr.OUT
    cfg = {"bootstrap_reps": 200, "min_reps": 200}
    rr.night(SESSION, data, registry=registry, costs=costs, out=out, ledger=tmp_path / "trials.jsonl", now=FIXED, search_settings=cfg)
    path = out / "dev" / "TOY_BREAK.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    old.pop("format"), old.pop("series")
    old["key"] = "pre-t3446-key"
    path.write_text(json.dumps(old), encoding="utf-8")
    got = rr.night(SESSION, data, registry=registry, costs=costs, out=out, ledger=tmp_path / "trials.jsonl", now=FIXED, search_settings=cfg)
    rule = got["rules"][0]
    assert rule["development_reused"] is False and rule["development_rerun_because"] == ["cache format"]
    assert json.loads(path.read_text(encoding="utf-8"))["series"]


def test_the_settings_are_in_validation_yaml_and_the_registry_marks_them_uncalibrated():
    from backtest.splits import load_validation
    import yaml
    from pathlib import Path
    block = load_validation()["search_correction"]
    assert sc.settings()["bootstrap_reps"] == block["bootstrap_reps"] and block["mean_block"] == "auto"
    reg = yaml.safe_load((Path(rr.__file__).resolve().parents[1] / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in reg["settings"] if r.get("id") == "ops.search_correction")
    # T-4336 (21 Nov 2026): statistics method settings, each fixed by a cited method: OWNER_CHOICE (no market claim); the default and the cited DOI stay pinned
    assert row["status"] == "OWNER_CHOICE" and row["default"] == block and "doi.org/10.1198/073500105000000063" in row["note"]
