"""T-3623 round 3 (owner 15 Nov 2026 night plan): the frozen dev panel, Track A (explainer) and Track B (one-token
classifier) files, the explainer's deterministic checks, the classifier's metrics and pick rule, and the plain-words progress.
Old code had none of these: no panel outside the audit, no explainer target keeping the numeric verdict, no H/F label, no
balanced accuracy / ECE / audit rule, no progress words."""
from __future__ import annotations

import json

from aiad.intelligence import (dev_panel, explainer_check, round3_data, round3_metrics, setup_lessons, setup_read,
                               train_words)


def trade(session="2019-03-05", family="TRIAL_NIFTY_ORB60", side="CE", net=120.0):
    """One backtest trade record (setup_lessons' input), entry fields and the label only."""
    return json.dumps({"family": family, "symbol": "NIFTY", "side": side, "session": session, "entry_at": f"{session}T10:45:00+05:30",
                       "interval": "5minute", "entry": 100.0, "stop": 80.0, "t1": 140.0, "expiry": "2019-03-14", "strike": 11000.0,
                       "iv": 0.15, "underlying_invalidation": None, "market_trend": "RANGE", "market_vol": "NORMAL_VOL",
                       "alignment": "ALIGNED", "atr_percentile": 0.42, "vol_bucket": "VOL2", "sector": None, "layer": "MODELLED",
                       "premium_basis": "MODELLED", "fill_basis": "SLOT_PRICE", "net_rupees": net, "outcome": "NEITHER",
                       "horizon_complete": True, "horizon_end": session, "label_horizon": "SAME_DAY_PLAN_EXIT",
                       "managed_exit": {"plan_exit_at": f"{session}T15:30:00+05:30"}})


def test_pool_drops_every_line_past_the_validation_span_unparsed_and_skips_the_audit():
    rows = [trade("2022-06-01", family="INTRADAY_44EMA_PULLBACK"), trade("2023-03-01", family="INTRADAY_44EMA_PULLBACK"),
            '{"session": "2024-01-03", this line is never parsed', '{"session":"2025-07-17", "x": ']
    audit = {setup_lessons.build([rows[1]])[0]["id"]}
    pool = dev_panel.pool(rows, audit)
    assert [r["date"] for r in pool] == ["2022-06-01"] and all(r["split"] == "validation" for r in pool)


def _cand(i, setup, positive, p, source="pool", **kw):
    return {"id": f"{setup}-{i}", "setup": setup, "date": f"2022-01-{i % 28 + 1:02d}", "source": source, "positive": positive,
            "p": p, "item_p": setup == dev_panel.PULLBACK, **kw}


def test_freeze_is_120_representative_plus_four_hard_groups_of_20():
    cands = []
    for s in ("banknifty_st30", "ema44_pullback_calls", "ema44_pullback_puts", "nifty_open_trials", dev_panel.PULLBACK):
        cands += [_cand(i, s, i % 3 == 0, 0.3 + (i % 5) / 10, market_vol="HIGH_VOL" if i % 4 == 0 else "NORMAL_VOL",
                        alignment="ALIGNED", regime="sideways" if i % 4 == 0 else "up") for i in range(90)]
    panel = dev_panel.freeze(cands)
    groups = {g: [r for r in panel if r["group"] == g] for g in ("representative", *dev_panel.HARD)}
    assert len(panel) == 200 and len({r["id"] for r in panel}) == 200
    assert len(groups["representative"]) == 120 and {len(groups[g]) for g in dev_panel.HARD} == {20}
    assert all(sum(r["setup"] == s for r in groups["representative"]) == 24 for s in {r["setup"] for r in cands})
    assert all((r["p"] >= 0.5) != r["positive"] for r in groups["numeric_mistake"])
    assert all(r["setup"] in dev_panel.RARE for r in groups["rare_setup"])
    assert all(dev_panel.hard_regime(r) for r in groups["hard_regime"])
    assert all(r["item_p"] for r in groups["near_line"])   # an item-level probability first: a constant base rate says nothing
    assert dev_panel.sha(panel) == dev_panel.sha(dev_panel.freeze(list(reversed(cands))))   # the same panel every time


