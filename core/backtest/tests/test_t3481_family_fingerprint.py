"""T-3481 (owner 13 Nov 2026, "optimisation required": a deploy that touched one family reran every family for hours):
the stored replay is keyed by a shared part plus per-family parts (gate_store.FAMILY_PARTS, incremental.unit_key). A
change to one family's own rule code or config sections recomputes only the sub-units that replay that family; a
change to shared code (engine.py) recomputes everything; every file the backtest imports is in exactly one part.

Code/configuration reproducibility only; no market data, no Kite, no orders.
"""
from __future__ import annotations

import io
import re
import json
import tokenize

import pytest
import yaml

from backtest.core import gate_store
from backtest.core import incremental as inc
from backtest.tests.test_t1358_fingerprint import CORE, import_closure

PARTS = gate_store.FAMILY_PARTS
ROOTS = tuple(r for spec in PARTS.values() for r in spec["roots"])


# ── the split is exactly the import closure ──────────────────────────────────────────────────────────────────

def test_every_backtest_file_is_in_exactly_one_part():
    shared = set(import_closure(stop=ROOTS))
    declared: dict[str, str] = {}
    for part, spec in PARTS.items():
        own = {f for f in spec["files"] if f.endswith(".py")}
        computed = set(import_closure(spec["roots"], stop=ROOTS)) - shared if spec["roots"] else set()
        assert own == computed, (part, sorted(own ^ computed))
        for name in spec["files"]:
            assert name in gate_store.IMPLEMENTATION_FILES, (part, name)   # still in the gate version
            assert name not in declared, (name, declared.get(name), part)   # never in two parts
            declared[name] = part
    assert shared | {f for f in declared if f.endswith(".py")} == set(import_closure())
    assert not shared & set(declared)


def _named_in_strings(rel: str) -> set[str]:
    """Config file names the code of ``rel`` names in a string (comments do not read a file)."""
    text = (CORE / rel).read_text(encoding="utf-8")
    out = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.STRING:
            out |= set(re.findall(r"\b([a-z_]+\.(?:yaml|json))\b", tok.string))
    return out


def test_a_part_config_file_is_read_only_by_that_part():
    owner = {name.split("/")[-1]: part for part, spec in PARTS.items() for name in spec["files"]
             if not name.endswith(".py")}
    for rel in import_closure():
        if rel == "backtest/core/gate_store.py":   # the fingerprint lists every file; it reads none of them as settings
            continue
        part = gate_store.input_part(rel)
        for name in _named_in_strings(rel) & set(owner):
            assert owner[name] == part, f"{rel} ({part or 'shared'}) reads {name} of the {owner[name]} part"


def test_the_parts_name_the_families_the_replay_runs():
    from backtest.core import ema44, engine
    from ideas.ideas import paper_trials
    assert set(PARTS["44 EMA pullback"]["families"]) == {ema44.FAMILY}
    assert set(PARTS["paper trials"]["families"]) == set(paper_trials.FAMILIES)
    assert set(PARTS["stock families"]["families"]) == set(engine.EQUITY_FAMILIES)
    config = yaml.safe_load((CORE / "config" / "backtest.yaml").read_text(encoding="utf-8"))
    owned = {f for spec in PARTS.values() for f in spec["families"]}
    assert set(config["engine"]["families"]) <= owned   # every replayed family has its part


# ── what a change reruns ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def source(tmp_path):
    root = tmp_path / "source"
    for name in gate_store.IMPLEMENTATION_FILES + tuple(f"config/{n}" for n in gate_store.VERSIONED_CONFIG):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((CORE / name).read_bytes())
    return root


def _key(root) -> dict:
    parts = gate_store.part_digests(gate_store.run_inputs(root / "config", root))
    return {**parts, "part_layers": {p: list(s["layers"]) for p, s in PARTS.items()},
            "part_symbols": gate_store.part_symbols()}


UNITS = (("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY"), ("MODELLED", "RELIANCE"), ("EQUITY", "RELIANCE"))


