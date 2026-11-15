"""T-3623 (owner 15 Nov 2026): the test set's audit, the replay check against the base rate, the held-back split read once, and
the prompt / model registry with rollback. Old code: none of these existed. Mocked model answers, fixed clock."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from aiad.intelligence import pullback_audit, pullback_prompts, pullback_replay, pullback_testset
from aiad.storage.db import connect, migrate
from tests.test_t3623_prompt_versions import fake_runner

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "aiad.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_the_committed_test_set_passes_its_audit():
    report = pullback_audit.audit()
    assert report["passed"], report["leaks"][:5]
    assert {s: report["splits"][s]["n"] for s in pullback_testset.SPLITS} == {"train": 240, "validation": 160, "held_back": 120}
    assert report["chronological"] and not report["duplicate_events"] and not report["duplicate_ids"]
    assert all(report["splits"][s]["held"] + report["splits"][s]["not_held"] == report["splits"][s]["n"] for s in pullback_testset.SPLITS)


def test_the_audit_catches_a_leak_a_duplicate_and_a_split_out_of_order():
    rows = [dict(r) for r in pullback_testset.items("train")[:3]]
    rows[1] = {**rows[1], "underlying": rows[0]["underlying"], "date": rows[0]["date"]}
    rows[2] = {**rows[2], "features": {**rows[2]["features"], "held_next": 1.0}}
    rows.append({**pullback_testset.items("held_back")[0], "split": "train"})
    report = pullback_audit.audit(rows)
    assert not report["passed"] and report["duplicate_events"]
    assert any("named like an outcome" in x for x in report["leaks"]) and any("outside its split" in x for x in report["leaks"])


def test_metrics_with_holding_as_the_positive_class_and_an_uncalled_touch_as_failing():
    calls = [("HOLDING", 0.7), ("HOLDING", 0.7), ("FAILING", 0.3), (None, None)]
    m = pullback_replay.metrics(calls, [True, False, True, False])
    assert (m["coverage"], m["precision"], m["recall"], m["fpr"]) == (0.75, 0.5, 0.5, 1.0)
    assert m["accuracy_called"] == round(1 / 3, 4) and m["accuracy_all"] == 0.5
    assert m["brier"] == round((0.09 + 0.49 + 0.49) / 3, 4) and m["ece"] is not None


def test_bootstrap_resamples_whole_sessions_and_states_non_inferiority():
    held = [False, False, True, False] * 10
    days = [f"2022-01-{d:02d}" for d in range(1, 11) for _ in range(4)]
    majority = [("FAILING", 0.0)] * 40
    same = pullback_replay.bootstrap(majority, held, days, majority)
    assert same["vs_majority_90"] == [0.0, 0.0] and same["non_inferior"] is True
    worse = pullback_replay.bootstrap([("HOLDING", 0.9)] * 40, held, days, majority)
    assert worse["non_inferior"] is False


def test_the_deterministic_readers_against_the_base_rate():
    items = pullback_testset.items("validation")
    out = pullback_replay.compare(items, {}, pullback_replay.train_base_rate())
    assert set(out) == {"base rate", "majority class", "numeric verdict"}
    assert out["majority class"]["coverage"] == 1.0 and out["majority class"]["recall"] == 0.0
    assert out["base rate"]["accuracy_all"] == out["majority class"]["accuracy_all"]


def test_the_held_back_split_is_read_once(conn):
    run = fake_runner({"v1": "FAILING", "v2": "FAILING"})
    first = pullback_replay.held_back_once(conn, run=run, now=NOW)
    assert first["split"] == "held_back" and first["items"] == 120
    with pytest.raises(PermissionError, match="already read once"):
        pullback_replay.held_back_once(conn, run=run, now=NOW)
    assert pullback_prompts.current(conn) == "v1"   # the read promotes nothing


def test_registry_keeps_prompt_and_model_apart_and_rolls_back(conn):
    reg = pullback_prompts.registry(conn)
    assert reg["prompt"] == {"champion": "v1", "previous": None, "candidates": ["v2"]}
    assert reg["model"]["champion"]["tag"] == "qwen3:8b" and reg["model"]["candidate"] is None
    with pytest.raises(LookupError):
        pullback_prompts.rollback(conn, NOW)
    pullback_prompts.record_run(conn, "v2", {"testset": "x"}, pullback_prompts.PROMOTED, "beat v1", NOW)
    assert pullback_prompts.registry(conn)["prompt"]["previous"] == "v1"
    assert pullback_prompts.rollback(conn, NOW) == "v1" and pullback_prompts.current(conn) == "v1"
    assert [r["version"] for r in pullback_prompts.latest(conn)] == ["v2"]   # a rollback row is not a score