def _item(positive):
    lesson = setup_lessons.build([trade("2019-03-05", net=50.0 if positive else -50.0)])[0]
    base = {"n": 10, "works": 4, "p": 0.4}
    return {"id": lesson["id"], "setup": lesson["setup"], "date": lesson["date"], "positive": positive, "p": 0.4,
            "evidence": setup_read.facts_of(lesson, base)}


def test_track_a_keeps_the_numeric_verdict_and_never_sees_the_outcome():
    won, lost = round3_data.row_of("A", _item(True), True), round3_data.row_of("A", _item(False), True)
    assert won["messages"] == lost["messages"]   # the outcome is in neither the input nor the target
    answer = json.loads(won["messages"][1]["content"])
    assert answer["verdict"] == won["verdict"] == "FAILS"   # the numeric reader's call (train base rate 40 %)
    assert answer["unknown"] == ["sector"]   # an index has no sector: named unknown, never cited
    assert explainer_check.passed(explainer_check.check(won["messages"][1]["content"], won["evidence"], won["verdict"]))


def test_track_b_target_starts_with_the_one_letter_label():
    assert round3_data.row_of("B", _item(True), True)["messages"][1]["content"].startswith("H\n")
    assert round3_data.row_of("B", _item(False), True)["messages"][1]["content"].startswith("F\n")
    assert len(round3_data.row_of("B", _item(True), False)["messages"]) == 1   # a scoring row carries no answer


def test_explainer_checks_catch_each_failure():
    row = round3_data.row_of("A", _item(True), True)
    good = json.loads(row["messages"][1]["content"])
    ev, verdict = row["evidence"], row["verdict"]
    flipped = {**good, "verdict": "WORKS"}
    assert not explainer_check.check(json.dumps(flipped), ev, verdict)["verdict_kept"]
    bad_id = {**good, "why": [{"text": "Something.", "cites": ["order_book"]}]}
    assert explainer_check.check(json.dumps(bad_id), ev, verdict)["invalid_ids"] == ["order_book"]
    number = {**good, "why": [{"text": "Trades of this setup ended above costs 73 % of the time.", "cites": ["base_rate"]}]}
    assert explainer_check.check(json.dumps(number), ev, verdict)["unsupported_numbers"]
    entity = {**good, "why": [{"text": "RELIANCE is in a RANGE.", "cites": ["market"]}]}
    assert explainer_check.check(json.dumps(entity), ev, verdict)["unsupported_entities"] == ["RELIANCE"]
    assert not explainer_check.check("not json", ev, verdict)["schema"]
    report = explainer_check.score([row], {row["id"]: row["messages"][1]["content"]})
    assert report["total"]["clean_outputs"] == 1 and not report["automated_pass"]   # 1 output is under the gate's 300
    assert report["fails"] == ["only 1 outputs, the gate needs 300"]


