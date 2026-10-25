"""T-225 Batch 3: the backtest gate ENFORCE path used by the committed live config.

The committed config is fail-closed: non-eligible entries are held, eligible evidence may be released, and index
plans remain information-only. Separate tests keep the legacy annotate mode covered as an explicit config choice.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network, Telegram
forwarding stays off and nothing places orders.
"""
import copy
import dataclasses
import json
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import backtest_gate, risk_gate
from orchestrator.ideas.policy import apply_notification_budget, apply_staged_budget, silence_duplicate_options
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.staged import simulate_staged, staged_defaults
from orchestrator.tests.test_backtest_gate import (BT, GATE, LAYER, PROMOTING_RISK, RISK,  # noqa: F401
                                                   daily, gate_root, idea, live_store, published_families)
from orchestrator.tests.test_ideas_engine import PARAMS
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_staged_alerts import CONTRACTS, PREV, minute_bars
from replay_lab.backtest import gate_store

MIA = Path(__file__).resolve().parents[2]


def scenario_ideas(i, held_stop: bool = True):
    """An eligible option idea, an UNPROVEN (always HOLD) option idea with a stop, and an equity idea."""
    good = idea("INTRADAY_BREAKDOWN", "PE", idea_id=f"good{i}")
    bad = idea("STAGED_BREAKDOWN", "PE", idea_id=f"bad{i}")
    if held_stop:
        bad.emit("STOP_HIT", datetime(2026, 10, 1, 11, 30, tzinfo=IST), 42.0, return_pct=-17.65)
    return [good, bad]


def set_mode(monkeypatch, mode: str, **over):
    """Patch risk.yaml as every reader sees it (risk_gate.load_config is looked up at call time everywhere). Based on
    PROMOTING_RISK: OPTION decides on the real-option layer, since a MODELLED layer can only hold (T-497)."""
    risk = copy.deepcopy(PROMOTING_RISK)
    risk["backtest_gate"].update(mode=mode, **over)
    monkeypatch.setattr(risk_gate, "load_config", lambda *_a, **_k: (risk, "test"))
    return risk


