"""T-225 Batch 3: the backtest gate ENFORCE path used by the committed live config.

In enforce, non-eligible entries are held and eligible evidence may be released. The committed config is advisory.
The patched configs below list OPTION in applies_to so the routing is exercised on option ideas too.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network, Telegram
forwarding stays off and nothing places orders.
"""
import copy
import dataclasses
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from ideas.ideas import backtest_gate, risk_gate
from ideas.ideas.params import load_params
from ideas.ideas.policy import apply_notification_budget
from ideas.ideas.series import IST
from ideas.tests.test_backtest_gate import (BT, GATE, LAYER, PROMOTING_RISK, RISK,  # noqa: F401
                                                   daily, gate_root, idea, live_store, published_families)
from backtest.core import gate_store

MIA = Path(__file__).resolve().parents[2]
PARAMS = load_params()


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
    risk["backtest_gate"].update(mode=mode, applies_to=["OPTION", "EQUITY"], **over)
    monkeypatch.setattr(risk_gate, "load_config", lambda *_a, **_k: (risk, "test"))
    return risk


def committed_gate_mode(monkeypatch, mode: str = "advisory"):
    """The committed risk.yaml with only backtest_gate.mode changed, for tests of OTHER rules that save entry cards
    without a gate cache: in the committed enforce_negative such a card has no figure and is held (T-2077)."""
    configured, version = risk_gate.load_config()
    risk = copy.deepcopy(configured)
    risk["backtest_gate"]["mode"] = mode
    monkeypatch.setattr(risk_gate, "load_config", lambda *_a, **_k: (risk, version))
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

def test_committed_config_is_advisory_and_keeps_the_enforce_settings_ready():
    """T-2261 (owner, 29 Oct 2026, D-011; replaces the T-1357 enforce_negative of 22 Oct): advisory holds nothing and
    never blocks Ready to take."""
    from ideas.tests.test_backtest_gate import RISK
    gate = RISK["backtest_gate"]
    assert gate["mode"] == "advisory" and gate["allow_override"] is True and "index_plan" not in gate
    assert backtest_gate.enforce_mode() is False
    assert not hasattr(backtest_gate, "index_plan_policy")   # the NIFTY index plan is deleted with the old option lanes
    assert not hasattr(backtest_gate, "pipeline_release_gate")   # T-2122: the NIFTY ALERT release gate is deleted


def test_gate_config_version_is_unchanged_by_routing_policy(tmp_path):
    """Routing policy never changes the evidence version; a threshold still does.
    T-751 deliberately invalidates the old config-only fingerprint when code changes."""
    import yaml
    from hashlib import sha256
    folder = gate_store.CONFIG_DIR

    def batch2_version(block):
        digest = sha256()
        for name in ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml"):
            digest.update(f"{name}\n".encode())
            # T-2641: each file enters as its parsed data (ideas.yaml without the monitoring / routing-only blocks)
            digest.update(gate_store._config_source(name, folder / name))
        backtest = yaml.safe_load((folder / "backtest.yaml").read_bytes())
        digest.update(json.dumps({"risk.backtest_gate": block, "backtest.engine": backtest.get("engine"),
                                  "backtest.gate_cache": backtest.get("gate_cache"),
                                  "backtest.history_from": backtest.get("history_from")}, sort_keys=True).encode())
        digest.update(b"\nimplementation:" + gate_store.implementation_version().encode())
        return digest.hexdigest()[:12]

    block = dict(RISK["backtest_gate"])   # the file, not the resolved gate
    block["mode"] = "shadow"   # the Batch 2 hash input every routing mode maps to (gate_store.HASHED_MODE): the key stays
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
    assert version_with(mode="enforce", allow_override=True) == base
    assert version_with(mode="enforce_negative", allow_override=False) == base == version_with(mode="advisory")   # T-1357
    assert version_with(min_trades=31) != base


