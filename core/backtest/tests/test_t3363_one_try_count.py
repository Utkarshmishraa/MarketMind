"""T-3363: ONE honest try count. Every search counts by its real number of tries (trial_ledger.TRY_UNIT), whatever rule it produced;
the research library's Holm figure reads that one count. T-3433 (method audit 13 Nov 2026): Holm is a label; PROVEN's deflated Sharpe
counts the family's effective tries (a mined rule: the one count in full); SMALL EDGE's false-discovery count takes scored lines only, an
unscored one is NOT SCORED YET. Fixed search logs, no clock."""
from __future__ import annotations

import json

import pytest

from backtest import research_rules as rr
from backtest import trial_ledger as tl

T3121 = {"ticket": "T-3121", "study": "backtest.tools.setup_search", "layer_a_combinations_tried": 27236, "layer_b_combinations_tried": 8226062}
T3146 = {"ticket": "T-3146", "study": "backtest.tools.setup_tuning", "settings_tried_per_setup": {"1": 786, "2": 839, "3": 479}}
T3200 = {"ticket": "T-3200", "study": "backtest.tools.alert_noise_search", "combinations_tried": 2412622, "earlier_runs_tried": 349297,
         "by_sample": {"both": 717264, "my_strategy": 654957, "recorded": 691104}}


def _jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_every_tries_key_counts_and_a_stated_total_is_never_added_twice():
    assert tl.search_tries(T3121) == 27236 + 8226062                     # no combinations_tried key: was read as 0
    assert tl.search_tries(T3146) == 786 + 839 + 479                     # a per-setup map
    assert tl.search_tries(T3200) == 2412622                             # earlier runs are inside the stated total
    assert tl.search_tries({"combinations_tried": 10, "layer_b_combinations_tried": 40}) == 40   # never fewer than its parts
    assert tl.search_tries({"layer_a_combinations_tried": None, "layer_b_combinations_tried": 5}) == 5


def test_a_tries_key_the_counter_cannot_read_is_refused_never_zero():
    with pytest.raises(ValueError):
        tl.search_tries({"ticket": "T-1", "combinations_tried": "lots"})
    with pytest.raises(ValueError):
        tl.search_tries({"ticket": "T-1", "settings_tried": [3, 4]})


def test_every_committed_search_row_is_readable_and_t3121_counts_its_eight_million():
    rows = tl.read_rows(tl.SEARCHES)
    assert rows and all(isinstance(tl.search_tries(r), int) for r in rows)
    assert all(tl.search_tries(r) > 0 for r in rows), "a committed search row that counts no try"
    got = tl.one_try_count(runtime=None)
    assert got["by_ticket"]["T-3121"] >= 8226062 and got["by_ticket"]["T-3154"] >= 132256
    assert got["total"] >= 8226062 + 132256 + 2412622 + 1130382
    assert set(got["missing"]) == {"runtime_ledger", "setup_tests", "lane_challenger"}


def test_the_one_count_sums_every_source_and_counts_a_study_once(tmp_path):
    searches = _jsonl(tmp_path / "searches.jsonl", [T3121, {"ticket": "T-9", "combinations_tried": 2}])
    register = _jsonl(tmp_path / "register.jsonl", [{"ticket": "T-9"}] * 5 + [{"ticket": "T-8"}] * 3)
    runtime = _jsonl(tmp_path / "trials.jsonl", [{"source": "RESEARCH_RULE", "family": "X"}] * 4)
    setups = _jsonl(tmp_path / "tries.jsonl", [{"setup": "a"}] * 6)
    nights = tmp_path / "challengers"
    nights.mkdir()
    (nights / "2026-11-10.json").write_text(json.dumps({"candidates": 7}), encoding="utf-8")
    (nights / "2026-11-11.json").write_text(json.dumps({"verdict": "YIELDED"}), encoding="utf-8")
    got = tl.one_try_count(runtime=runtime, searches=searches, register=register, setup_tries=setups, challengers=nights)
    assert got["by_ticket"] == {"T-3121": 8253298, "T-8": 3, "T-9": 5}   # T-9: the larger of its 2 searched and 5 registered
    assert got["parts"] == {"studies": 8253306, "runtime_ledger": 4, "setup_tests": 6, "lane_challenger": 7}
    assert got["total"] == 8253323 and got["missing"] == [] and "one try" in got["unit"]


