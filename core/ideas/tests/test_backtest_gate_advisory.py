"""T-2261 / D-013: the backtest gate in its one showing mode, advisory: the verdict is stored and shown, routing is
exactly as with the gate off. T-3591 deleted the holding modes enforce / enforce_negative (T-225 Batch 3, T-1357)
and their allow_override switch; set_mode / committed_gate_mode patch risk.yaml for the other gate tests.
The patched configs below list OPTION in applies_to so the routing is exercised on option ideas too.

Synthetic bars, cells and ideas only (SIMULATED test data). Nothing reaches Kite or any network, Telegram
forwarding stays off and nothing places orders.
"""
import copy
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from ideas.ideas import backtest_gate
from shared.contracts import risk_rules
from shared.contracts.ideas_params import load_params
from ideas.ideas.policy import apply_notification_budget
from shared.session import IST
from ideas.tests.test_backtest_gate import (BT, GATE, LAYER, PROMOTING_RISK, RISK,  # noqa: F401
                                                   daily, gate_root, idea, live_store, published_families)
from backtest.core import gate_store

CORE = Path(__file__).resolve().parents[2]
PARAMS = load_params()


def scenario_ideas(i, held_stop: bool = True):
    """An eligible option idea, an UNPROVEN (always HOLD) option idea with a stop, and an equity idea."""
    good = idea("INTRADAY_BREAKDOWN", "PE", idea_id=f"good{i}")
    bad = idea("STAGED_BREAKDOWN", "PE", idea_id=f"bad{i}")
    if held_stop:
        bad.emit("STOP_HIT", datetime(2026, 10, 1, 11, 30, tzinfo=IST), 42.0, return_pct=-17.65)
    return [good, bad]


def set_mode(monkeypatch, mode: str, **over):
    """Patch risk.yaml as every reader sees it (risk_rules.load_config is looked up at call time everywhere). Based on
    PROMOTING_RISK: OPTION decides on the real-option layer, since a MODELLED layer can only hold (T-497). Call it
    before live_store, which publishes the night's verdict file with the patched block (T-3591)."""
    risk = copy.deepcopy(PROMOTING_RISK)
    risk["backtest_gate"].update(mode=mode, applies_to=["OPTION", "EQUITY"], **over)
    monkeypatch.setattr(risk_rules, "load_config", lambda *_a, **_k: (risk, "test"))
    return risk


def committed_gate_mode(monkeypatch, mode: str = "advisory"):
    """The committed risk.yaml with only backtest_gate.mode changed, for tests of OTHER rules that save entry cards
    without a gate cache (such a card carries a "not available" verdict, never a hold: D-013)."""
    configured, version = risk_rules.load_config()
    risk = copy.deepcopy(configured)
    risk["backtest_gate"]["mode"] = mode
    monkeypatch.setattr(risk_rules, "load_config", lambda *_a, **_k: (risk, version))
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


# ── the committed advisory mode ─────────────────────────────────────────────────────────

def test_committed_config_is_advisory_and_the_holding_modes_are_gone():
    """T-2261 (owner, 29 Oct 2026, D-011; replaces the T-1357 enforce_negative of 22 Oct): advisory holds nothing and
    never blocks Ready to take. T-3591 (D-013): enforce, enforce_negative and allow_override are deleted."""
    from ideas.tests.test_backtest_gate import RISK
    gate = RISK["backtest_gate"]
    assert gate["mode"] == "advisory" and "allow_override" not in gate and "index_plan" not in gate
    assert backtest_gate.MODES == ("off", "advisory") and not hasattr(backtest_gate, "enforce_mode")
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
    block["mode"] = "shadow"   # the Batch 2 hash input advisory maps to (gate_store.HASHED_MODE): the key stays
    assert gate_store.gate_config_version() == batch2_version(block)
    for name in ("ideas.yaml", "strategies.yaml", "costs.yaml", "validation.yaml", "backtest.yaml"):
        (tmp_path / name).write_bytes((folder / name).read_bytes())
    base = gate_store.gate_config_version()

    def version_with(**over):
        risk = yaml.safe_load((folder / "risk.yaml").read_bytes())
        risk["backtest_gate"].update(over)
        (tmp_path / "risk.yaml").write_text(yaml.safe_dump(risk), encoding="utf-8")
        return gate_store.gate_config_version(tmp_path)

    assert version_with() == base == version_with(mode="advisory")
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
    """The budget never reads a verdict: the same ideas get the same notify flags (T-3591: no held set any more)."""
    def build():
        out = scenario_ideas(1) + scenario_ideas(2)
        return out
    plain, explicit = build(), build()
    apply_notification_budget(plain, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}})
    apply_notification_budget(explicit, {"notifications": {**PARAMS["notifications"], "options_per_session": 1, "fno_count_limits": True}})
    assert [i.notify for i in plain] == [i.notify for i in explicit] == [True, False, False, False]


def test_no_order_calls_in_the_changed_files():
    changed = ["ideas/inbox.py", "ideas/ideas/store.py", "ideas/ideas/service.py",
               "ideas/ideas/policy.py", "ideas/ideas/backtest_gate.py",
               "ideas/release.py", "backtest/core/gate_store.py", "backtest/core/live_verdict.py",
               "shared/contracts/backtest_verdict.py", "config/risk.yaml"]
    # T-2146: the ideas router is the ideas/ideas/router package (every module of it)
    changed += sorted(str(p.relative_to(CORE)) for p in (CORE / "ideas/ideas/router").glob("*.py"))
    assert len(changed) > 10 + 10, changed
    for rel in changed:
        text = (CORE / rel).read_text(encoding="utf-8")
        for name in ("place_order", "modify_order", "cancel_order"):
            assert name not in text, (rel, name)
