"""T-929: the release gate got faster (sharded orchestrator suite, longest jobs first, more slots outside market hours).
These tests pin that speed never came from skipping: the gate registers the same suites with the same names, the same
test paths and the same pytest arguments as before T-929, every old TIMING file is still timing-marked, and a sharded suite fails when
its shards do not run exactly the tests its one collection selected."""
from __future__ import annotations

import importlib.util
import sys

import pytest

from gate_harness import LINUX, ROOT, gate_text, job_table, run_gate_helpers

GATE = gate_text()
_spec = importlib.util.spec_from_file_location("gate_shards", ROOT / "scripts/gate_shards.py")
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

linux = pytest.mark.skipif(not LINUX, reason="needs bash on Linux (the gate runs in WSL)")

# The suites of the gate as of cce044ac (before T-929), as the gate REGISTERS them: id -> (slot weight, dependencies,
# the exact command the scheduler runs). T-1496: read from the gate's own job table run with recording stubs
# (tests/ops/gate_harness.py); this was a list of verbatim script lines that broke on every re-wrap or reworded comment.
# "$WORK" / "$WEB" are the gate's two exports, MIA_PY / AIAD_PY its interpreters.
# T-1225 (owner 22 Oct): the AIAD web app is retired, so its build and typecheck jobs (aiadbuild, aiadtsc) and the
# client build's NEXT_PUBLIC_AIAD_URL are gone; RETIRED below pins that they stay gone.
PY = ("-q", "-p", "no:cacheprovider")
MIA_DIRS = ("trades/tests", "shared/observability/tests", "collector/tests", "strategy_lab/tests",
            "data_quality/tests", "data_backup/tests")
REGISTRATIONS = {
    "clientbuild": ("2", (), ("run", "mia-client production build", "$WEB/core/web", "env", "NEXT_TELEMETRY_DISABLED=1",
                              "AI_PORT=9", "ORCHESTRATOR_PORT=9", "TRACKER_PORT=9", "timeout", "900",
                              "./node_modules/.bin/next", "build")),
    "orch": ("1", (), ("run", "orchestrator+replay", "$WORK/core", "MIA_PY", "-m", "pytest", "ideas/tests", *PY)),
    # T-1132: same job, deps and command; its slot weight follows the market hours (owner 24 Oct: no visual regression)
    "cliente2e": (None, ("clientbuild",), ("client_e2e",)),
    "server": ("1", (), ("run", "server", "$WORK/core/broker", "MIA_PY", "-m", "pytest", "tests", *PY,
                         "-k", "not native_windows")),
    **{f"mia{k}": ("1", (), ("run", f"mia-{d}", "$WORK/core", "MIA_PY", "-m", "pytest", d, *PY))
       for k, d in enumerate(MIA_DIRS, 1)},
    "insight": ("1", (), ("run", "insight_data", "$WORK/core", "MIA_PY", "-m", "pytest", "market_data/tests", *PY)),
    "aiad": ("1", (), ("run", "aiad", "$WORK/ai", "env", "PYTHONPATH=$WORK/ai/src", "AIAD_PY", "-m", "pytest",
                       "tests", *PY)),
    "djs": ("1", (), ("dashboard_js",)),
    "ops": ("1", (), ("run", "ops policy + go/no-go", "$WORK", "MIA_PY", "-m", "pytest", "tests/ops", *PY)),
    "vitest": ("1", (), ("run", "mia-client vitest", "$WEB/core/web", "timeout", "600", "./node_modules/.bin/vitest",
                         "run")),
    # T-979, owner 24 Oct 2026: the image build became the COPY-source check on the deploy's build context
    # (tests/ops/test_t979_gate_docker_images.py)
    "dockerctx": ("1", (), ("docker_context",)),
}

