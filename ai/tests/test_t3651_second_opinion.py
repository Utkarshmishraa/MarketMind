"""T-3651: the second opinion's small model (aiad.intelligence.second_opinion): UNKNOWN facts stay missing with a flag
(never 0), development span only (the holdout is never fitted or measured), walk-forward Brier and accuracy against the
base rate, a versioned artifact, and the service routes (capability, off-market retrain). SIMULATED facts, fixed times.
Fails on the code before T-3651 (no second_opinion module or routes)."""
from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from aiad.api import second_opinion_routes
from aiad.intelligence import second_opinion as so

TRAINED = datetime(2026, 11, 15, 13, 0, tzinfo=UTC)


def chain(pcr, oi_tilt=0.0):
    return {"status": "OK", "symbol": "NIFTY", "pcr": pcr, "pcr_change": 0.01, "ce_oi_change_pct": 1.0,
            "pe_oi_change_pct": 1.0 + oi_tilt, "atm_iv": 12.0, "atm_iv_change": "UNKNOWN", "max_pain_distance_pct": 0.2}


def facts(pcr=1.0, side="CE", news=None, similar=None, market=True):
    unknown = {"status": "UNKNOWN", "reason": "x"}
    return {"schema": so.FACTS_SCHEMA, "at": "2026-10-15T10:00:00+05:30", "session": "2026-10-15", "symbol": "SBIN",
            "side": side, "direction": 1 if side == "CE" else -1, "family": "BREAKOUT", "is_index": False,
            "market_chain": chain(pcr) if market else unknown, "own_chain": unknown, "news": news or unknown,
            "similar": similar or unknown}


def examples(sessions=20, per=30, seed=7, flip_from=None):
    """A SIMULATED set where a high PCR on a call (and a low one on a put) reaches the target more often."""
    rng = random.Random(seed)
    out, day = [], date(2026, 10, 1)
    for i in range(sessions):
        s = (day + timedelta(days=i)).isoformat()
        for _ in range(per):
            side = rng.choice(["CE", "PE"])
            pcr = rng.uniform(0.6, 1.4)
            tilt = (pcr - 1.0) * (1 if side == "CE" else -1)
            label = int(rng.random() < 0.4 + 0.5 * tilt)
            if flip_from and s >= flip_from:
                label = 1 - label
            out.append({"session": s, "at": f"{s}T10:00:00+05:30", "facts": facts(pcr, side), "label": label})
    return out


def test_unknown_facts_are_missing_with_a_flag_never_zero():
    f = so.features(facts(market=False))
    assert all(f[f"market_{k}"] is None for k in so.CHAIN_FIELDS) and f["market_unknown"] == 1.0
    assert f["news_supporting"] is None and f["news_unknown"] == 1.0 and f["similar_win"] is None
    known = so.features(facts(1.2, news={"status": "OK", "labels": ["SUPPORTING_CATALYST"]},
                              similar={"status": "OK", "win_pct": 40.0}))
    assert known["market_pcr_tilt"] == pytest.approx(0.2) and known["market_atm_iv_change"] is None   # "UNKNOWN" string
    assert known["news_supporting"] == 1.0 and known["news_conflicting"] == 0.0 and known["similar_win"] == 0.4
    put = so.features(facts(1.2, side="PE"))
    assert put["market_pcr_tilt"] == pytest.approx(-0.2) and put["side_call"] == 0.0   # signed by the alert's side


def test_development_span_only_and_measured_against_the_base_rate():
    model = so.train(examples(), trained_at=TRAINED)
    assert model["ready"] and model["words"] == "small data, measuring" and model["label"] == "MODEL"
    assert model["span"] == {"first": "2026-10-01", "last": "2026-10-15", "sessions": 15}
    assert model["holdout"]["first"] == "2026-10-16" and model["holdout"]["n"] == 150
    m = model["metrics"]
    assert m["folds"] == 5 and m["n_out_of_sample"] == 150 and m["brier_model"] < m["brier_base_rate"]
    assert m["accuracy_model"] is not None and m["accuracy_base_rate"] is not None
    # review C F-4: 5 out-of-sample sessions are too few to claim skill, whatever the Brier says
    assert model["beats_base"] is False and model["skill"]["state"] == so.NOT_ENOUGH and model["skill"]["sessions"] == 5
    assert model["version"].startswith("so-20261115-")
    flipped = so.train(examples(flip_from="2026-10-16"), trained_at=TRAINED)   # change only the holdout's labels
    assert flipped["coef"] == model["coef"] and flipped["metrics"] == model["metrics"]   # never read


def test_a_real_signal_over_enough_sessions_beats_the_base_rate():
    model = so.train(examples(sessions=60, per=30), trained_at=TRAINED)
    assert model["metrics"]["folds"] >= so.MIN_SKILL_SESSIONS
    assert model["skill"]["state"] == so.BEATS and model["skill"]["lower"] > 0 and model["beats_base"] is True
    assert so.score(facts(1.3), model)["beats_base"] is True


def no_signal_falling(sessions=60, per=30, seed=3):
    """No feature carries information; the hit rate falls from 0.55 to 0.25 across the sessions (review C F-4)."""
    rng = random.Random(seed)
    out, day = [], date(2026, 8, 1)
    for i in range(sessions):
        s = (day + timedelta(days=i)).isoformat()
        rate = 0.55 - 0.30 * i / (sessions - 1)
        for _ in range(per):
            side = rng.choice(["CE", "PE"])
            out.append({"session": s, "at": f"{s}T10:00:00+05:30", "facts": facts(rng.uniform(0.6, 1.4), side),
                        "label": int(rng.random() < rate)})
    return out


