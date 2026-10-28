"""T-1611: the current-architecture drawings are generated from the files that define the system and never go stale.

Fails when a committed SVG / architecture.json differs from a fresh `python scripts/architecture_diagrams.py` run (in
either output folder), when the drawings stop matching their sources, or when text drops below the 12 px floor.
Regenerate: python scripts/architecture_diagrams.py (docs/COMMANDS.md).
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("architecture_diagrams", ROOT / "scripts" / "architecture_diagrams.py")
gen = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen)


@pytest.fixture(scope="module")
def files() -> dict[str, str]:
    return gen.build()


def test_committed_files_equal_a_fresh_generation(files):
    for out in gen.OUT_DIRS:
        assert out.is_dir(), f"{out.relative_to(ROOT)} missing: run python scripts/architecture_diagrams.py"
        assert sorted(p.name for p in out.iterdir()) == sorted(files), f"{out.relative_to(ROOT)}: extra or missing files"
        for name, content in files.items():
            committed = (out / name).read_text(encoding="utf-8").replace("\r\n", "\n")
            assert committed == content, (f"{(out / name).relative_to(ROOT)} is stale: run "
                                          "python scripts/architecture_diagrams.py and commit the result")
    assert gen.main(["--check"]) == 0


def test_generation_is_deterministic(files):
    assert gen.build() == files


def test_drawings_match_their_sources(files):
    summary = json.loads(files["architecture.json"])
    compose = gen._read("compose")
    compose = {**compose, "services": {**compose["services"], **gen._read("compose_feed")["services"]}}   # T-2123
    # every compose service is a part, with its role; only the web app publishes a port, on the prod port
    assert sorted(p["name"] for p in summary["parts"]) == sorted(compose["services"])
    published = [s for s in summary["services"] if s["published"]]
    assert [s["name"] for s in published] == ["web"]
    envs = gen._read("environments")["environments"]
    assert published[0]["published"][0]["default_port"] == envs["prod"]["port"]
    containers = files["1-containers.svg"]
    for svc in summary["services"]:
        assert svc["name"] in containers
        if svc["port"]:
            assert f":{svc['port']}" in containers
    # every store of storage_stores.json is drawn with its retention
    stores = files["3-stores.svg"]
    for store in gen._read("stores")["stores"]:
        assert gen.escape(store["name"]) in stores, store["id"]
    # every batch job, in batches.yaml order
    batches = files["4-batches.svg"]
    positions = [batches.index(f">{job['name']}<") for job in gen._read("batches")["jobs"]
                 if job["schedule"].get("for") != "previous_session"]
    assert positions == sorted(positions)
    # the Kite limits come from the one cited file
    flow = files["2-market-data-flow.svg"]
    for family, v in gen._read("kite_limits")["families"].items():
        assert f"{family} {v['limit_per_second']:g}/s" in flow
    # the no-order boundary is stated on the page data and on the Kite box
    assert any("never places, modifies or cancels" in line for line in summary["safety"])
    assert ">no orders<" in containers


def test_svgs_are_self_contained_themeable_and_readable(files):
    ids = []
    for name, svg in files.items():
        if not name.endswith(".svg"):
            continue
        assert 'role="img"' in svg and "aria-label=" in svg
        assert "<script" not in svg and "<style" not in svg and "<foreignObject" not in svg and "<image" not in svg
        assert not re.search(r"#[0-9a-fA-F]{3,6}\b", svg), f"{name}: literal colour (use classes / currentColor)"
        sizes = [int(x) for x in re.findall(r'font-size="(\d+)"', svg)]
        assert sizes and min(sizes) >= 12, f"{name}: text below the 12 px floor"
        ids += re.findall(r'\bid="([^"]+)"', svg)
    assert len(ids) == len(set(ids)), "marker ids must be unique: the view shows every SVG inline on one page"


def test_a_service_or_job_without_plain_words_refuses_to_generate(monkeypatch):
    monkeypatch.setitem(gen.ROLES, "phantom", "not a compose service")
    with pytest.raises(SystemExit, match="ROLES"):
        gen.model()
    monkeypatch.delitem(gen.ROLES, "phantom")
    monkeypatch.delitem(gen.JOB_WORDS, "scoreboard")
    with pytest.raises(SystemExit, match="JOB_WORDS"):
        gen.model()