def rows(path: Path, table: str, drop: tuple[str, ...] = ()) -> list[dict]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        out = [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
    finally:
        conn.close()
    for row in out:
        for key in drop:
            row.pop(key, None)
    return out


def without_gate(text: str) -> dict:
    body = json.loads(text)
    body.pop("backtest_gate", None)
    return body


# ── committed enforcement and explicit annotate mode ─────────────────────────────────────────────────────────

def test_committed_config_is_enforce_negative_and_keeps_the_enforce_settings_ready():
    """T-1357 (owner, 22 Oct 2026; replaces the T-775 shadow of 15 Oct for negative families only): enforce_negative
    holds, approvable with a written reason; the index plan and the pipeline release gate stay as in shadow."""
    from orchestrator.tests.test_backtest_gate import RISK
    gate = RISK["backtest_gate"]
    assert gate["mode"] == "enforce_negative" and gate["allow_override"] is True and gate["index_plan"] == "info_only"
    assert backtest_gate.enforce_mode() is True
    assert backtest_gate.index_plan_policy() is None          # info_only exists only in enforce
    assert backtest_gate.pipeline_release_gate() is None     # the release gate exists only in enforce


def test_gate_config_version_is_unchanged_by_routing_policy(tmp_path):
    """Routing policy never changes the evidence version; a threshold still does.
    T-751 deliberately invalidates the old config-only fingerprint when code changes."""
    import yaml
    from hashlib import sha256
    folder = gate_store.CONFIG_DIR

    def batch2_version(block):
        digest = sha256()
        from orchestrator.ideas.params import ROUTING_ONLY_BLOCKS, UNVERSIONED_BLOCKS, versioned_bytes
        for name in ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml"):
            digest.update(f"{name}\n".encode())
            raw = (folder / name).read_bytes()
            # T-229: the ideas.yaml monitoring: block is left out, so the hash equals the pre-T-229 file's
            # T-1353 / T-1354: the routing-only direction_arbiter / intraday_regime blocks are left out as well
            digest.update(versioned_bytes(raw, UNVERSIONED_BLOCKS + ROUTING_ONLY_BLOCKS) if name == "ideas.yaml" else raw)
        backtest = yaml.safe_load((folder / "backtest.yaml").read_bytes())
        digest.update(json.dumps({"risk.backtest_gate": block, "backtest.engine": backtest.get("engine"),
                                  "backtest.gate_cache": backtest.get("gate_cache")}, sort_keys=True).encode())
        digest.update(b"\nimplementation:" + gate_store.implementation_version().encode())
        return digest.hexdigest()[:12]

    block = {k: v for k, v in RISK["backtest_gate"].items() if k != "index_plan"}   # the file, not the resolved gate
    block["mode"] = "shadow"   # routing-only change: enforce hashes like the previously committed annotate mode
    block["allow_override"] = False   # routing-only too (T-1357 set it true for the enforce_negative holds)
    assert gate_store.gate_config_version() == batch2_version(block)
    for name in ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml", "backtest.yaml"):
        (tmp_path / name).write_bytes((folder / name).read_bytes())
    base = gate_store.gate_config_version()

    def version_with(**over):
        risk = yaml.safe_load((folder / "risk.yaml").read_bytes())
        risk["backtest_gate"].update(over)
        (tmp_path / "risk.yaml").write_text(yaml.safe_dump(risk), encoding="utf-8")
        return gate_store.gate_config_version(tmp_path)

    assert version_with() == base
    assert version_with(mode="enforce", allow_override=True, index_plan="something") == base
    assert version_with(mode="enforce_negative", allow_override=False) == base == version_with(mode="shadow")   # T-1357
    assert version_with(min_trades=31) != base


def test_explicit_shadow_rows_equal_mode_off_byte_for_byte(tmp_path, gate_root, monkeypatch):
    """Committed shadow config vs mode off over eligible, held (UNPROVEN) and lifecycle events across two passes:
    every inbox and event row is identical except the stored verdict; every item stays PENDING_APPROVAL."""
    def run(name: str, patch_off: bool):
        if patch_off:          # the shadow run goes first and reads gate_root's PROMOTING_RISK (shadow)
            set_mode(monkeypatch, "off")
        else:
            set_mode(monkeypatch, "shadow")
        store = live_store(tmp_path / f"{name}.sqlite3")
        first = scenario_ideas(1, held_stop=False)
        store.save_ideas(first)
        later = scenario_ideas(1, held_stop=True)             # second pass: the held idea's stop arrives
        store.save_ideas(later)
        return store
    shadow = run("shadow", False)
    off = run("off", True)
    drop = ("received_at",)
    a, b = rows(tmp_path / "off.sqlite3", "notification_inbox", drop), rows(tmp_path / "shadow.sqlite3",
                                                                            "notification_inbox", drop)
    assert len(a) == len(b) == 3
    for x, y in zip(a, b):
        assert {k: v for k, v in x.items() if k != "payload_json"} == {k: v for k, v in y.items() if k != "payload_json"}
        assert json.loads(x["payload_json"]) == without_gate(y["payload_json"])
        assert x["status"] == y["status"] == "PENDING_APPROVAL"
    ea, eb = rows(tmp_path / "off.sqlite3", "idea_events"), rows(tmp_path / "shadow.sqlite3", "idea_events")
    assert [{k: v for k, v in r.items() if k not in ("detail_json", "detected_at")} for r in ea] == \
           [{k: v for k, v in r.items() if k not in ("detail_json", "detected_at")} for r in eb]
    for x, y in zip(ea, eb):
        assert json.loads(x["detail_json"]) == without_gate(y["detail_json"])
        assert "backtest_hold" not in y["detail_json"]
    verdicts = [json.loads(r["payload_json"]).get("backtest_gate") for r in rows(tmp_path / "shadow.sqlite3",
                                                                                 "notification_inbox")]
    assert {v["verdict"] for v in verdicts if v} == {"ELIGIBLE", "HOLD"}
    assert {v["routing"] for v in verdicts if v} == {"UNCHANGED"}
    assert shadow.inbox.counts() == off.inbox.counts() == {"PENDING_APPROVAL": 3}


def test_shadow_budget_and_silencing_ignore_the_gate():
    """The policy functions with no held set behave exactly as before (same notify / silenced events)."""
    def build():
        out = scenario_ideas(1) + scenario_ideas(2)
        return out
    plain, explicit = build(), build()
    apply_notification_budget(plain, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}})
    apply_notification_budget(explicit, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}}, None)
    assert [i.notify for i in plain] == [i.notify for i in explicit] == [True, False, False, False]
    silence_duplicate_options(plain)
    silence_duplicate_options(explicit, set())
    assert [sorted(i.silent_events) for i in plain] == [sorted(i.silent_events) for i in explicit]