def test_metrics_balanced_accuracy_wilson_ece_and_the_pick():
    ys = [True, True, False, False, False, False]
    m = round3_metrics.card([0.9, 0.2, 0.1, 0.1, 0.6, 0.3], ys, ["d1", "d1", "d2", "d2", "d3", "d3"])
    assert m["accuracy"] == round(4 / 6, 4) and m["hold_recall"] == 0.5 and m["fail_recall"] == 0.75
    assert m["balanced_accuracy"] == 0.625 and m["accuracy_95"][0] < m["accuracy"] < m["accuracy_95"][1]
    assert round3_metrics.ece([1.0, 0.0], [True, False]) == 0.0
    t = lambda b, bal, h=0.5, f=0.5, setup_b=0.2: {"overall": {"model": {"brier": b, "balanced_accuracy": bal, "hold_recall": h,  # noqa: E731
                                                                          "fail_recall": f}},
                                                    "s1": {"model": {"brier": setup_b}, "numeric reader": {"brier": 0.21}}}
    k = round3_metrics.rank_key
    assert k(t(0.240, 0.5)) < k(t(0.250, 0.9))   # Brier first
    assert k(t(0.2401, 0.6)) < k(t(0.2404, 0.5))   # equal to 0.001: balanced accuracy next
    assert k(t(0.24, 0.6, 0.4, 0.8)) < k(t(0.24, 0.6, 0.3, 0.9))   # then the worse of hold and fail recall
    assert k(t(0.24, 0.6, setup_b=0.2)) < k(t(0.24, 0.6, setup_b=0.3))   # then per-setup consistency against the numbers
    numeric = {"brier": 0.23, "balanced_accuracy": 0.55}
    assert round3_metrics.audit_pass({"brier": 0.235, "balanced_accuracy": 0.56}, numeric)[0]
    assert not round3_metrics.audit_pass({"brier": 0.25, "balanced_accuracy": 0.7}, numeric)[0]
    assert not round3_metrics.audit_pass({"brier": 0.22, "balanced_accuracy": 0.5}, numeric)[0]


def test_progress_line_is_plain_words():
    line = train_words.step_line("Track B run D", 200, 470, 200 * 3.8, 0.2134, 250)
    assert line == "Track B run D: step 200 of 470 (43 %), about 17 min left, learning error 0.21, next practice check at step 250"


def test_progress_writes_words_and_raw_numbers_apart(tmp_path):
    p = train_words.Progress(tmp_path / "progress.txt", tmp_path / "debug.log", "Track A explainer")
    p.line("finished: 470 steps in 40 min")
    p.raw({"step": 470, "loss": 0.1})
    assert "Track A explainer: finished" in (tmp_path / "progress.txt").read_text()
    assert json.loads((tmp_path / "debug.log").read_text()) == {"step": 470, "loss": 0.1}


def test_track_b_holds_one_label_definition():
    trade_item = _item(True)
    touch = {**_item(True), "id": "touch-1", "setup": round3_data.PULLBACK}
    kept = round3_data.one_label({"train": [trade_item, touch], "panel": [touch]}, round3_data.TRADE_LABEL)
    assert [i["id"] for i in kept["train"]] == [trade_item["id"]] and kept["panel"] == []
    try:
        round3_data.one_label({"train": [touch]}, round3_data.TRADE_LABEL)
    except ValueError as exc:
        assert "one label definition" in str(exc)
    else:
        raise AssertionError("a set with no row of its label must be refused")


def test_paired_bootstrap_against_the_numeric_reader():
    ys = [True, False] * 10
    days = [f"d{i // 2}" for i in range(20)]
    good = [0.9 if y else 0.1 for y in ys]
    d = round3_metrics.paired(good, [0.5] * 20, ys, days)
    assert d["brier"]["diff"] < 0 and d["brier"]["diff_90"][1] < 0   # A better on every resample
    assert d["accuracy"]["diff"] == 0.5


def test_a_run_stops_after_two_checks_without_a_gain():
    from aiad.intelligence import round3_train
    ck = lambda step, brier: {"step": step, "panel": {"overall": {"model": {"brier": brier, "balanced_accuracy": 0.6}}}}  # noqa: E731
    assert round3_train.stalled([ck(50, 0.25), ck(100, 0.25), ck(200, 0.25)], 2)   # a tie is no gain
    assert not round3_train.stalled([ck(50, 0.3), ck(100, 0.25)], 2)
    assert not round3_train.stalled([ck(50, 0.3), ck(100, 0.31), ck(200, 0.29)], 2)
    assert round3_train.stalled([ck(50, 0.25), ck(100, 0.26), ck(200, 0.27)], 2)
    assert round3_train.CHECKPOINTS == (50, 100, 200, 350, 470)