def test_explicit_advisory_rows_equal_mode_off_byte_for_byte(tmp_path, gate_root, monkeypatch):
    """Committed advisory config vs mode off over eligible, held (UNPROVEN) and lifecycle events across two passes:
    every inbox and event row is identical except the stored verdict; every item stays PENDING_APPROVAL."""
    def run(name: str, patch_off: bool):
        if patch_off:          # the advisory run goes first and reads gate_root's PROMOTING_RISK
            set_mode(monkeypatch, "off")
        else:
            set_mode(monkeypatch, "advisory")
        store = live_store(tmp_path / f"{name}.sqlite3")
        first = scenario_ideas(1, held_stop=False)
        store.save_ideas(first)
        later = scenario_ideas(1, held_stop=True)             # second pass: the held idea's stop arrives
        store.save_ideas(later)
        return store
    advisory = run("advisory", False)
    off = run("off", True)
    drop = ("received_at",)
    a, b = rows(tmp_path / "off.sqlite3", "notification_inbox", drop), rows(tmp_path / "advisory.sqlite3",
                                                                            "notification_inbox", drop)
    assert len(a) == len(b) == 3
    for x, y in zip(a, b):
        assert {k: v for k, v in x.items() if k != "payload_json"} == {k: v for k, v in y.items() if k != "payload_json"}
        assert json.loads(x["payload_json"]) == without_gate(y["payload_json"])
        assert x["status"] == y["status"] == "PENDING_APPROVAL"
    ea, eb = rows(tmp_path / "off.sqlite3", "idea_events"), rows(tmp_path / "advisory.sqlite3", "idea_events")
    assert [{k: v for k, v in r.items() if k not in ("detail_json", "detected_at")} for r in ea] == \
           [{k: v for k, v in r.items() if k not in ("detail_json", "detected_at")} for r in eb]
    for x, y in zip(ea, eb):
        assert json.loads(x["detail_json"]) == without_gate(y["detail_json"])
        assert "backtest_hold" not in y["detail_json"]
    verdicts = [json.loads(r["payload_json"]).get("backtest_gate") for r in rows(tmp_path / "advisory.sqlite3",
                                                                                 "notification_inbox")]
    assert {v["verdict"] for v in verdicts if v} == {"ELIGIBLE", "HOLD"}
    assert {v["routing"] for v in verdicts if v} == {"UNCHANGED"}
    assert advisory.inbox.counts() == off.inbox.counts() == {"PENDING_APPROVAL": 3}


def test_advisory_budget_and_silencing_ignore_the_gate():
    """The policy functions with no held set behave exactly as before (same notify / silenced events)."""
    def build():
        out = scenario_ideas(1) + scenario_ideas(2)
        return out
    plain, explicit = build(), build()
    apply_notification_budget(plain, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}})
    apply_notification_budget(explicit, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}}, None)
    assert [i.notify for i in plain] == [i.notify for i in explicit] == [True, False, False, False]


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
    """A held entry keeps the idea held on later passes; an entry saved PENDING (e.g. in advisory, before the switch)
    keeps sending its lifecycle events for approval: the user always gets the stop of a trade they were offered."""
    store = live_store(tmp_path / "live.sqlite3")
    set_mode(monkeypatch, "advisory")
    store.save_ideas(scenario_ideas(1, held_stop=False))           # explicit advisory: both entries PENDING
    set_mode(monkeypatch, "enforce")
    store.save_ideas(scenario_ideas(1, held_stop=True))            # enforce: the stop of the (advisory-offered) idea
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


def test_no_order_calls_in_the_changed_files():
    changed = ["ideas/inbox.py", "ideas/ideas/store.py", "ideas/ideas/service.py",
               "ideas/ideas/policy.py", "ideas/ideas/backtest_gate.py",
               "ideas/release.py", "backtest/core/gate_store.py",
               "config/risk.yaml"]
    # T-2146: the ideas router is the ideas/ideas/router package (every module of it)
    changed += sorted(str(p.relative_to(MIA)) for p in (MIA / "ideas/ideas/router").glob("*.py"))
    assert len(changed) > 8 + 10, changed
    for rel in changed:
        text = (MIA / rel).read_text(encoding="utf-8")
        for name in ("place_order", "modify_order", "cancel_order"):
            assert name not in text, (rel, name)