def _rerun(root, edit) -> set[tuple[str, str]]:
    before = _key(root)
    edit()
    after = _key(root)
    return {u for u in UNITS if inc.unit_key(before, *u) != inc.unit_key(after, *u)}


def _append(root, name: str, text: str):
    return lambda: (root / name).write_bytes((root / name).read_bytes() + text.encode())


def _yaml_edit(root, name: str, change):
    def edit():
        data = yaml.safe_load((root / name).read_text(encoding="utf-8"))
        change(data)
        (root / name).write_text(yaml.safe_dump(data), encoding="utf-8")
    return edit


def test_a_change_to_one_family_rule_reruns_only_that_family(source):
    assert _rerun(source, _append(source, "backtest/core/ema44.py", "\nSYNTHETIC_RULE_REVISION = 1\n")) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY"), ("MODELLED", "RELIANCE")}   # every option sub-unit, no stock
    assert _rerun(source, _append(source, "collector/rules.py", "\nSYNTHETIC_RULE_REVISION = 1\n")) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY"), ("MODELLED", "RELIANCE")}
    assert _rerun(source, _append(source, "ideas/ideas/paper_trials.py", "\nSYNTHETIC_RULE_REVISION = 1\n")) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY")}   # only the trials' own underlyings


def test_a_family_config_section_reruns_only_that_family(source):
    def strategies(data):
        data["families"]["BREAKOUT"]["synthetic_revision"] = 1
    assert _rerun(source, _yaml_edit(source, "config/strategies.yaml", strategies)) == {("EQUITY", "RELIANCE")}

    def horizon(data):
        data["labelling"]["family_horizon"]["TRIAL_BANKNIFTY_ST30"] = "two_sessions"
    assert _rerun(source, _yaml_edit(source, "config/validation.yaml", horizon)) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY")}

    def deselect(data):
        data["engine"]["families"].remove("INTRADAY_44EMA_PULLBACK")
    assert _rerun(source, _yaml_edit(source, "config/backtest.yaml", deselect)) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY"), ("MODELLED", "RELIANCE")}

    assert _rerun(source, _append(source, "config/signal_engine.yaml", "\nsynthetic_revision: 1\n")) == \
        {("MODELLED", "NIFTY"), ("MODELLED", "BANKNIFTY"), ("MODELLED", "RELIANCE")}


def test_a_shared_change_reruns_every_family(source):
    assert _rerun(source, _append(source, "backtest/core/engine.py", "\nSYNTHETIC_RULE_REVISION = 1\n")) == set(UNITS)
    assert _rerun(source, _append(source, "ideas/ideas/options.py", "\nSYNTHETIC_RULE_REVISION = 1\n")) == set(UNITS)

    def shared_row(data):
        data["families"]["INTRADAY_BREAKOUT"]["synthetic_revision"] = 1   # a family no part replays: shared
    assert _rerun(source, _yaml_edit(source, "config/strategies.yaml", shared_row)) == set(UNITS)
    assert _rerun(source, _append(source, "config/costs.yaml", "\nsynthetic_revision: 1\n")) == set(UNITS)


def test_a_comment_keeps_every_stored_replay(source):
    assert _rerun(source, _append(source, "backtest/core/ema44.py", "\n# a comment\n")) == set()


def test_the_store_key_takes_the_run_selection_per_part():
    config = yaml.safe_load((CORE / "config" / "backtest.yaml").read_text(encoding="utf-8"))
    before = inc.store_key(config)
    config["engine"]["families"] = [f for f in config["engine"]["families"] if f != "PULLBACK"]
    after = inc.store_key(config)
    assert after["shared"] == before["shared"] and after["key"] != before["key"]
    assert inc.unit_key(after, "EQUITY", "RELIANCE") != inc.unit_key(before, "EQUITY", "RELIANCE")
    assert inc.unit_key(after, "MODELLED", "NIFTY") == inc.unit_key(before, "MODELLED", "NIFTY")