def test_explicit_shadow_release_gates_unchanged(tmp_path, monkeypatch):
    set_mode(monkeypatch, "shadow")
    from orchestrator.release import release_status
    from orchestrator.storage import Repository
    repo = Repository(tmp_path / "t.db")
    repo.initialize()
    result = release_status(make_settings(tmp_path / "t.db"), repo)
    assert [g["code"] for g in result["gates"]] == ["STRATEGY_VALIDATION_REPORT_MISSING", "LIVE_PROVIDER_AGREEMENT",
                                                    "COMPLETE_APPROVED_PLAN", "IMMUTABLE_TRIGGER_CANDLES",
                                                    "EXCHANGE_CALENDAR"]


def plan_service(store):
    from orchestrator.ideas import service as service_module
    svc = service_module.IdeasService.__new__(service_module.IdeasService)
    svc.store = store
    return svc


@pytest.fixture
def stub_plan(monkeypatch):
    from orchestrator.ideas import service as service_module
    plan = {"symbol": "NIFTY", "upside": [22807, 22853, 22941], "bearish_below": 22659.8, "SIMULATED": True}
    monkeypatch.setattr(service_module, "index_levels", lambda *_a, **_k: dict(plan))
    monkeypatch.setattr(service_module, "render_index_levels", lambda *_a, **_k: "SIMULATED NIFTY levels")
    opening = [Bar(datetime(2026, 10, 1, 9, 15, tzinfo=IST) + timedelta(minutes=m), 1, 1, 1, 1, 0) for m in range(15)]
    return plan, opening


def test_shadow_index_plan_is_pending_exactly_as_before(tmp_path, stub_plan, monkeypatch):
    import asyncio
    plan, opening = stub_plan
    set_mode(monkeypatch, "shadow")
    store = live_store(tmp_path / "live.sqlite3")
    for _ in range(2):   # idempotent re-accept every pass
        asyncio.run(plan_service(store)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))
    item = store.inbox.get("INDEX_PLAN:NIFTY:2026-10-01")
    assert item["status"] == "PENDING_APPROVAL" and item["title"] == "INTRADAY LEVELS · NIFTY"
    assert item["payload"] == {**plan, "session": "2026-10-01"}


def test_shadow_index_plan_recomputed_differently_later_never_fails_the_pass(tmp_path, stub_plan, monkeypatch):
    """Live 23 Oct 13:27-14:10: after a restart the recomputed plan differed (ATR, opening bars from history), the inbox
    rejected the same id with different content and that ValueError ended every fast pass. The 09:30 card stays."""
    import asyncio
    from orchestrator.ideas import service as service_module
    plan, opening = stub_plan
    set_mode(monkeypatch, "shadow")
    store = live_store(tmp_path / "live.sqlite3")
    asyncio.run(plan_service(store)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))
    monkeypatch.setattr(service_module, "index_levels", lambda *_a, **_k: {**plan, "bearish_below": 22700.2})
    asyncio.run(plan_service(store)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))  # old: ValueError
    assert store.inbox.get("INDEX_PLAN:NIFTY:2026-10-01")["payload"]["bearish_below"] == 22659.8


