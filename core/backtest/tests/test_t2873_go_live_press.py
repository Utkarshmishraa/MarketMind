"""T-2873 (owner decision 6 Nov 2026): the owner go-live button. Before, owner_go_live was read only and the only way to
turn it ON was the ``certify approve`` command line; there was no press, no refusal for an uncertified family through a
button and no audit row per press. Now ``go_live.press`` refuses an uncertified family, approves a CERTIFIED one with
the audit row as its approval reference, lets a withdraw win after an approve, and records every press (refused ones
too). The route answers 403 to anyone who is not the owner. SIMULATED rows in a temporary gate store; fixed clock."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from backtest.core import gate_store, go_live

FAM, SIDE, LAYER, VERSION = "STAGED_BREAKOUT", "CE", "REAL_OPTION|minute", "v1"
PARTS = {"code": "c1", "settings": "s1", "cost_model": "k1"}
T0 = datetime(2026, 11, 1, 4, 0, tzinfo=timezone.utc)


def _store(tmp_path, verdict="CERTIFIED"):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    store.record_certification({"family": FAM, "side": SIDE, "market_regime": "ALL", "layer": LAYER,
                                "config_version": VERSION, "verdict": verdict, "evaluated_at": "2026-10-30T10:00:00",
                                "dev": {"n": 40}, "holdout": {"sessions_range": ["2026-08-01", "2026-08-31"]}})
    return store


def _press(store, action, tmp_path, now=T0):
    return go_live.press(store, [LAYER, LAYER], FAM, SIDE, action, "owner on this PC", VERSION,
                         tmp_path / "certifications.jsonl", now=now, now_parts=PARTS)


def test_an_uncertified_family_is_refused_and_the_press_recorded(tmp_path):
    store = _store(tmp_path, verdict="REJECTED")
    with pytest.raises(go_live.Refused, match="Not certified yet: needs a passing backtest certificate"):
        _press(store, "APPROVE", tmp_path)
    [row] = store.go_live_presses()
    assert row["outcome"] == "REFUSED" and row["action"] == "APPROVE" and row["certificate_id"] is None
    assert store.certification(FAM, SIDE, "ALL", LAYER, VERSION)["approval_ref"] is None


def test_a_certified_family_goes_live_with_the_audit_row_as_its_approval_reference(tmp_path):
    store = _store(tmp_path)
    got = _press(store, "APPROVE", tmp_path)
    assert got["owner_go_live"]["switch"] == "ON"
    press = got["press"]
    assert press["who"] == "owner on this PC" and press["at"] == T0.isoformat() and press["family"] == FAM
    assert press["certificate_id"] == f"{LAYER}@{VERSION}@2026-10-30T10:00:00" and press["action"] == "APPROVE"
    cert = store.certification(FAM, SIDE, "ALL", LAYER, VERSION)
    assert cert["approval_ref"] == press["reference"] and f"#{press['id']}" in cert["approval_ref"]
    ledger = [json.loads(line) for line in (tmp_path / "certifications.jsonl").read_text().splitlines()]
    assert [r["event"] for r in ledger] == ["OWNER_APPROVAL"] and ledger[0]["approval_ref"] == press["reference"]
    with pytest.raises(go_live.Refused, match="Already live"):
        _press(store, "APPROVE", tmp_path)


def test_withdraw_wins_after_approve_and_a_new_press_resumes(tmp_path):
    store = _store(tmp_path)
    _press(store, "APPROVE", tmp_path)
    off = _press(store, "WITHDRAW", tmp_path)
    assert off["owner_go_live"]["switch"] == "OFF" and off["owner_go_live"]["owner_hold"] == "WITHDRAWN"
    action = store.latest_approval_action(FAM, SIDE, "ALL", LAYER)
    assert action["action"] == "WITHDRAW" and off["press"]["reference"] in action["reason"]
    with pytest.raises(go_live.Refused, match="Not live"):
        _press(store, "WITHDRAW", tmp_path)
    on = _press(store, "APPROVE", tmp_path)
    assert on["owner_go_live"]["switch"] == "ON"
    assert store.latest_approval_action(FAM, SIDE, "ALL", LAYER)["action"] == "RESUME"
    assert [(r["action"], r["outcome"]) for r in reversed(store.go_live_presses())] == [
        ("APPROVE", "ACCEPTED"), ("WITHDRAW", "ACCEPTED"), ("WITHDRAW", "REFUSED"), ("APPROVE", "ACCEPTED")]


def test_the_press_record_is_append_only(tmp_path):
    store = _store(tmp_path)
    _press(store, "APPROVE", tmp_path)
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        with store.connect() as conn:
            conn.execute("UPDATE go_live_presses SET who = 'someone else'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        with store.connect() as conn:
            conn.execute("DELETE FROM go_live_presses")
    with pytest.raises(go_live.Refused, match="action must be"):
        _press(store, "PLACE_ORDER", tmp_path)


def _client(monkeypatch, calls):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import backtest_summary as bs
    monkeypatch.setattr(bs, "go_live_press", lambda *a: calls.append(a) or {"owner_go_live": {"switch": "ON"}})
    app = FastAPI()
    app.include_router(bs.build_router())
    return TestClient(app)


def test_the_route_refuses_anyone_but_the_owner_and_needs_a_confirm(monkeypatch):
    from shared.observability.service_token import LOOPBACK_WRITE_HEADER
    calls = []
    client = _client(monkeypatch, calls)
    client.headers.pop(LOOPBACK_WRITE_HEADER)   # the test client sends the owner marker by default (T-1768)
    url = f"/api/ideas/backtest/go-live/{FAM}/{SIDE}"
    viewer = client.post(url, json={"action": "APPROVE", "confirm": True})
    assert viewer.status_code == 403 and calls == []
    owner = {LOOPBACK_WRITE_HEADER: "1"}
    assert client.post(url, json={"action": "APPROVE"}, headers=owner).status_code == 400 and calls == []
    ok = client.post(url, json={"action": "APPROVE", "confirm": True}, headers=owner)
    assert ok.status_code == 200 and calls == [(FAM, SIDE, "APPROVE", "owner on this PC")]


def test_the_route_answers_a_refusal_with_its_plain_reason(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import backtest_summary as bs
    from shared.observability.service_token import LOOPBACK_WRITE_HEADER

    def refuse(*_a):
        raise go_live.Refused(go_live.NOT_CERTIFIED)
    monkeypatch.setattr(bs, "go_live_press", refuse)
    app = FastAPI()
    app.include_router(bs.build_router())
    got = TestClient(app).post(f"/api/ideas/backtest/go-live/{FAM}/{SIDE}", json={"action": "APPROVE", "confirm": True},
                               headers={LOOPBACK_WRITE_HEADER: "1"})
    assert got.status_code == 409 and got.json()["detail"] == go_live.NOT_CERTIFIED


def test_the_press_list_reads_the_cache_read_only_and_states_a_missing_one(tmp_path, monkeypatch):
    from ideas import backtest_summary as bs
    store = _store(tmp_path)
    _press(store, "APPROVE", tmp_path)
    monkeypatch.setattr(bs, "_open_store", lambda: (gate_store.GateStore(store.path, read_only=True), VERSION))
    got = bs.go_live_presses()
    assert got["state"] == "OK" and [r["action"] for r in got["presses"]] == ["APPROVE"]
    monkeypatch.setattr(bs, "_open_store", lambda: (None, "no backtest cache"))
    assert bs.go_live_presses() == {"state": "UNAVAILABLE", "reason": "no backtest cache", "presses": []}