def test_a_stored_record_of_another_family_part_is_reused(tmp_path):
    key = {"shared": "s1", "parts": {p: "a" for p in PARTS}, "part_layers": {p: list(s["layers"]) for p, s in PARTS.items()},
           "part_symbols": {"44 EMA pullback": None, "paper trials": ["NIFTY"], "stock families": None}}
    record = {"resume_from": None, "digest": None, "last_session": None, "computed_at": "x", "trades": [],
              "trade_days": [], "rejected": [], "rejected_days": [], "gaps": [], "spans": []}
    store = inc.UnitStore(tmp_path, {**key, "gate_config_version": "v"})
    store.save("MODELLED", "5minute", "RELIANCE", record)
    store.save("EQUITY", "15minute", "RELIANCE", record)
    trials = inc.UnitStore(tmp_path, {**key, "parts": {**key["parts"], "paper trials": "b"}})
    assert trials.load("MODELLED", "5minute", "RELIANCE")[1] == "OK"     # RELIANCE runs no trial
    assert trials.load("EQUITY", "15minute", "RELIANCE")[1] == "OK"
    ema = inc.UnitStore(tmp_path, {**key, "parts": {**key["parts"], "44 EMA pullback": "b"}})
    assert ema.load("MODELLED", "5minute", "RELIANCE")[1] == "VERSION_CHANGED"
    assert ema.load("EQUITY", "15minute", "RELIANCE")[1] == "OK"
    shared = inc.UnitStore(tmp_path, {**key, "shared": "s2"})
    assert shared.load("EQUITY", "15minute", "RELIANCE")[1] == "VERSION_CHANGED"


# ── the stale report says which families rerun ───────────────────────────────────────────────────────────────

def test_the_stale_report_names_the_families_that_rerun(source):
    stored = gate_store.run_inputs(source / "config", source)
    _append(source, "backtest/core/ema44.py", "\nSYNTHETIC_RULE_REVISION = 1\n")()
    plan = gate_store.rerun_plan(stored, gate_store.run_inputs(source / "config", source))
    assert not plan["all"] and plan["families"] == ["INTRADAY_44EMA_PULLBACK"]
    assert plan["why"].startswith("only these families' stored replays are recomputed")
    assert "44 EMA pullback" in plan["why"] and "backtest/core/ema44.py" in plan["why"]

    def section(data):
        data["families"]["PULLBACK"]["synthetic_revision"] = 1
    stored = gate_store.run_inputs(source / "config", source)
    _yaml_edit(source, "config/strategies.yaml", section)()
    plan = gate_store.rerun_plan(stored, gate_store.run_inputs(source / "config", source))
    assert plan["families"] == ["BREAKOUT", "PULLBACK"] and "config/strategies.yaml families.PULLBACK" in plan["why"]

    stored = gate_store.run_inputs(source / "config", source)
    _append(source, "backtest/core/engine.py", "\nSYNTHETIC_RULE_REVISION = 1\n")()
    plan = gate_store.rerun_plan(stored, gate_store.run_inputs(source / "config", source))
    assert plan["all"] and plan["why"] == ("every family's stored replay is recomputed: shared backtest inputs changed "
                                           "(backtest/core/engine.py)")


def test_a_run_without_the_section_record_reruns_every_family(source):
    old = gate_store.version_inputs(source / "config", source)   # a run recorded before T-3481
    plan = gate_store.rerun_plan(old, gate_store.run_inputs(source / "config", source))
    assert plan["all"]
    assert gate_store.rerun_plan(None, {})["all"]


def test_a_run_records_its_sections(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run = store.begin_run("v1")
    with store.connect() as conn:
        recorded = json.loads(conn.execute("SELECT inputs_json FROM runs WHERE run_id = ?", (run,)).fetchone()[0])
    assert set(gate_store.SHARED_SECTIONS) <= set(recorded)
    assert set(gate_store.version_inputs()) <= set(recorded)