# ── Part 2: mode enforce (patched config, tests only) ─────────────────────────────────────────────────────────

def test_enforce_holds_a_hold_verdict_and_releases_an_eligible_one(tmp_path, gate_root, monkeypatch):
    set_mode(monkeypatch, "enforce")
    store = live_store(tmp_path / "live.sqlite3")
    created = {c["payload"]["idea_id"] + ":" + c["payload"]["event_type"]: c for c in store.save_ideas(scenario_ideas(1))}
    good, held, stop = created["good1:NEW_IDEA"], created["bad1:NEW_IDEA"], created["bad1:STOP_HIT"]
    assert good["status"] == "PENDING_APPROVAL" and good["payload"]["backtest_gate"]["routing"] == "RELEASED"
    assert held["status"] == "HELD_BACKTEST" and held["payload"]["backtest_gate"]["routing"] == "HELD_BACKTEST"
    assert held["payload"]["backtest_hold"]["code"] == "UNPROVEN_FAMILY"
    assert stop["status"] == "HELD_BACKTEST"                                   # lifecycle of a held idea is held
    assert stop["payload"]["backtest_hold"]["held_by_event_id"] == held["event_id"]
    assert store.inbox.counts() == {"PENDING_APPROVAL": 1, "HELD_BACKTEST": 2}
    assert store.inbox.pending_by_segment() == {"STOCK": 0, "FNO": 1}
    assert [i["event_id"] for i in store.inbox.items("PENDING_APPROVAL")] == [good["event_id"]]
    events = {e["type"]: e["detail"] for e in [i for i in store.ideas() if i["idea_id"] == "bad1"][0]["events"]}
    assert events["NEW_IDEA"]["backtest_hold"]["code"] == "UNPROVEN_FAMILY"


def test_enforce_later_events_follow_the_stored_routing(tmp_path, gate_root, monkeypatch):
    """A held entry keeps the idea held on later passes; an entry saved PENDING (e.g. in shadow, before the switch)
    keeps sending its lifecycle events for approval: the user always gets the stop of a trade they were offered."""
    store = live_store(tmp_path / "live.sqlite3")
    set_mode(monkeypatch, "shadow")
    store.save_ideas(scenario_ideas(1, held_stop=False))           # explicit shadow: both entries PENDING
    set_mode(monkeypatch, "enforce")
    store.save_ideas(scenario_ideas(1, held_stop=True))            # enforce: the stop of the (shadow-offered) idea
    stop = [i for i in store.inbox.items() if i["payload"]["event_type"] == "STOP_HIT"][0]
    assert stop["status"] == "PENDING_APPROVAL"
    other = live_store(tmp_path / "other.sqlite3")
    other.save_ideas(scenario_ideas(2, held_stop=False))           # enforce from the start: entry held
    other.save_ideas(scenario_ideas(2, held_stop=True))
    stop = [i for i in other.inbox.items() if i["payload"]["event_type"] == "STOP_HIT"][0]
    assert stop["status"] == "HELD_BACKTEST"


def test_enforce_fails_closed_without_a_verdict(tmp_path, gate_root, monkeypatch):
    set_mode(monkeypatch, "enforce")
    store = live_store(tmp_path / "live.sqlite3")
    monkeypatch.setattr(store, "_backtest_verdicts", lambda ideas: {})
    created = store.save_ideas([idea()])                           # would be ELIGIBLE with a verdict
    assert created[0]["status"] == "HELD_BACKTEST"
    assert created[0]["payload"]["backtest_gate"]["code"] == "EVALUATION_ERROR"


