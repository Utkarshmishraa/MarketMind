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


def _two_era_schedule(first_to: str, second_from: str, verified: tuple[str, str]):
    """T-2185: a schedule with an era in force (F&O close 15:40) and a later open-ended one (F&O close 15:45)."""
    def era(ident, valid_from, valid_to, fo_close, verified_on):
        segs = "".join(f'      {s}:\n        continuous: ["09:15", "{c}"]\n'
                       for s, c in (("CM_CAS", "15:30"), ("CM_NONCAS", "15:30"), ("FO", fo_close), ("INDEX", "15:30")))
        return (f'  - id: "{ident}"\n    valid_from: "{valid_from}"\n    valid_to: {valid_to}\n'
                f'    verified_on: "{verified_on}"\n    index_option_expiry_instant: "15:30"\n    segments:\n{segs}')
    text = ('schema_version: 1\nexchange: "NSE"\ntimezone: "Asia/Kolkata"\nholiday_calendar: "market_calendar.json"\n'
            "eras:\n" + era("ERA-NOW", "2026-09-07", f'"{first_to}"', "15:40", verified[0])
            + era("ERA-NEXT", second_from, "null", "15:45", verified[1]))
    ms = gen.mm_policy.market_schedule(ROOT)
    sched = ms.parse_schedule(text, ROOT / "mia" / "config" / "market_calendar.json", "two-eras.yaml")
    assert not sched.errors, sched.errors
    return sched


def test_the_diagram_shows_the_era_in_force_on_its_reference_day_and_dates_the_next(monkeypatch):
    # verified 29 Oct 2026, the new era starts 7 Dec 2026: draw 15:40 (the old code drew the newest era's 15:45)
    monkeypatch.setattr(gen, "_session_schedule", lambda: _two_era_schedule("2026-12-06", "2026-12-07",
                                                                            ("2026-10-23", "2026-10-29")))
    sch = gen.model()["schedule"]
    assert sch["schedule_era"] == "ERA-NOW" and sch["reference_day"] == "2026-10-29"
    assert sch["recorder"]["stop_ist"] == "15:40" and sch["live_window_ist"][1] == "15:40"
    assert sch["kite_history_blackout_ist"]["end"] == "15:45"   # FO.close+5m of the era in force
    assert [(e["era"], e["valid_from"], e["recorder"]["stop_ist"]) for e in sch["coming_eras"]] == [
        ("ERA-NEXT", "2026-12-07", "15:45")]
    svg, _claim, legend = gen.draw_batches(gen.model())
    assert "6 Dec 2026" in svg and "From 7 Dec 2026 (era ERA-NEXT)" in svg
    assert "the era in force on 29 Oct 2026" in legend[-1]
    # deterministic: the same schedule gives the same drawing on any day (no wall clock)
    assert gen.draw_batches(gen.model())[0] == svg


def test_once_the_schedule_is_verified_inside_the_new_era_it_is_the_one_drawn(monkeypatch):
    monkeypatch.setattr(gen, "_session_schedule", lambda: _two_era_schedule("2026-12-06", "2026-12-07",
                                                                            ("2026-10-23", "2026-12-08")))
    sch = gen.model()["schedule"]
    assert sch["schedule_era"] == "ERA-NEXT" and sch["coming_eras"] == []
    assert sch["recorder"]["stop_ist"] == "15:45" and sch["era_valid_to"] is None


def test_a_service_or_job_without_plain_words_refuses_to_generate(monkeypatch):
    monkeypatch.setitem(gen.ROLES, "phantom", "not a compose service")
    with pytest.raises(SystemExit, match="ROLES"):
        gen.model()
    monkeypatch.delitem(gen.ROLES, "phantom")
    monkeypatch.delitem(gen.JOB_WORDS, "scoreboard")
    with pytest.raises(SystemExit, match="JOB_WORDS"):
        gen.model()