TIMING = """core/ideas/tests/test_shutdown.py
core/ideas/tests/test_t262_monitor_load.py core/ideas/tests/test_t374_reliability.py
core/ideas/tests/test_t412_t262_followup.py core/ideas/tests/test_t530_loop_stall.py
core/ideas/tests/test_t566_inbox_diet.py core/ideas/tests/test_ws_a_http.py
core/trades/tests/test_live_ticks.py core/trades/tests/test_t261_health_ready.py
core/collector/tests/test_scanner.py core/market_data/tests/test_option_quote.py
core/broker/tests/test_v14_session_today_cache.py
core/ideas/tests/test_t1515_endpoint_budget.py core/market_data/tests/test_t1086_off_market_last_session.py""".split()
# owner 24 Oct 2026: the last two failed gate c5fc7ebb under parallel load (wall-clock asserts), so they joined the list

FAIL_ORDER = ("orch insight mia1 mia2 mia3 mia4 server aiad vitest clientbuild cliente2e djs "
              "nodetest ops").split()
# T-1645: the old Desk's gate jobs stay gone
RETIRED_DESK = ["ui_one()", "ui_aggregate()", "job uiagg", "job smoke", "tests/e2e/run-smoke.sh", "-ui.cjs"]


def test_the_old_desk_jobs_stay_retired():
    for gone in RETIRED_DESK:
        assert gone not in GATE, gone


@linux
def test_every_pre_t929_suite_is_registered_with_its_old_command(tmp_path):
    table = job_table(tmp_path)
    for jid, (weight, deps, command) in REGISTRATIONS.items():
        job = table.jobs.get(jid)
        assert job is not None, f"gate job {jid} is no longer registered"
        assert job.command == command, (jid, job.command)
        assert job.deps == deps and (weight is None or job.weight == weight), job
    # T-811: node --test runs every core/tests/*.js file of the commit (a hand-kept list let stale fixtures go unseen)
    js = tuple(sorted(f"tests/{p.name}" for p in (ROOT / "core" / "tests").glob("*.js")))
    assert js and table.jobs["nodetest"].command == ("run", "orchestrator dashboard (node --test)", "$WORK/core", "node",
                                                     "--test", *js)


@linux
def test_a_timing_file_leaves_the_parallel_run_and_runs_serially_with_the_same_args(tmp_path):
    # the parallel part ignores the timing file and the step-0 guard; the serial phase runs the timing file alone with
    # the suite's own args, so the set of tests and their arguments are unchanged
    slow, guard = "core/ideas/tests/test_shutdown.py", "core/ideas/tests/test_no_date_today.py"
    table = job_table(tmp_path, timing=[slow], guards=[guard])
    ignore_guard = "--ignore=ideas/tests/test_no_date_today.py"
    assert table.jobs["orch"].command == ("run_part", "orchestrator+replay", "p1", "$WORK/core", "MIA_PY", "-m", "pytest",
                                          "ideas/tests", *PY, ignore_guard,
                                          "--ignore=ideas/tests/test_shutdown.py")
    assert table.timing_runs == {"orch": ("run_timing", "orchestrator+replay", "$WORK/core", "1", "MIA_PY", "1",
                                          "ideas/tests/test_shutdown.py", *PY, ignore_guard)}


# Owner 24 Oct 2026 (lean release gate): visual regression and screenshots, the informational mutation floor, the
# Docker image build (the deploy builds them) and the second run of the ADR-8 import tests are out of the gate too.
RETIRED = ("aiadbuild", "aiadtsc", "aiad-web", "ai/apps/web", "NEXT_PUBLIC_AIAD_URL", "AIAD_WEB",
           "visual regression", "visual-regression", "SHOTS=", "e2e-shots", "mutation_floor", "MUTATION_FLOOR",
           "compose --project-name", " build >>", "pysuite adr8")


def test_the_retired_aiad_web_jobs_stay_out_of_the_gate():
    # T-1526: the unused fork scripts/release-gate-parallel.sh is deleted; release-gate.sh is the one gate
    assert [r for r in RETIRED if r in GATE] == []
    assert not (ROOT / "scripts" / "release-gate-parallel.sh").exists()