def test_enforce_approve_is_refused_and_override_is_a_config_key(tmp_path, gate_root, monkeypatch):
    from orchestrator.tests.test_t1775_essential_unavailable import essentials_verified
    essentials_verified(monkeypatch)   # T-1775: this test isolates the backtest gate; the essentials are verified
    # T-229: these fixtures are dated in the past; pin the lapse clock inside their session so the queue rules
    # (which would otherwise lapse them) do not change what this test checks.
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "enforce", allow_override=False)   # the enforce path as built (T-1357 set the file true)
    store = live_store(tmp_path / "live.sqlite3")
    held = [c for c in store.save_ideas(scenario_ideas(1, held_stop=False)) if c["status"] == "HELD_BACKTEST"][0]
    settings = make_settings(tmp_path / "live.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        listed = client.get("/api/orchestrator/inbox?status=HELD_BACKTEST").json()
        assert [i["event_id"] for i in listed["items"]] == [held["event_id"]]
        assert listed["pending_by_segment"]["FNO"] == 1
        refused = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve",
                              json={"override_reason": "SIMULATED reason long enough"})
        assert refused.status_code == 409 and "allow_override is false" in refused.json()["detail"]
        assert client.post(f"/api/orchestrator/inbox/{held['event_id']}/reject", json={}).status_code == 409
        set_mode(monkeypatch, "enforce", allow_override=True)
        short = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve", json={"override_reason": "x"})
        assert short.status_code == 409 and "override reason" in short.json()["detail"]
        ok = client.post(f"/api/orchestrator/inbox/{held['event_id']}/approve",
                         json={"override_reason": "SIMULATED: user accepts the unproven family"})
        assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"
        assert "OVERRIDE of" in ok.json()["decision_note"]   # the risk gate may prepend its own BLOCK override
        assert "forward_status" not in ok.json()   # T-1183: no forwarder


def test_enforce_budget_skips_held_ideas(tmp_path, gate_root, monkeypatch):
    """Point in time: the held idea (earlier) takes no slot, so the later eligible one is notified."""
    set_mode(monkeypatch, "enforce")
    store = live_store(tmp_path / "live.sqlite3")
    bad = idea("STAGED_BREAKDOWN", "PE", idea_id="bad1")
    good = idea("INTRADAY_BREAKDOWN", "PE", idea_id="good1", symbol="X")
    good.entry_at = bad.entry_at + timedelta(minutes=5)
    params = {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}}
    plain = [copy.deepcopy(bad), copy.deepcopy(good)]
    apply_notification_budget(plain, params)
    assert [i.notify for i in plain] == [True, False]
    screen = store.backtest_screen([bad, good])
    assert screen.enforce and screen.held_ideas == {"bad1"}
    apply_notification_budget([bad, good], params, screen.held_ideas)
    assert [bad.notify, good.notify] == [True, True]
    created = store.save_ideas([bad, good], screen=screen)
    assert sorted(c["status"] for c in created) == ["HELD_BACKTEST", "PENDING_APPROVAL"]


def test_held_ideas_never_silence_an_eligible_duplicate():
    held = idea("STAGED_BREAKDOWN", "PE", idea_id="held")
    later = idea("INTRADAY_BREAKDOWN", "PE", idea_id="ok")
    later.events = [dataclasses.replace(e, at=e.at + timedelta(minutes=5)) for e in later.events]
    before = [copy.deepcopy(held), copy.deepcopy(later)]
    silence_duplicate_options(before)
    assert before[1].silent_events                                   # without the gate the earlier idea wins
    silence_duplicate_options([held, later], {"held"})
    assert not later.silent_events and not held.silent_events


def staged(symbol: str) -> list:
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6})
    premium = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:20": 5.6})
    return simulate_staged(symbol, PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [],
                           staged_defaults())


def test_staged_budget_gives_held_events_no_slot():
    sectors = {"A": "Auto", "B": "Auto", "C": "Banks"}
    limited = {**PARAMS, "notifications": {**PARAMS["notifications"], "fno_count_limits": True}}   # the old limits
    plain = staged("A") + staged("B") + staged("C")
    apply_staged_budget(plain, limited, sectors)
    assert [i.symbol for i in plain if i.events[0].event_id not in i.silent_events] == ["A"]
    ideas = staged("A") + staged("B") + staged("C")
    held = {e.event_id for e in ideas[0].events}
    apply_staged_budget(ideas, limited, sectors, held)
    assert not ideas[0].silent_events                                # held: not silenced, listed as HELD
    assert [i.symbol for i in ideas[1:] if i.events[0].event_id not in i.silent_events] == ["B"]


