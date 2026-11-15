"""Owner incident brief 10 Nov 2026, P1 fingerprint churn and regression test 16: stable fingerprints cause no rebuild.

Production gate store (copied read-only 11 Nov): the cache is built for 9734a63ace9c; the deploys of 10 Nov moved the
code's version to 58889a3c3917 (e28716ba9) and cdcaed4102a1 (b35de495e), and the run's per-input record named only
config/ideas.yaml. Of ideas.yaml as it is hashed (without the monitoring and routing-only blocks) only ``option_lane``
changed between those commits (scratch diff of the deployed commits 6cfa6d86f..b35de495e), a block of the live options
alert lane that no gate file reads. On the old code test_16 fails: an option_lane edit changed the version and every
stored backtest result read as stale (a full rebuild). The rest pin that the hash is canonical (key order, comments,
layout) and deterministic, so only a change of meaning rebuilds."""
from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from backtest.core import gate_store
from shared.contracts.ideas_params import ROUTING_ONLY_BLOCKS, UNVERSIONED_BLOCKS

CORE = Path(__file__).resolve().parents[2]


def config_copy(tmp_path) -> Path:
    folder = tmp_path / "config"
    folder.mkdir(parents=True)
    for name in gate_store.VERSIONED_CONFIG:
        if (gate_store.CONFIG_DIR / name).is_file():
            shutil.copy(gate_store.CONFIG_DIR / name, folder / name)
    return folder


def ideas(folder: Path) -> dict:
    return yaml.safe_load((folder / "ideas.yaml").read_text(encoding="utf-8"))


def write_ideas(folder: Path, data: dict) -> None:
    (folder / "ideas.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_16_a_live_lane_or_monitoring_or_routing_edit_keeps_the_version_and_the_cache(tmp_path):
    folder = config_copy(tmp_path)
    before = gate_store.gate_config_version(folder)
    data = ideas(folder)
    assert "option_lane" in data                                   # the block of the 10 Nov churn exists
    data["option_lane"] = {**(data.get("option_lane") or {}), "synthetic_qualification_change": 1}
    write_ideas(folder, data)
    assert gate_store.gate_config_version(folder) == before        # old code: a new version, a full rebuild
    for block in UNVERSIONED_BLOCKS + ROUTING_ONLY_BLOCKS:
        data = ideas(folder)
        data[block] = {"synthetic": 1}
        write_ideas(folder, data)
        assert gate_store.gate_config_version(folder) == before, block
    inputs = gate_store.version_inputs(folder)                     # the per-input record agrees: nothing changed
    write_ideas(folder, ideas(config_copy(tmp_path / "again")))
    assert gate_store.version_inputs(folder) == inputs


def test_a_change_the_gate_reads_still_rebuilds(tmp_path):
    folder = config_copy(tmp_path)
    before = gate_store.gate_config_version(folder)
    data = ideas(folder)
    data["synthetic_new_rule_block"] = {"threshold": 1.5}
    write_ideas(folder, data)
    assert gate_store.gate_config_version(folder) != before


def test_the_hash_is_canonical_and_deterministic(tmp_path):
    folder = config_copy(tmp_path)
    first = gate_store.gate_config_version(folder)
    assert gate_store.gate_config_version(folder) == first        # the same files: the same version, every time
    data = ideas(folder)
    write_ideas(folder, dict(reversed(list(data.items()))))      # other key order, no comments, other layout
    assert gate_store.gate_config_version(folder) == first
    assert gate_store.version_inputs(folder) == gate_store.version_inputs(folder)


def test_no_gate_file_reads_a_block_left_out_of_the_version():
    """Leaving a block out is safe only while the gate's own code never reads it."""
    readers = []
    for name in gate_store.IMPLEMENTATION_FILES:
        if not name.endswith(".py") or name == "backtest/core/gate_store.py":   # the list's own home names them
            continue
        text = (CORE / name).read_text(encoding="utf-8")
        readers += [(name, block) for block in gate_store.GATE_UNREAD_IDEAS_BLOCKS if block in text]
    assert readers == []
