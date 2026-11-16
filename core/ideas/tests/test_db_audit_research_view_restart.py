"""DB audit 17 Nov 2026 (GET /api/ideas/backtest/view/{tab} p95 12.3 s live 16 Nov): every start emptied the Research
page's kept parts (the page summary, the register, My strategies, the equity curves), so the first read after a restart
waited for the whole Python build. A built answer is now kept on disk (ideas.kept_on_disk, same code build only) and a
new process answers from it at once: a part labelled as the last good build with its age while it rebuilds behind
the read, the page summary as kept when its input files are exactly the same.

Fails on the old code: Part takes no ``disk``, kept_page_summary takes no ``disk``, and a new process's first read
builds while it waits. SIMULATED values, no network; the build gates are threading.Events, never sleeps."""
from __future__ import annotations

import asyncio
import threading

from ideas import backtest_summary as bs
from ideas import backtest_view as bv
from ideas.kept_on_disk import DiskKept


def test_a_new_process_answers_from_the_last_kept_build_and_rebuilds_behind_the_read(tmp_path):
    disk = DiskKept(tmp_path / "kept", build="build-a")
    bv.Part("register", lambda: 1, lambda: {"rows": [1, 2]}, disk=disk).get()          # the earlier process
    gate, calls = threading.Event(), []

    def slow_build():
        calls.append(1)
        gate.wait(5)
        return {"rows": [1, 2, 3]}
    restarted = bv.Part("register", lambda: 1, slow_build, disk=DiskKept(tmp_path / "kept", build="build-a"))
    first = restarted.get()                                  # answered while the build is still held at the gate
    assert first["value"] == {"rows": [1, 2]} and first["rebuilding"] is True and first["kept_from"] == "disk"
    assert "age_s" in first and len(calls) == 1              # one build, behind the read
    gate.set()
    restarted.building.join(5) if restarted.building else None
    assert restarted.get() == {"state": "OK", "value": {"rows": [1, 2, 3]}}


def test_a_kept_build_of_other_code_or_not_plain_json_is_never_used(tmp_path):
    DiskKept(tmp_path, build="old").save("register", {"rows": [1]})
    assert DiskKept(tmp_path, build="new").load("register") is None                    # after a deploy: rebuilt
    assert DiskKept(tmp_path, build=None).save("x", {"a": 1}) is False                 # unknown build: nothing kept
    assert DiskKept(tmp_path, build="b").save("x", {"a": (1, 2)}) is False             # a tuple would come back a list
    (tmp_path / "register.json").write_text("not json", encoding="utf-8")
    assert DiskKept(tmp_path, build="old").load("register") is None                    # unreadable: a rebuild
    part = bv.Part("register", lambda: 1, lambda: {"rows": [9]}, disk=DiskKept(tmp_path, build="new"))
    assert part.get() == {"state": "OK", "value": {"rows": [9]}}                       # built, as before


def test_the_page_summary_of_the_same_inputs_is_kept_across_a_restart(tmp_path, monkeypatch):
    source = tmp_path / "gate.sqlite3"
    source.write_text("cells", encoding="utf-8")
    monkeypatch.setattr(bs, "_page_inputs", lambda: (source, "v7", [source]))
    monkeypatch.setattr(bs, "_with_freshness", lambda kept: kept)
    built = []
    monkeypatch.setattr(bs, "_kept_page", lambda path, version, inputs: built.append(1) or
                        {"state": "OK", "families": [{"family": "A"}], "recent": {"state": "OK"}})
    disk = DiskKept(tmp_path / "kept", build="build-a")
    bs.FAMILIES_KEPT.reset()
    try:
        first = asyncio.run(bs.kept_page_summary(disk))
        bs.FAMILIES_KEPT.reset()                                # a restart: nothing in memory
        again = asyncio.run(bs.kept_page_summary(DiskKept(tmp_path / "kept", build="build-a")))
        assert len(built) == 1 and again == first               # old code: built again while the read waited
        source.write_text("cells and more", encoding="utf-8")   # an input changed: the kept file is not used
        bs.FAMILIES_KEPT.reset()
        asyncio.run(bs.kept_page_summary(DiskKept(tmp_path / "kept", build="build-a")))
        assert len(built) == 2
    finally:
        bs.FAMILIES_KEPT.reset()
