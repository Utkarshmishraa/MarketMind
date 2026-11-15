"""T-3655 (outside review 16 Nov 2026): round 3's report gains, from the existing results only, every reader's confusion
matrix, balanced accuracy, recalls, actual class rates, constant-prevalence Brier and Brier skill; Track B's exact sample
sizes and panel overlap; the locked reads per setup; Track C's unique opportunities against raw alerts; and where Track B's
label comes from. Old code: no round3_review module and the rounds view carried no review, so the AI page could show none of
it. SIMULATED rows, fixed dates, no clock."""
from __future__ import annotations

import json

from aiad.intelligence import alert_research, model_rounds, round3_metrics, round3_review

ROWS = [{"id": f"r{i}", "setup": "a" if i < 6 else "b", "date": f"2022-01-{1 + i % 4:02d}", "positive": i % 3 == 0,
         "numeric_p": 0.3 + 0.05 * i, "base_rate": 0.4} for i in range(12)]
MODEL = {r["id"]: (0.8 if i % 2 == 0 else 0.2) for i, r in enumerate(ROWS)}


def _facts_row(rid, day, hhmm, symbol, side, family, positive, setup=None):
    facts = {"setup": {"family": family, "side": side, "symbol": symbol}, "clock": {"alert_ist": hhmm}}
    content = f"x\n\nEvidence supplied by the host (the only source for numeric facts):\n{json.dumps(facts)}\n\nRules: y"
    return {"id": rid, "setup": setup or family, "date": day, "positive": positive, "messages": [{"role": "user", "content": content}]}


def test_review_rebuilds_the_matrix_and_skill_exactly():
    table = round3_metrics.table(ROWS, {"model": MODEL, **round3_metrics.fixed_readers(ROWS)})
    review = round3_review.table_review(table)
    o = review["overall"]
    assert (o["n"], o["holds"], o["fails"]) == (12, 4, 8)
    assert o["prevalence_brier"] == round(4 / 12 * 8 / 12, 4)
    ys = [r["positive"] for r in ROWS]
    for name, ps in (("tuned model", [MODEL[r["id"]] for r in ROWS]), ("numeric reader", [r["numeric_p"] for r in ROWS])):
        want = alert_research._card(ps, ys)
        got = o["readers"][name]
        assert got["confusion"] == want["confusion"]
        for k in ("balanced_accuracy", "hold_recall", "fail_recall", "prevalence_brier"):
            assert got[k] == want[k], (name, k)
        assert abs(got["skill"] - want["skill"]) < 0.001   # the table keeps the Brier to 4 decimals
    assert set(review) == {"overall", "a", "b"}
    assert review["a"]["holds"] + review["b"]["holds"] == 4


def test_track_c_counts_opportunities_not_raw_alerts():
    rows = [_facts_row("1", "2026-10-30", "09:30", "ABC", "CE", "BREAKOUT", True),
            _facts_row("2", "2026-10-30", "09:50", "ABC", "CE", "BREAKOUT", False),   # 20 min later: same opportunity
            _facts_row("3", "2026-10-30", "10:30", "ABC", "CE", "BREAKOUT", False),   # 60 min after the first: a new one
            _facts_row("4", "2026-10-30", "09:35", "ABC", "CE", "PULLBACK", False),   # another family: its own
            _facts_row("5", "2026-11-02", "09:30", "ABC", "CE", "BREAKOUT", True)]    # another session
    out = round3_review.track_c_counts(rows)
    assert (out["raw_alerts"], out["unique_opportunities"], out["duplicates"]) == (5, 4, 1)
    assert out["same_symbol_side_day"] == 3
    assert out["per_setup"]["BREAKOUT"] == {"raw_alerts": 4, "unique_opportunities": 3, "duplicates": 1, "same_symbol_side_day": 2,
                                            "target_first_share": round(2 / 3, 4)}
    assert list(out["per_regime"]) == ["not recorded"]
    assert round3_review.track_c_counts(rows, {"2026-10-30": "UP", "2026-11-02": "RANGE"})["per_regime"]["UP"]["raw_alerts"] == 4