@linux
def test_timing_files_and_failed_suite_order_are_unchanged(tmp_path):
    # T-1709: the serial phase is every file marked pytest.mark.timing (tests/ops/architecture/source_scan.py, read by
    # the gate; tests/ops/test_t1709_timing_marker.py checks the wiring); every file the old hand-kept list held still
    # carries the marker (the set only grows)
    _ss = importlib.util.spec_from_file_location("source_scan_t929", ROOT / "tests/ops/architecture/source_scan.py")
    ss = importlib.util.module_from_spec(_ss)
    _ss.loader.exec_module(ss)
    marked = ss.timing_files(ROOT)
    assert [f for f in TIMING if f not in marked] == []
    table = job_table(tmp_path)
    assert table.fail_order == FAIL_ORDER and set(FAIL_ORDER) <= set(table.jobs)


@linux
def test_shards_run_the_suite_command_and_only_the_start_order_changes(tmp_path):
    one, three = job_table(tmp_path / "one"), job_table(tmp_path / "three", shards=3)
    label, mia = "orchestrator+replay", "$WORK/core"
    # collection = the suite's own target and args; each shard = the same args on its files; the aggregate keeps the
    # suite's id and label, so its verdict line and FAIL_ORDER slot are the old ones
    assert three.jobs["orch-plan"].command == ("shard_plan", "orch", label, mia, "3", "1", "MIA_PY", "ideas/tests",
                                               *PY)
    for k in (1, 2, 3):
        shard = three.jobs[f"orch-s{k}"]
        assert shard.deps == ("orch-plan",) and shard.command == ("shard_run", "orch", label, str(k), mia, "1",
                                                                  "MIA_PY", *PY)
    agg = three.jobs["orch"]
    assert (agg.weight, agg.deps, agg.label, agg.command) == ("0", ("orch-s1", "orch-s2", "orch-s3"), label,
                                                              ("shard_agg", "orch", label, "3", "0"))
    # every other job is registered exactly as without shards
    assert {k: v for k, v in three.jobs.items() if not k.startswith("orch")} == \
        {k: v for k, v in one.jobs.items() if not k.startswith("orch")}
    # the reorder only permutes registered jobs: it never adds or drops one
    for table in (one, three):
        assert sorted(table.order) == sorted(table.jobs) and len(table.order) == len(set(table.order))
    assert three.order[0] == "orch-plan"

COLLECT = """ideas/tests/test_a.py::test_one
ideas/tests/test_a.py::test_two[x::y]
ideas/tests/sub/test_b.py::TestB::test_three
ideas/tests/test_c.py::test_four

4 tests collected in 0.10s
"""


def test_plan_puts_every_collected_file_in_exactly_one_shard_in_collection_order():
    files, selected = gs.collected_files(COLLECT)
    assert files == ["ideas/tests/test_a.py", "ideas/tests/sub/test_b.py", "ideas/tests/test_c.py"]
    assert selected == 4
    for n in (1, 2, 3, 5):
        shards = gs.plan(files, n, {"ideas/tests/test_c.py": 50.0})
        flat = [f for s in shards for f in s]
        assert sorted(flat) == sorted(files) and len(flat) == len(set(flat))
        for s in shards:
            assert s == [f for f in files if f in s]
    assert gs.collected_files("3/10 tests collected (7 deselected) in 0.1s")[1] == 3
    assert gs.collected_files("no tests collected in 0.01s")[1] == 0


