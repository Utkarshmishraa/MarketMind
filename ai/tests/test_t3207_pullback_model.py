"""T-3207: the numeric model beside the pullback read. Old code: no model, no model facts, no model record. The model file is the
one the bench wrote (core/backtest/tools/pullback_model_bench.py --export); its check rows carry the probabilities numpy gave,
which this plain-Python reader must reproduce. SIMULATED positions only; nothing here reaches an order, a gate or a size."""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import pytest

from aiad.intelligence import pullback, pullback_model as pm, pullback_store as store
from tests.test_pullback_read import BODY, api, conn, ctx  # noqa: F401  (fixtures)

MODEL = pm.load()


def facts(values=None, lane="stock", features=None):
    return {"lane": lane, "features": list(features or MODEL["features"]), "values": values or MODEL["checks"]["values"][1]}


def test_the_shipped_model_reproduces_the_bench_probabilities_exactly():
    assert MODEL and set(MODEL["targets"]) == {"held_day", "held_second"} and MODEL["lane"] == "stock"
    for target, expected in MODEL["checks"]["probabilities"].items():
        for values, p in zip(MODEL["checks"]["values"], expected):
            assert pm.probability(MODEL["targets"][target], values) == pytest.approx(p, abs=1e-9)
    assert None in MODEL["checks"]["values"][0]   # a missing value takes its own way, as in the bench


def test_a_read_is_labelled_model_with_a_measured_range():
    got = pm.read(facts())
    assert got["label"] == "MODEL" and got["provider"] == "numeric model"
    for target in ("held_day", "held_second"):
        band = pm.band_of(MODEL["targets"][target], got[target]["probability"])
        assert got[target]["range"] == [round(band["low"], 4), round(band["high"], 4)]
        assert 0 < got[target]["probability"] < 1 and got[target]["base_rate"] == round(MODEL["targets"][target]["base"], 4)
    assert pm.words(got).startswith("Numeric model, not AI:") and "time left" in pm.words(got)


@pytest.mark.parametrize("bad", [facts(lane="index"), facts(features=list(reversed(MODEL["features"]))), {**facts(), "values": [0.0] * 3}, None])
def test_facts_it_cannot_read_give_no_number(bad):
    assert pm.read(bad) is None


def test_no_model_file_gives_no_number(tmp_path):
    assert pm.load(str(tmp_path / "missing.json")) is None
    assert pm.read(facts(), model={}) is None


def test_the_context_takes_model_facts_and_the_language_model_never_sees_them():
    context = pullback.PullbackContext.model_validate(ctx(model_facts=facts()))
    assert "model_facts" not in pullback.evidence(context) and "values" not in json.dumps(pullback.evidence(context))
    with pytest.raises(ValueError):
        pullback.PullbackContext.model_validate(ctx(model_facts={**facts(), "lane": "crypto"}))


def test_the_route_stores_the_model_read_beside_the_ai_read_and_scores_it(api, tmp_path):  # noqa: F811
    client, auth = api
    body = {**BODY, "read_id": "read-model-1", "context": ctx(model_facts=facts())}
    first = client.post("/v1/pullback/reads", json=body, headers=auth).json()
    assert first["model_read"]["label"] == "MODEL" and first["model_record_line"] == "Model record: no record yet"
    for _ in range(100):
        rows = client.get("/v1/pullback/reads", params={"position_id": "p1"}, headers=auth).json()["reads"]
        if rows[0]["state"] != "PENDING":
            break
        time.sleep(0.05)
    assert rows[0]["model_read"] == first["model_read"]
    client.post("/v1/pullback/outcomes", json={"outcomes": [{"read_id": "read-model-1", "outcome": {
        "held_day": False, "held_next": False, "held_second": False}}]}, headers=auth)
    from aiad.storage.db import connect as open_store
    record = store.record(open_store(tmp_path / "aiad.sqlite3"))["model"]   # the store the api fixture writes
    p = first["model_read"]["held_day"]["probability"]
    assert record["held_day"] == {"n": 1, "said": round(p, 4), "held": 0.0, "brier": round(p * p, 4),
                                  "brier_base_rate": round(first["model_read"]["held_day"]["base_rate"] ** 2, 4)}


def test_a_read_without_model_facts_has_no_model_block(api):  # noqa: F811
    client, auth = api
    got = client.post("/v1/pullback/reads", json={**BODY, "read_id": "read-model-2"}, headers=auth).json()
    assert "model_read" not in got


def test_the_model_record_counts_every_scored_read_good_or_bad(conn):  # noqa: F811
    read = pm.read(facts())
    for k, held in enumerate((True, False, False)):
        store.create(conn, f"read-m{k}", {"position_id": "p1", "timeframe": "5m", "candle_at": "2026-11-09T05:45:00+00:00",
                                          "trigger_at": f"2026-11-09T06:0{k}:00+00:00", "facts": {"model_read": read}, "limit_seconds": 60},
                     datetime(2026, 11, 9, 6, tzinfo=UTC))
        store.set_outcome(conn, f"read-m{k}", {"held_day": held, "held_second": held}, datetime(2026, 11, 9, 12, tzinfo=UTC))
    rec = store.record(conn)
    assert rec["model"]["held_day"]["n"] == 3 and rec["model"]["held_day"]["held"] == round(1 / 3, 4)
    assert store.model_record_line(rec).startswith("Model record: said ")