def _jsonl(p, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_build_adds_the_review_to_the_folder_and_the_page_view(tmp_path):
    models, exp = tmp_path / "models", tmp_path / "eval" / "overnight"
    table = round3_metrics.table(ROWS, {"model": MODEL, **round3_metrics.fixed_readers(ROWS)})
    rename = {"model": "tuned model"}
    scorecard = {g: {rename.get(r, r): c for r, c in rs.items()} for g, rs in table.items()}
    rnd = {"schema": model_rounds.SCHEMA, "id": "round-3-classifier", "order": 4, "title": "Round 3 research classifier",
           "track": "classifier", "scorecard": scorecard}
    exp.mkdir(parents=True)
    (exp / "final_report.json").write_text(json.dumps({"schema": model_rounds.EXPERIMENT, "rounds": [rnd]}), encoding="utf-8")
    (exp / "final_report.md").write_text("# night\n", encoding="utf-8")
    (exp / "locked_test.json").write_text(json.dumps({"label": "x", "B-winner": {"name": "Track B locked 2024", "rows": 12,
                                                                                    "table": table}}), encoding="utf-8")
    _jsonl(models / "round3-data-B2" / "train.jsonl", [{"id": f"t{i}"} for i in range(5)])
    _jsonl(models / "round3-data-B2" / "panel.jsonl", [{"id": "p1"}, {"id": "p2"}])
    _jsonl(models / "round3-data-B2" / "audit.jsonl", [{"id": "a1"}, {"id": "a2"}, {"id": "a3"}])
    _jsonl(models / "panel-r3" / "panel.jsonl", [{"id": "p1", "source": "audit", "setup": "banknifty_st30"},
                                                 {"id": "p2", "source": "pool", "setup": "x"},
                                                 {"id": "p3", "source": "audit", "setup": "pullback20_touch"}])
    (models / "panel-r3" / "audit_ids.txt").write_text("a1 a2 a3 a4", encoding="utf-8")
    _jsonl(models / "round3-runs" / "locked-B" / "locked.jsonl", [{"id": "l1"}])
    _jsonl(models / "setup-lessons-r2" / "lessons.jsonl", [{"id": "x", "entry": {"premium_basis": "MODELLED", "fill_basis": "SLOT_PRICE"}}] * 3)
    _jsonl(models / "round3-data-C" / "panel.jsonl", [_facts_row("c1", "2026-10-30", "09:30", "ABC", "CE", "BREAKOUT", True),
                                                       _facts_row("c2", "2026-10-30", "09:40", "ABC", "CE", "BREAKOUT", True)])
    round3_review.build(exp, models)
    final = json.loads((exp / "final_report.json").read_text(encoding="utf-8"))
    rv = final["rounds"][0]["review"]
    assert rv["setups"]["overall"]["holds"] == 4
    s = rv["samples"]
    assert (s["train"], s["dev_panel"], s["practice_audit"], s["locked_2024"]) == (5, 2, 3, 1)
    assert (s["manifest_620"], s["panel_items_from_620_removed"], s["audit_left"], s["touches_left_out_of_audit"]) == (6, 2, 4, 1)
    assert s["shared_ids"] == {"panel_and_audit": 0, "train_and_audit": 0, "train_and_panel": 0}
    assert rv["label_source"]["all_modelled"] is True and "MODELLED premium" in rv["label_source"]["words"]
    assert "inherits the modelled option P&L" in rv["label_source"]["words"]
    lb = rv["locked"]["B-winner"]
    assert (lb["setups"]["overall"]["n"], lb["setups"]["overall"]["holds"]) == (12, 4)
    assert "tuned model" in lb["setups"]["a"]["readers"]
    assert rv["track_c"]["practice"]["unique_opportunities"] == 1 and rv["track_c"]["practice"]["duplicates"] == 1
    assert "Outside review figures" in (exp / "final_report.md").read_text(encoding="utf-8")
    view = model_rounds.view(tmp_path / "eval")
    assert view["rounds"][0]["review"]["samples"]["practice_audit"] == 3
    round3_review.build(exp, models)   # rerunnable: one review section in the plain-words report
    assert (exp / "final_report.md").read_text(encoding="utf-8").count("Outside review figures") == 1