def test_summarize_fails_closed():
    ok = ["3 passed, 1 skipped, 2 warnings in 1.0s", "1 passed in 0.2s"]
    assert gs.summarize(5, [0, 0], ok)[0] == 0
    assert "4 passed, 1 skipped, 2 warnings" in gs.summarize(5, [0, 0], ok)[1]
    code, line = gs.summarize(6, [0, 0], ok)                       # a test went missing
    assert code == 1 and "SHARD CHECK FAILED" in line
    assert gs.summarize(5, [0, 1], ok)[0] == 1                      # a shard failed
    assert gs.summarize(5, [0, 0], [ok[0], "killed"])[0] == 1       # a shard exited 0 without a pytest summary
    assert gs.summarize(0, [5, 5], ["", ""])[0] == 5                 # nothing collected stays a SKIP
    assert gs.summarize(4, [0, 5], [ok[0], ""])[0] == 0


@linux
def test_the_gates_shard_functions_run_exactly_one_collection_and_a_dropped_file_fails(tmp_path):
    # the gate's own shard_plan / shard_run / shard_agg on a small project with real pytest: the shards' verdict is
    # the one collection's count, and a shard that loses a file fails the suite instead of passing with fewer tests
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    for i in range(5):
        (proj / "tests" / f"test_m{i}.py").write_text(
            "import pytest\n"
            f"@pytest.mark.parametrize('v', range({i + 1}))\n"
            "def test_v(v):\n    assert v >= 0\n"
            "def test_skip():\n    pytest.skip('x')\n", encoding="utf-8")
    suite = (f'P="{proj}"; PY="{sys.executable}"; A=(-q -p no:cacheprovider -k "not m4 and not skip")\n'
             'shard_plan p "fake suite" "$P" 3 1 "$PY" tests "${A[@]}"\n'
             '[ "${DROP:-0}" = 1 ] && sed -i 1d "$RES/p.shard.1"\n'
             'for k in 1 2 3; do shard_run p "fake suite" "$k" "$P" 1 "$PY" "${A[@]}"; done\n'
             'shard_agg p "fake suite" 3 0\n')
    ok = run_gate_helpers(tmp_path / "ok", suite, mia_py=sys.executable)
    # -k drops test_m4.py from the plan entirely and every test_skip from each shard's run
    verdict = [line for line in ok.stdout.splitlines() if line.startswith("[PASS] fake suite")]
    assert verdict and verdict[0].startswith("[PASS] fake suite — 10 passed") and "skipped" not in verdict[0], ok.stdout
    dropped = run_gate_helpers(tmp_path / "dropped", suite, mia_py=sys.executable, extra="DROP=1")
    assert "[FAIL] fake suite" in dropped.stdout and "PASS" not in dropped.stdout, dropped.stdout + dropped.stderr
    assert (tmp_path / "dropped" / "failed").read_text(encoding="utf-8").split() == ["fake", "suite"]


@linux
def test_shards_of_a_subfolder_suite_find_their_files_under_a_root_pytest_ini(tmp_path):
    # T-2379 put a pytest.ini at the repository root, so pytest names a subfolder suite's files from the root
    # (core/ideas/tests/...) while its shards run inside core/: the plan must name them from the suite's folder
    repo = tmp_path / "repo"
    (repo / "core" / "tests").mkdir(parents=True)
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    for i in range(4):
        (repo / "core" / "tests" / f"test_m{i}.py").write_text(f"def test_v():\n    assert {i} >= 0\n", encoding="utf-8")
    suite = (f'P="{repo / "core"}"; PY="{sys.executable}"; A=(-q -p no:cacheprovider)\n'
             'shard_plan p "sub suite" "$P" 2 1 "$PY" tests "${A[@]}"\n'
             'for k in 1 2; do shard_run p "sub suite" "$k" "$P" 1 "$PY" "${A[@]}"; done\n'
             'shard_agg p "sub suite" 2 0\n')
    res = run_gate_helpers(tmp_path / "sub", suite, mia_py=sys.executable)
    verdict = [line for line in res.stdout.splitlines() if line.startswith("[PASS] sub suite")]
    assert verdict and verdict[0].startswith("[PASS] sub suite — 4 passed"), res.stdout + res.stderr
