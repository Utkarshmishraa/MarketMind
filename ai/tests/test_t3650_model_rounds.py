"""T-3650 (owner 15 Nov 2026): the AI page's training rounds come from the round results folder through the ai service.
Old code had no rounds view and no /v1/model/rounds route: the page could not show a round's data, settings, time, scorecard
per setup against the base model, the numeric reader and FAILS every time, the hallucination count or the trend."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aiad.api import model_rounds_routes
from aiad.intelligence import model_rounds

CARD = {"items": 150, "table": {
    "overall": {"round2": {"n": 150, "accuracy": 0.5333, "accuracy_90": [0.466, 0.601], "brier": 0.249, "hallucinations": 0},
                "base": {"n": 150, "accuracy": 0.5133, "accuracy_90": [0.449, 0.58], "brier": 0.396, "hallucinations": 55},
                "numeric reader": {"n": 150, "accuracy": 0.5867, "accuracy_90": [0.52, 0.653], "brier": 0.231},
                "fails every time": {"n": 150, "accuracy": 0.5867, "accuracy_90": [0.525, 0.655], "brier": 0.413},
                "base rate": {"n": 150, "accuracy": 0.5867}},
    "banknifty_st30": {"round2": {"n": 30, "accuracy": 0.5, "accuracy_90": [0.3, 0.7], "brier": 0.25, "hallucinations": 0},
                       "base": {"n": 30, "accuracy": 0.4}, "numeric reader": {"n": 30, "accuracy": 0.6},
                       "fails every time": {"n": 30, "accuracy": 0.4}}}}


def _folder(tmp_path, *docs):
    for i, d in enumerate(docs):
        (tmp_path / f"r{i}.json").write_text(json.dumps(d), encoding="utf-8")
    return tmp_path


def test_round_two_reads_as_a_round_with_its_scorecard_and_hallucinations(tmp_path):
    view = model_rounds.view(_folder(tmp_path, model_rounds.from_r2(CARD)))
    r = view["rounds"][0]
    assert r["hallucinations"] == {"tuned model": 0, "base model": 55}
    overall = next(s for s in r["setups"] if s["setup"] == "overall")
    assert [x["reader"] for x in overall["readers"]] == list(model_rounds.READERS)   # base rate is not a page reader
    assert overall["readers"][0]["interval"] == [0.466, 0.601] and overall["words"] == "All setups"
    assert r["headline"]["beats_numeric_and_fails"] is False   # 53 % under 59 %: said in words by the server
    assert "does not beat" in r["headline"]["words"]


def test_trend_is_oldest_first_and_rounds_newest_first(tmp_path):
    old = {**model_rounds.from_r2(CARD), "id": "round-1", "order": 1}
    new = model_rounds.from_r2(CARD)
    view = model_rounds.view(_folder(tmp_path, new, old))
    assert [t["id"] for t in view["trend"]] == ["round-1", "round-2"]
    assert [r["id"] for r in view["rounds"]] == ["round-2", "round-1"]


def test_an_experiment_folder_final_report_carries_its_rounds(tmp_path):
    exp = tmp_path / "overnight_2026_11_15"
    exp.mkdir()
    (exp / "final_report.json").write_text(json.dumps({"schema": model_rounds.EXPERIMENT, "rounds": [
        {**model_rounds.from_r2(CARD), "id": "round-3-b", "order": 3}]}), encoding="utf-8")
    (exp / "manifest.json").write_text("{}", encoding="utf-8")   # the folder's other files are not rounds
    view = model_rounds.view(_folder(tmp_path, model_rounds.from_r2(CARD)))
    assert [t["id"] for t in view["trend"]] == ["round-2", "round-3-b"] and view["skipped"] == []


def test_bad_files_are_skipped_and_named(tmp_path):
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    (tmp_path / "half.json").write_text(json.dumps({"schema": model_rounds.SCHEMA, "id": "x"}), encoding="utf-8")
    (tmp_path / "other.json").write_text(json.dumps({"schema": "something else"}), encoding="utf-8")
    view = model_rounds.view(tmp_path)
    assert view["rounds"] == [] and len(view["skipped"]) == 2


def test_no_folder_is_said_not_failed():
    view = model_rounds.view(None)
    assert view["configured"] is False and view["rounds"] == []


def test_track_b_run_publishes_its_chosen_checkpoint_with_the_base_model():
    table = {"overall": {"model": {"n": 200, "accuracy": 0.6, "accuracy_90": [0.5, 0.7], "brier": 0.23, "balanced_accuracy": 0.58},
                         "numeric reader": {"n": 200, "accuracy": 0.55, "brier": 0.25},
                         "fails every time": {"n": 200, "accuracy": 0.52, "brier": 0.48}}}
    base = {"overall": {"model": {"n": 200, "accuracy": 0.51, "brier": 0.48}}}
    res = {"run": "run D", "settings": {"r": 16, "lr": 2e-4, "verdict_weight": 4, "hold_weight": 1}, "train_seconds": 2400,
           "data": {"rows": {"train": 1882}}, "checkpoints": [{"step": 0, "panel": base}, {"step": 200, "panel": table}]}
    doc = model_rounds.from_track_b(res, 200, None, base, "round-3-b-run-d", 3, "best of the night")
    assert model_rounds.valid(doc) and doc["minutes"] == 40
    assert doc["scorecard"]["overall"]["tuned model"]["accuracy"] == 0.6
    assert doc["scorecard"]["overall"]["base model"]["accuracy"] == 0.51
    assert model_rounds.headline(doc)["beats_numeric_and_fails"] is True


def test_track_a_round_counts_invented_figures_and_says_the_gate():
    ev = {"verdict": {"read": "FAILS", "works_probability_pct": 40}, "base_rate": {"ended_above_costs_pct": 40}}
    rows = [{"id": f"x{i}", "setup": "nifty_open_trials", "date": f"2022-01-0{i + 1}", "positive": i == 0, "verdict": "FAILS",
             "evidence": ev} for i in range(2)]
    ok = json.dumps({"verdict": "FAILS", "why": [{"text": "Trades of this setup ended above costs 40 % of the time.",
                                                   "cites": ["base_rate"]}], "unknown": []})
    answers = {"x0": ok, "x1": ok.replace('"FAILS"', '"WORKS"', 1)}
    total = {"outputs": 2, "verdict_kept": 0.5, "schema": 1.0, "unsupported_numbers": 1, "unsupported_entities": 2, "invalid_ids": 0}
    gate = {"total": total, "automated_pass": False}
    res = {"settings": {"r": 16, "lr": 1e-4, "epochs": 1}, "train_seconds": 2700, "data": {"rows": {"train": 1882}}}
    doc = model_rounds.from_track_a(rows, answers, gate, res, {"total": {**total, "unsupported_numbers": 30}}, "round-3-a", 3)
    assert doc["hallucinations"] == {"tuned model": 3, "base model": 32}
    assert doc["gate"]["passed"] is False and "verdict kept 50.0 %" in doc["gate"]["words"]
    tuned = doc["scorecard"]["overall"]["tuned model"]
    assert tuned["n"] == 2 and tuned["brier"] == round(((0.4 - 1) ** 2 + (0.6 - 0) ** 2) / 2, 4)   # a changed call flips its side


def test_route_serves_the_view_behind_the_client_guard(tmp_path):
    app = FastAPI()
    model_rounds_routes.register(app, client_guard=lambda: "web", folder=lambda: _folder(tmp_path, model_rounds.from_r2(CARD)))
    body = TestClient(app).get("/v1/model/rounds").json()
    assert body["schema"] == "mm.ai_rounds.v1" and body["rounds"][0]["id"] == "round-2"
