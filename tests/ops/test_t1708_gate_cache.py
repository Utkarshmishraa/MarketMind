"""T-1708: the incremental release gate. A suite that passed is skipped while its inputs, interpreters, command and the
day are unchanged (scripts/gate-cache.sh); the guards always run; GATE_NO_CACHE=1, a stale weekly full run or a
compose / dependency change runs everything. Never a false pass: these tests run the gate's real scheduler + verdict
tail with a cached suite whose command would FAIL if it ran, a suite that fails (never stamped), and the key rules on a
real git repository."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
CACHE_SH = ROOT / "scripts" / "gate-cache.sh"
RUN_GATE = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")
START = "# ---------------------------------------------------------------- scheduler\n"
pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: the fixture repos run git only in a sandbox


def _q(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _tail(tmp_path: Path, jobs: list[tuple[str, str]], hits: dict[str, str], area: str = "all"):
    """The gate from its scheduler to the end on 1-slot jobs; `hits` = {id: stamp text} already in the cache."""
    stamps = tmp_path / "stamps"
    stamps.mkdir(parents=True, exist_ok=True)
    lines = ["set -uo pipefail", f"GATE_JOBS=4 GATE_MARKET_HOURS=0 GATE_ORCH_SHARDS=1 sha=fake0000 _jobsecs= GATE_AREA={area}",
             f'ROOT="{tmp_path}/root"; RES="$ROOT/res"; TMPS="$ROOT/tmp"; mkdir -p "$RES" "$TMPS"',
             f'REPO="{tmp_path}/repo"; COMMIT=HEAD; . "{CACHE_SH}"',
             'fail() { echo "$1" >>"$FAILED_FILE"; }',
             "declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() JNICE=() JE=() SPLIT=() SPLITCMD=() SHARDED=()",
             "declare -A CKEY=() CHIT=() CACHED=() PYDEF=()",
             f'CACHE_ON=1 CACHE_ENV=env CACHE_DIR="{stamps}"', "ORDER=(); FAIL_ORDER=(); T_START=$(date +%s)"]
    for jid, cmd in jobs:
        lines += [f"ORDER+=({jid}); JW[{jid}]=1; JD[{jid}]=''; JS[{jid}]=pending; JL[{jid}]={jid}",
                  f"JC[{jid}]={_q(cmd)}", f"CKEY[{jid}]=key-{jid}"]
    for jid, text in hits.items():
        (stamps / f"k-key-{jid}").write_text(text + "\n")
        lines.append(f"CHIT[{jid}]=1")
    script = "\n".join(lines) + "\n" + GATE[GATE.index(START):]
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout + out.stderr, stamps


@linux
def test_a_cached_suite_does_not_run_and_counts_as_passed(tmp_path):
    marker = tmp_path / "ran"
    rc, out, stamps = _tail(tmp_path, [("a", f'touch "{marker}"; echo "[FAIL] a"; exit 1'),
                                       ("b", 'echo "[PASS] b — 2 passed"')], {"a": "abcd1234 2026-10-24 10:00 UTC"})
    assert rc == 0 and "RELEASE GATE PASSED for fake0000" in out, out
    assert not marker.exists(), "a cached suite ran"
    assert "[PASS] a — cached: passed in abcd1234 2026-10-24 10:00 UTC, inputs unchanged" in out
    assert (stamps / "k-key-b").read_text().startswith("fake0000 ")      # b ran and passed in this run: stamped
    assert not (stamps / "uncached-pass").exists()                       # a run with a cached suite is not a full run


@linux
def test_failing_skipped_and_retried_suites_are_never_stamped(tmp_path):
    rc, out, stamps = _tail(tmp_path, [("a", 'echo "[PASS] a — 1 passed"'), ("b", 'echo "[FAIL] b"; fail b'),
                                       ("c", 'echo "[SKIP] c — no node_modules"'),
                                       ("d", 'echo "[RETRY-PASS] d passed only on the retry"; echo "[PASS] d — 1 passed"')], {})
    assert rc == 1 and "RELEASE GATE FAILED" in out, out
    assert sorted(p.name for p in stamps.iterdir()) == ["k-key-a"]


@linux
def test_a_full_uncached_pass_marks_the_weekly_run(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "f").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "f"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(repo), "commit", "-qm", "c"], check=True)
    rc, out, stamps = _tail(tmp_path, [("a", 'echo "[PASS] a — 1 passed"')], {})
    assert rc == 0, out
    when, sha = (stamps / "uncached-pass").read_text().split()
    assert abs(int(when) - time.time()) < 60 and len(sha) == 40
    rc, out, stamps = _tail(tmp_path / "area", [("a", 'echo "[PASS] a — 1 passed"')], {}, area="python")
    assert rc == 0 and not (stamps / "uncached-pass").exists()          # an area run is never the full run


# ---------------------------------------------------------------- the key and the on/off rules, on a real repository
def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    for rel in ("mia/orchestrator/x.py", "mia/web/app/page.jsx", "mia/web/package.json", "docs/a.md"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("1\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _commit(repo)
    return repo


def _commit(repo: Path) -> str:
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(repo), "commit", "-qm", "c", "--allow-empty"], check=True)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def _keys(tmp_path: Path, repo: Path, extra: str = "", marker: str | None = None) -> dict[str, str]:
    cache = tmp_path / "gc"
    (cache / "stamps").mkdir(parents=True, exist_ok=True)
    if marker is not None:
        (cache / "stamps" / "uncached-pass").write_text(marker)
    script = "\n".join([
        f'REPO="{repo}"; COMMIT=HEAD; GATE_CACHE="{cache}"; ROOT=/nowhere; MIA_PY=python3; AIAD_PY=python3',
        f'CLIENT_NM="{tmp_path / "nm"}"', extra, f'. "{CACHE_SH}"',
        "declare -A JC=([orch]='pytest orchestrator' [vitest]='vitest run' [cliente2e]=client_e2e [clientbuild]='next build')",
        "declare -A JD=([cliente2e]=clientbuild) SHARDED=() PYDEF=() SPLITCMD=() CKEY=() CHIT=()",
        "ORDER=(orch vitest clientbuild cliente2e)",
        # T-1708: the key under set -u, as release-gate.sh runs it (an unset name there left no key at all)
        "set -u; gate_cache_init; set +u; gate_cache_plan",
        'echo "ON=$CACHE_ON"; echo "WHY=$CACHE_WHY"; for k in "${!CKEY[@]}"; do echo "KEY_$k=${CKEY[$k]}"; done',
        'for k in "${!CHIT[@]}"; do echo "HIT_$k=1"; done'])
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)


@linux
def test_the_cache_is_off_without_a_recent_full_run_and_on_with_one(tmp_path):
    repo = _repo(tmp_path)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    off = _keys(tmp_path, repo)
    assert off["ON"] == "0" and "no full uncached gate" in off["WHY"] and off["KEY_orch"]   # keys still computed
    on = _keys(tmp_path, repo, marker=f"{int(time.time())} {head}\n")
    assert on["ON"] == "1"
    assert _keys(tmp_path, repo, "GATE_NO_CACHE=1", f"{int(time.time())} {head}\n")["ON"] == "0"
    stale = _keys(tmp_path, repo, marker=f"{int(time.time()) - 8 * 86400} {head}\n")
    assert stale["ON"] == "0" and "days old" in stale["WHY"]
    (repo / "mia/web/package.json").write_text("2\n")
    _commit(repo)
    dep = _keys(tmp_path, repo, marker=f"{int(time.time())} {head}\n")
    assert dep["ON"] == "0" and "mia/web/package.json" in dep["WHY"]


@linux
def test_t1708_the_key_is_computed_under_set_u_and_follows_the_playwright_version(tmp_path):
    """Live 25 Oct (gate e6c9b794): "gate-cache.sh: line 52: PW_MOD: unbound variable", 0 of 21 suites reused. The
    harness used to set PW_MOD itself, so the unset name never failed here."""
    assert "PW_MOD" not in Path(CACHE_SH).read_text(encoding="utf-8")
    repo = _repo(tmp_path)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    pkg = tmp_path / "nm" / "playwright-core" / "package.json"
    pkg.parent.mkdir(parents=True)
    pkg.write_text('{"version": "1.48.0"}')
    first = _keys(tmp_path, repo, marker=f"{int(time.time())} {head}\n")
    assert first["ON"] == "1" and first["KEY_cliente2e"]
    pkg.write_text('{"version": "1.49.0"}')
    assert _keys(tmp_path, repo, marker=f"{int(time.time())} {head}\n")["KEY_cliente2e"] != first["KEY_cliente2e"]


@linux
def test_a_python_change_keeps_the_browser_keys_and_a_web_change_moves_both(tmp_path):
    repo = _repo(tmp_path)
    k0 = _keys(tmp_path, repo)
    (repo / "mia/orchestrator/x.py").write_text("2\n")
    _commit(repo)
    k1 = _keys(tmp_path, repo)
    assert k1["KEY_orch"] != k0["KEY_orch"] and k1["KEY_vitest"] == k0["KEY_vitest"]
    (repo / "mia/web/app/page.jsx").write_text("2\n")
    _commit(repo)
    k2 = _keys(tmp_path, repo)
    assert k2["KEY_orch"] != k1["KEY_orch"] and k2["KEY_vitest"] != k1["KEY_vitest"]
    assert len({k2["KEY_vitest"], k2["KEY_clientbuild"], k2["KEY_cliente2e"]}) == 3   # the command is in the key


@linux
def test_a_cached_build_runs_again_when_its_e2e_has_to_run(tmp_path):
    repo = _repo(tmp_path)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    keys = _keys(tmp_path, repo)
    for job in ("clientbuild", "vitest"):
        (tmp_path / "gc" / "stamps" / f"k-{keys['KEY_' + job]}").write_text("old\n")
    hits = _keys(tmp_path, repo, marker=f"{int(time.time())} {head}\n")
    assert hits.get("HIT_vitest") == "1" and "HIT_clientbuild" not in hits   # cliente2e runs, so its build runs


# ---------------------------------------------------------------- inputs of the browser jobs cover what they read
FRONT = re.search(r"^FRONT_INPUTS=\((.*?)\)", CACHE_SH.read_text(encoding="utf-8"), re.S | re.M).group(1).split()
JS_DIRS = ("mia/web", "tests/e2e")   # the FRONT jobs' code (node --test mia/tests: whole tree)
SKIP = {"node_modules", ".next", "public", "vendor"}
LITERAL = re.compile(r"""(['"`])((?:\.\.?/|mia/|deploy/|scripts/|docs/|tests/)[^'"`$\s]*)\1""")
JOINED = re.compile(r"""path\.(?:join|resolve)\(([^()]*)\)""")
SEGMENT = re.compile(r"""['"]([^'"]+)['"]""")
# a path named in text the page shows, never opened by the job (file, literal) -> why
NOT_READS = {("mia/web/components/DevelopmentBoard.jsx", "docs/BOARD.md"): "the board page's 'Source:' label",
             ("mia/web/tests/t1168-architecture-reference.test.jsx", "README.md"):
                 "joined to docs/architecture/target-2026-10 (inside), not the repository README",
             ("tests/e2e/post-deploy-smoke-sh.test.cjs", "local-data/deploy-smoke"):
                 "joined to the test's own temp repo, not this one (matched only once a deploy made the real folder)"}


def _inside(path: Path) -> bool:
    rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
    return any(rel == f or rel.startswith(f + "/") for f in FRONT)


def test_the_browser_jobs_read_nothing_outside_their_cache_inputs():
    outside = []
    for base in JS_DIRS:
        for p in (ROOT / base).rglob("*"):
            if p.suffix not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json"} or SKIP.intersection(p.parts) \
                    or not p.is_file():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            refs = [m.group(2) for m in LITERAL.finditer(text)]
            refs += ["/".join(SEGMENT.findall(m.group(1))) for m in JOINED.finditer(text)]
            for ref in refs:
                rel = p.relative_to(ROOT).as_posix()
                if set(ref.strip("/").split("/")) <= {"..", "."} or (rel, ref) in NOT_READS:
                    continue   # bare navigation names no file; NOT_READS are display text
                for start in (p.parent, ROOT / "mia" / "web", ROOT):   # the file's folder, the web app's cwd, the repo
                    try:
                        cand = (start / ref).resolve()
                        cand.relative_to(ROOT.resolve())
                    except (ValueError, OSError):
                        continue
                    if cand.exists() and cand != ROOT.resolve() and not SKIP.intersection(cand.parts) and not _inside(cand):
                        outside.append(f"{p.relative_to(ROOT).as_posix()}: {ref} -> {cand.relative_to(ROOT.resolve()).as_posix()}")
    assert outside == [], ("a browser/JavaScript job reads a path outside FRONT_INPUTS in scripts/gate-cache.sh: add it "
                           "there (or the cache could skip a job whose input changed):\n" + "\n".join(sorted(set(outside))))


def test_the_gate_wires_the_cache_and_keeps_the_guards_out_of_it():
    assert GATE.index("bash \"$WORK/scripts/guards.sh\"") < GATE.index('. "$WORK/scripts/gate-cache.sh"')
    assert "gate_cache_init; gate_cache_plan" in GATE and 'unset "RPASS[$_u]"' in GATE
    assert 'echo "Cache: off — every suite runs ($CACHE_WHY)"' in GATE


@linux
def test_run_gate_writes_the_gated_tree_after_the_exit_code(tmp_path):
    repo = _repo(tmp_path)
    start = RUN_GATE.index('echo "EXIT=$rc" >>"$log"')
    end = RUN_GATE.index("\n", RUN_GATE.index('echo "TREE=', start))
    log = tmp_path / "gate.log"
    out = subprocess.run([BASH, "-c", f'cd "{repo}"; rc=0; ref=HEAD; log="{log}"\n' + RUN_GATE[start:end]],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    tree = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], capture_output=True, text=True).stdout.strip()
    assert log.read_text().splitlines() == ["EXIT=0", f"TREE={tree}"]
