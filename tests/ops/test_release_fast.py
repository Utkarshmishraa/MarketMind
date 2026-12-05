"""Owner, 12 Nov 2026: "one gate (about 5 min), deploy the app (about 10 min), then deploy the collector (about 5 min).
Can these times also be optimised until 2 Dec?"

One dated switch, deploy/ops.conf RELEASE_FAST_UNTIL (IST, inclusive), read by scripts/heavy-run.sh heavy_release_fast
(bash) and deploy/docker/ReleaseSteps.ps1 Test-MmReleaseFast (PowerShell). While it holds, a release reuses a result of
the SAME content: a guard pass of the same tree (also an agent's `mm guards`), keyed by the tree alone, while the branch
record (the one guard input outside the tree) is checked on every run before a stamp is read. Each test fails on the old
behaviour (the key named the commit through its branch record, so a merge or the main merge of a gated tree ran the
guards again; a stamp answered before the branch record was checked; `mm guards` never stamped)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from gate_harness import BASH, ROOT

HEAVY = ROOT / "scripts" / "heavy-run.sh"
CONF = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")
ON = "2026-11-12T21:00:00+05:30"
OFF = "2026-12-03T08:00:00+05:30"


def _conf(key: str) -> str:
    m = re.search(rf'^{key}="?([^"\n]*)"?\s*$', CONF, re.M)
    return m.group(1) if m else ""


def _env(tmp_path: Path, now: str, **extra) -> dict:
    conf = tmp_path / "ops.conf"
    conf.write_text('RELEASE_FAST_UNTIL=2026-12-02\nRELEASE_FAST_WHY="owner, 12 Nov 2026: test"\nDEV_MEMORY_GUARD=0\n',
                    encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "MM_ARCH_DIFF"}   # only a test's own branch record counts
    return {**env, "MM_TEST_CLOCK": "1", "MM_NOW": now, "MM_OPS_CONF": str(conf), **extra}


def _sh(snippet: str, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, "-c", f'source "{HEAVY}"; {snippet}'], env=env, capture_output=True, text=True,
                          timeout=60)


def test_the_switch_is_the_owners_date_with_the_owners_words():
    assert _conf("RELEASE_FAST_UNTIL") in ("", "2026-12-02")   # a new date is a new owner decision
    if _conf("RELEASE_FAST_UNTIL"):
        assert "owner, 12 Nov 2026" in _conf("RELEASE_FAST_WHY")


def test_on_through_the_date_inclusive_and_off_the_next_day_by_itself(tmp_path):
    on = _sh("heavy_release_fast", _env(tmp_path, ON))
    assert on.returncode == 0 and on.stdout.count("\n") == 1 and "until 2026-12-02" in on.stdout
    assert _sh("heavy_release_fast", _env(tmp_path, "2026-12-02T23:59:00+05:30")).returncode == 0
    assert _sh("heavy_release_fast", _env(tmp_path, "2026-12-02T19:00:00+00:00")).returncode == 1   # 00:30 IST 3 Dec
    off = _sh("heavy_release_fast", _env(tmp_path, OFF))
    assert off.returncode == 1 and off.stdout == ""
    env = _env(tmp_path, "2026-11-01T12:00:00+05:30")
    env.pop("MM_TEST_CLOCK")                                    # MM_NOW counts only under tests
    (tmp_path / "ops.conf").write_text("RELEASE_FAST_UNTIL=2000-01-01\n", encoding="utf-8")
    assert _sh("heavy_release_fast", {**env, "MM_NOW": "1999-12-31T12:00:00+05:30"}).returncode == 1


def test_the_gate_key_is_the_tree_alone_while_on_and_tree_plus_record_after(tmp_path):
    rec = tmp_path / "rec.json"
    rec.write_text('{"commit": "abc"}', encoding="utf-8")
    on = _sh(f'heavy_guards_key 1234abcd "{rec}"', _env(tmp_path, ON))
    assert on.stdout.strip() == "1234abcd"
    off = _sh(f'heavy_guards_key 1234abcd "{rec}"', _env(tmp_path, OFF))
    assert re.fullmatch(r"1234abcd-[0-9a-f]{16}", off.stdout.strip())
    assert _sh('heavy_guards_key 1234abcd ""', _env(tmp_path, OFF)).stdout.strip() == "1234abcd-none"
    for script in ("impact-gate.sh", "dev-gate.sh"):            # both gates take the key from the one helper
        assert "heavy_guards_key" in (ROOT / "scripts" / script).read_text(encoding="utf-8"), script


def _tree(tmp_path: Path) -> Path:
    """A tree with the real guards.sh, its helpers, the architecture docs check and a one-test manifest."""
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py", "scripts/arch_docs_check.py",
                "scripts/git_env.py", "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_g.py\n", encoding="utf-8")
    (t / "tests" / "test_g.py").write_text("def test_g():\n    assert True\n", encoding="utf-8")
    return t


def _guards(tmp_path: Path, tree: Path, now: str, *args: str, **extra) -> subprocess.CompletedProcess:
    env = _env(tmp_path, now, CORE_PY=sys.executable, GATE_CACHE=str(tmp_path / "cache"), GUARDS_JOBS="1",
               TMPDIR=str(tmp_path), GUARDS_SHM=str(tmp_path), GUARDS_TMP=str(tmp_path), HEAVY_TMP_MIN_FREE_MB="1",
               **extra)
    return subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), *args], capture_output=True, text=True, env=env,
                          timeout=300)


def test_a_stamped_tree_never_answers_for_a_failing_branch_record(tmp_path):
    tree = _tree(tmp_path)
    assert _guards(tmp_path, tree, ON, str(tree), "lbl", GUARDS_TREE_KEY="feed1234").returncode == 0
    assert (tmp_path / "cache" / "guards-passed" / "feed1234").is_file()
    bad = tmp_path / "record.json"   # compose.yaml changed, ARCHITECTURE.md did not, no skip line: a docs problem
    bad.write_text(json.dumps({"changed": ["deploy/docker/compose.yaml"], "schema_files": [],
                               "commits": [{"message": "x", "files": ["deploy/docker/compose.yaml"]}]}), encoding="utf-8")
    r = _guards(tmp_path, tree, ON, str(tree), "lbl", GUARDS_TREE_KEY="feed1234", MM_ARCH_DIFF=str(bad))
    assert r.returncode == 1 and "architecture docs" in r.stdout and "passed before" not in r.stdout
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"schema": "mm.arch_docs_record.v1", "main": "main", "base": "b" * 40, "commit": "c" * 40,
                                "changed": [], "schema_files": [], "commits": []}), encoding="utf-8")
    again = _guards(tmp_path, tree, ON, str(tree), "lbl", GUARDS_TREE_KEY="feed1234", MM_ARCH_DIFF=str(good))
    assert again.returncode == 0 and "passed before on this tree" in again.stdout   # another record, same tree: reused


def _tar(tmp_path: Path, tree: Path) -> Path:
    out = tmp_path / "tree.tar"
    with tarfile.open(out, "w") as tf:
        for p in sorted(tree.rglob("*")):
            tf.add(p, arcname=str(p.relative_to(tree)), recursive=False)
    return out


def test_mm_guards_stamps_the_tree_while_on_and_never_after(tmp_path):
    tree = _tree(tmp_path)
    tar = _tar(tmp_path, tree)
    off = _guards(tmp_path, tree, OFF, "--tar", str(tar), "abcd1234", "0123abcd")
    assert off.returncode == 0 and "GUARDS PASSED abcd1234" in off.stdout
    assert not (tmp_path / "cache" / "guards-passed" / "0123abcd").exists()
    on = _guards(tmp_path, tree, ON, "--tar", str(tar), "abcd1234", "0123abcd")
    assert on.returncode == 0 and "[FAST]" in on.stdout
    assert (tmp_path / "cache" / "guards-passed" / "0123abcd").is_file()
    # the gate of the same tree (key = the tree while on) answers from the agent's pass
    gate = _guards(tmp_path, tree, ON, str(tree), "gate", GUARDS_TREE_KEY="0123abcd")
    assert gate.returncode == 0 and "passed before on this tree" in gate.stdout
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    assert "@('--tar', $wslTar, $sha8, $tree)" in mm and 'rev-parse "$sha^{tree}"' in mm


def test_every_healthcheck_probes_fast_while_starting_and_keeps_its_steady_interval():
    # owner, 12 Nov 2026 (release speed): compose starts a dependant only once its dependencies are healthy (web after
    # broker, ideas, trades, market-data; ideas after broker, market-data), and the post-deploy check waits for healthy;
    # with only `interval` the first probe came 15-30 s after the start. start_interval probes every few seconds inside
    # start_period only (Docker Engine 25+); the steady interval, retries and the liveness test are unchanged.
    import yaml
    for name in ("compose.yaml", "compose.feed.yaml"):
        doc = yaml.safe_load((ROOT / "deploy" / "docker" / name).read_text(encoding="utf-8"))
        checks = {svc: spec["healthcheck"] for svc, spec in doc["services"].items() if "healthcheck" in spec}
        assert checks, name
        for svc, hc in checks.items():
            assert hc.get("start_interval") == "3s", f"{name} {svc}: no start_interval"
            assert hc["interval"] in ("15s", "30s"), f"{name} {svc}: the steady interval changed"
            assert "start_period" in hc, f"{name} {svc}"