def _line(t: float, n: int = 400) -> dict:
    half = {"n": n // 2, "mean": 0.1}
    return {"all": {"n": n, "days": n, "mean": 0.1, "t": t, "se": 0.1 / t}, "halves": {"first": half, "second": half}}


def _result(name: str, t: float) -> dict:
    return {"name": name, "development": {"lines": {"up": {rr.PRIMARY: _line(t), "near": _line(1.0), "far": _line(1.0)}}}}


def test_a_registered_line_not_scored_yet_is_never_graded_and_never_sets_the_bar():
    """T-3433 C2 (replaces T-3363's p = 1 for unscored lines, which turned BH into Bonferroni): an unscored line is NOT SCORED YET and
    stays out of the false-discovery count; the night shards the library so every line is scored within a week."""
    library = [_result("ORB", 2.86)] + [{"name": f"R{i}", "state": "WAITING_BUDGET"} for i in range(3)]
    rr.tiers(library, 10, registered=[("ORB", "up")] + [(f"R{i}", "up") for i in range(199)])
    assert library[0]["tiers"]["up"]["tier"] == rr.SMALL_EDGE and library[0]["tiers"]["up"]["bh_families"] == 1
    assert all(r["tiers"] == {"up": {**r["tiers"]["up"], "tier": rr.NOT_SCORED}} for r in library[1:])
    scored = [_result("ORB", 2.86)] + [_result(f"R{i}", 0.01) for i in range(60)]             # 60 scored families with nothing in them
    rr.tiers(scored, 10, registered=[("ORB", "up")] + [(f"R{i}", "up") for i in range(60)])
    got = scored[0]["tiers"]["up"]
    assert got["tier"] == rr.NO_EDGE and got["bh_q"] > rr.BH_Q and got["family_selected"] is False


def test_holm_reads_the_one_count_and_a_mined_rule_carries_it_into_the_deflated_sharpe():
    """T-3433 C1: Holm over every counted try is a label; the deflated Sharpe counts the family's own tries, except for a rule mined from
    the big searches (a live My strategy row), which carries the one count in full."""
    research = [_result("R", 5.0)]
    rr.tiers(research, tl.one_try_count(runtime=None)["total"], registered=[("R", "up")])
    mined = [{**_result("R", 5.0), "detector": rr.LIVE_DETECTOR + "research_rule"}]
    total = tl.one_try_count(runtime=None)["total"]
    rr.tiers(mined, total, registered=[("R", "up")])
    r, m = research[0]["tiers"]["up"], mined[0]["tiers"]["up"]
    assert r["holm_p"] == m["holm_p"] and r["holm_p"] > rr.HOLM_ALPHA       # Holm at m >= 12 M: shown, not a check
    assert r["dsr_trials"] == 3 and m["dsr_trials"] == total
    assert m["deflated_sharpe"] < r["deflated_sharpe"]


def test_study_evidence_shows_the_one_count():
    tries = {"total": 12, "parts": {"studies": 12}, "unit": tl.TRY_UNIT}
    got = tl.study_evidence([{"family": "F", "evaluated_at": "2026-11-01"}], [], 100, tries)
    assert got["attempted_trials"] == 12 and got["tries_parts"] == {"studies": 12} and got["tries_unit"] == tl.TRY_UNIT
    assert tl.study_evidence([{"family": "F", "evaluated_at": "2026-11-01"}], [], 100)["attempted_trials"] == 1