def test_enforce_index_plan_is_information_only_and_idempotent(tmp_path, stub_plan, monkeypatch):
    import asyncio
    plan, opening = stub_plan
    set_mode(monkeypatch, "enforce")
    store = live_store(tmp_path / "live.sqlite3")
    for _ in range(2):
        asyncio.run(plan_service(store)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))
    item = store.inbox.get("INDEX_PLAN:NIFTY:2026-10-01")
    assert item["status"] == "INFO_ONLY" and item["category"] == "INDEX_PLAN"
    assert item["payload"]["backtest_gate"]["code"] == "INDEX_PLAN_INFO_ONLY"
    assert store.inbox.counts() == {"INFO_ONLY": 1} and store.inbox.pending_by_segment()["FNO"] == 0
    settings = make_settings(tmp_path / "live.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        refused = client.post("/api/orchestrator/inbox/INDEX_PLAN:NIFTY:2026-10-01/approve", json={})
        assert refused.status_code == 409 and "Information only" in refused.json()["detail"]
    # a plan already accepted today (before a mode switch) is left alone, never re-accepted with new content
    other = live_store(tmp_path / "other.sqlite3")
    set_mode(monkeypatch, "shadow")
    asyncio.run(plan_service(other)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))
    set_mode(monkeypatch, "enforce")
    asyncio.run(plan_service(other)._post_index_plan(None, opening, date(2026, 10, 1), {"staged": {}}, []))
    assert other.inbox.get("INDEX_PLAN:NIFTY:2026-10-01")["status"] == "PENDING_APPROVAL"


def test_enforce_release_gate_needs_a_pipeline_certification(tmp_path, gate_root, monkeypatch):
    from orchestrator.release import release_status
    from orchestrator.storage import Repository
    repo = Repository(tmp_path / "t.db")
    repo.initialize()
    settings = make_settings(tmp_path / "t.db")
    set_mode(monkeypatch, "enforce")
    gate = [g for g in release_status(settings, repo)["gates"] if g["code"] == "BACKTEST_GATE"]
    assert gate and gate[0]["passed"] is False
    gate_root["store"].record_certification({"family": backtest_gate.PIPELINE_FAMILY, "side": "CE",
                                             "market_regime": "TREND_UP|NORMAL_VOL", "layer": "PIPELINE|5minute",
                                             "config_version": gate_root["version"], "verdict": "CERTIFIED",
                                             "evaluated_at": "2026-09-30T14:00:00+00:00"})
    # T-1152: certified but not owner-approved still fails the release gate
    assert backtest_gate.pipeline_release_gate(None, {"decision": "ALERT_CE"})["passed"] is False
    gate_root["store"].record_approval(backtest_gate.PIPELINE_FAMILY, "CE", "TREND_UP|NORMAL_VOL", "PIPELINE|5minute",
                                       gate_root["version"], "SIMULATED-OWNER-OK")
    assert backtest_gate.pipeline_release_gate(None, {"decision": "ALERT_CE"})["passed"] is True
    assert backtest_gate.pipeline_release_gate(None, {"decision": "ALERT_PE"})["passed"] is False


def test_no_order_calls_in_the_changed_files():
    changed = ["orchestrator/inbox.py", "orchestrator/ideas/store.py", "orchestrator/ideas/service.py",
               "orchestrator/ideas/router.py", "orchestrator/ideas/policy.py", "orchestrator/ideas/backtest_gate.py",
               "orchestrator/release.py", "replay_lab/backtest/gate_store.py",
               "config/risk.yaml"]
    for rel in changed:
        text = (MIA / rel).read_text(encoding="utf-8")
        for name in ("place_order", "modify_order", "cancel_order"):
            assert name not in text, (rel, name)