def test_no_signal_and_a_falling_hit_rate_never_beats_the_base_rate():
    """Fails on the old code: each fold's calibration learnt the falling rate from LATER folds, which the base rate was
    not allowed, so a model with no signal 'beat' it."""
    model = so.train(no_signal_falling(), trained_at=TRAINED)
    assert model["ready"] and model["beats_base"] is False and model["skill"]["state"] == so.NO_SKILL


def only_similar(sessions=60, per=30, seed=5):
    """The only signal is the similar-alert win share, and it is exactly calibrated (workstream C, 17 Nov 2026)."""
    rng = random.Random(seed)
    out, day = [], date(2026, 8, 1)
    for i in range(sessions):
        s = (day + timedelta(days=i)).isoformat()
        for _ in range(per):
            win = rng.choice([15.0, 30.0, 45.0, 60.0, 75.0])
            out.append({"session": s, "at": f"{s}T10:00:00+05:30",
                        "facts": facts(rng.uniform(0.6, 1.4), rng.choice(["CE", "PE"]), similar={"status": "OK", "win_pct": win}),
                        "label": int(rng.random() < win / 100)})
    return out


def test_a_model_that_only_repeats_the_similar_win_share_does_not_count_as_skilled():
    """Workstream C: the model beats the base rate here, but only by re-learning the similar-alert win share, so it must
    not be shown as skilled. Fails on the old code (skill judged against the base rate alone: BEATS)."""
    model = so.train(only_similar(), trained_at=TRAINED)
    assert model["skill"]["lower"] > 0                         # it does beat the base rate
    assert model["skill"]["vs_simple"]["lower"] <= 0 and model["skill"]["state"] == so.NO_SKILL
    assert model["beats_base"] is False and "similar-alert win share" in model["skill"]["words"]
    assert model["metrics"]["brier_simple_reader"] < model["metrics"]["brier_base_rate"]


def test_the_simple_reader_is_the_win_share_known_before_else_the_base_rate():
    assert so.simple_reader(facts(similar={"status": "OK", "win_pct": 40.0}), 0.3) == pytest.approx(0.4)
    assert so.simple_reader(facts(), 0.3) == 0.3


def test_an_example_with_a_fact_dated_after_its_alert_is_never_trained_on():
    """Workstream A7 (review C, 17 Nov 2026): fails on the old code, which trained on every example given."""
    rows = examples()
    late = {**rows[0], "facts": {**rows[0]["facts"], "news": {"status": "OK", "labels": [], "as_of": "2026-12-01"}}}
    no_time = {**rows[1], "at": "2026-10-01T10:00:00"}
    kept, refused = so.known_before([late, no_time, rows[2]])
    assert kept == [rows[2]] and refused == 2
    model = so.train([late, no_time, *rows[2:]], trained_at=TRAINED)
    assert model["refused_future_facts"] == 2 and model["n"] + model["holdout"]["n"] == len(rows) - 2


def test_a_model_without_the_skill_block_never_counts_as_skilled():
    old = {"ready": True, "beats_base": True, "metrics": {"folds": 5}}
    assert so.skilled(old) is False and so.skilled(None) is False
    assert so.skilled({"beats_base": True, "skill": {"state": so.BEATS}}) is True


def test_score_reads_and_a_model_not_ready_gives_no_probability():
    model = so.train(examples(), trained_at=TRAINED)
    up, down = so.score(facts(1.35), model), so.score(facts(0.65), model)
    assert up["probability"] > model["base_rate"] > down["probability"]
    assert up["n"] == model["n"] and up["span"] == model["span"] and up["beats_base"] is False   # not enough sessions
    small = so.train(examples(sessions=2, per=5), trained_at=TRAINED)
    assert small["ready"] is False and "too few" in small["reason"]
    assert so.score(facts(), small)["probability"] is None
    assert so.score(facts(), None)["probability"] is None
    assert so.score({"schema": "other"}, model)["probability"] is None


def test_versioned_artifact_and_active_pointer(tmp_path):
    model = so.train(examples(), trained_at=TRAINED)
    path = so.save(model, tmp_path)
    assert path.name == f"{model['version']}.json"
    assert so.load(tmp_path, shipped=tmp_path / "none.json")["version"] == model["version"]
    other = so.train(examples(seed=9), trained_at=TRAINED + timedelta(days=7))
    so.save(other, tmp_path)
    assert (tmp_path / path.name).exists()                         # every version kept
    assert so.load(tmp_path, shipped=tmp_path / "none.json")["version"] == other["version"]


def test_the_shipped_model_is_labelled_and_reads():
    shipped = so.load(None)
    assert shipped and shipped["words"] == "small data, measuring" and shipped["n"] > 0 and shipped["span"]["first"]
    assert so.score(facts(1.1), shipped)["probability"] is not None


def test_routes_need_the_capability_and_retrain_off_market_only(tmp_path):
    app, granted = FastAPI(), {"mia": {"market/second_opinion"}}

    def require(client, cap):
        if cap not in granted.get(client, set()):
            raise HTTPException(status_code=403, detail="no")
    second_opinion_routes.register(app, client_guard=lambda: "mia", require_capability=require, state_dir=lambda: tmp_path)
    web = TestClient(app)
    body = {"examples": examples()}
    assert web.post("/v1/second_opinion/train", json=body).status_code == 409   # off_market not stated
    got = web.post("/v1/second_opinion/train", json={**body, "off_market": True}).json()
    assert got["activated"] and json.loads((tmp_path / "active.json").read_text())["version"] == got["version"]
    scored = web.post("/v1/second_opinion/score", json={"facts": facts(1.3)}).json()
    assert scored["probability"] is not None and scored["version"] == got["version"]
    granted["mia"] = set()
    assert web.post("/v1/second_opinion/score", json={"facts": facts()}).status_code == 403
