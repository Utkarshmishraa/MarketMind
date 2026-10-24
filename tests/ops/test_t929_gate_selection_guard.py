"""T-929: the release gate got faster (sharded orchestrator suite, longest jobs first, more slots outside market hours).
These tests pin that speed never came from skipping: the gate registers the same suites with the same names, the same
test paths and the same pytest arguments as before T-929, every old TIMING file is still timing-marked, and a sharded suite fails when
its shards do not run exactly the tests its one collection selected."""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts/release-gate.sh").read_text(encoding="utf-8")
_spec = importlib.util.spec_from_file_location("gate_shards", ROOT / "scripts/gate_shards.py")
gs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gs)

# Registration lines of the gate as of cce044ac (before T-929), verbatim. Each must still be in the gate.
# T-1225 (owner 22 Oct): the AIAD web app is retired, so its build and typecheck jobs (aiadbuild, aiadtsc) and the
# client build's NEXT_PUBLIC_AIAD_URL are gone; RETIRED below pins that they stay gone.
REGISTRATIONS = [
    'job clientbuild 2 "" "mia-client production build" run "mia-client production build" "$WEB_C" env '
    'NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 '
    'timeout 900 ./node_modules/.bin/next build',
    'pysuite orch "orchestrator+replay" "$WORK/mia" orchestrator/tests 1 "$MIA_PY" -q -p no:cacheprovider',
    # T-1132: same job, deps and command; its slot weight is 3 outside market hours (6 Playwright workers), 2 inside.
    # Owner 24 Oct 2026: visual regression retired (RETIRED below), so the label is the client e2e alone
    '[ "$WEB_ON" = 1 ] && job cliente2e "$E2E_W" "$web_deps" "client e2e" client_e2e',
    'pysuite server "server" "$WORK/mia/server" tests 1 "$MIA_PY" -q -p no:cacheprovider -k "not native_windows"',
    'for d in trade_tracker/tests market_observability/tests signal_engine/tests strategy_lab/tests data_quality/tests '
    'data_backup/tests; do',
    'i=$((i+1)); [ -d "$WORK/mia/$d" ] && pysuite "mia$i" "mia-$d" "$WORK/mia" "$d" 1 "$MIA_PY" -q -p no:cacheprovider',
    '[ -d "$WORK/mia/insight_data/tests" ] && pysuite insight "insight_data" "$WORK/mia" insight_data/tests 1 "$MIA_PY" '
    '-q -p no:cacheprovider',
    'pysuite aiad "aiad" "$WORK/aiad" tests 3 env PYTHONPATH="$WORK/aiad/src" "$AIAD_PY" -q -p no:cacheprovider',
    # T-883: desk-v2-ui.cjs became the parts desk-v2-a/b/c-ui.cjs (same cases, test_t883_desk_v2_split_guard.py); the
    # loop still registers every tests/e2e/*-ui.cjs once, the desk parts first
    'for f in "$WORK"/tests/e2e/desk-v2-*-ui.cjs "$WORK"/tests/e2e/*-ui.cjs; do',
    'ui_n=$((ui_n+1)); job "ui-$n" 1 "" "e2e $n" ui_one "$n" "$f"; ui_deps="$ui_deps ui-$n"',
    # owner 24 Oct 2026: no SHOTS folder (the desk scripts take no screenshots any more)
    '(cd "$WORK" && PLAYWRIGHT_MODULE="$PW_MOD" timeout "$UI_TIMEOUT_S" node "$f") >"$ulog" '
    '2>&1 && { ok=1; break; }',
    'CLIENT_E2E_LOGDIR="$LOGS/client-e2e-logs" bash "$WEB/scripts/client-e2e.sh" "$WEB/mia/web" '
    '>"$ce_out" 2>&1',
    'job djs 1 "" "dashboard JS syntax" dashboard_js',
    'job nodetest 1 "" "orchestrator dashboard (node --test)" run "orchestrator dashboard (node --test)" "$WORK/mia" '
    'node --test $(cd "$WORK/mia" && ls tests/*.js)',
    'pysuite ops "ops policy + go/no-go" "$WORK" tests/ops 1 "$MIA_PY" -q -p no:cacheprovider',
    'job smoke 1 "" "browser smoke (Orchestrator dashboard)" run "browser smoke (Orchestrator dashboard)" "$WORK" env '
    'MIA_PY="$MIA_PY" bash tests/e2e/run-smoke.sh "$WORK/mia"',
    'job vitest 1 "" "mia-client vitest" run "mia-client vitest" "$WEB_C" timeout 600 ./node_modules/.bin/vitest run',
    # T-979, owner 24 Oct 2026: the image build became the COPY-source check on the deploy's build context
    # (tests/ops/test_t979_gate_docker_images.py)
    'job dockerctx 1 "" "docker context (COPY sources in the deploy context)" docker_context',
    # the one-process pytest commands (every unsharded suite, and GATE_ORCH_SHARDS=1)
    'job "$id" 1 "" "$label" run "$label" "$dir" "${prefix[@]}" -m pytest "$target" "${args[@]}"',
    'job "$id" 1 "" "$label" run_part "$label" p1 "$dir" "${prefix[@]}" -m pytest "$target" "${args[@]}" "${ign[@]}"',
]

TIMING = """mia/orchestrator/tests/test_shutdown.py
mia/orchestrator/tests/test_t262_monitor_load.py mia/orchestrator/tests/test_t374_reliability.py
mia/orchestrator/tests/test_t412_t262_followup.py mia/orchestrator/tests/test_t530_loop_stall.py
mia/orchestrator/tests/test_t566_inbox_diet.py mia/orchestrator/tests/test_ws_a_http.py
mia/trade_tracker/tests/test_live_ticks.py mia/trade_tracker/tests/test_t261_health_ready.py
mia/signal_engine/tests/test_scanner.py mia/insight_data/tests/test_option_quote.py
mia/server/tests/test_v14_session_today_cache.py
mia/orchestrator/tests/test_t1515_endpoint_budget.py mia/insight_data/tests/test_t1086_off_market_last_session.py""".split()
# owner 24 Oct 2026: the last two failed gate c5fc7ebb under parallel load (wall-clock asserts), so they joined the list

FAIL_ORDER = ("orch insight mia1 mia2 mia3 mia4 server aiad vitest clientbuild cliente2e djs "
              "nodetest ops smoke uiagg").split()


def _lines():
    return {re.sub(r"\s+", " ", ln.strip()) for ln in GATE.splitlines()}


def test_every_pre_t929_registration_is_unchanged():
    lines = _lines()
    missing = [r for r in REGISTRATIONS if re.sub(r"\s+", " ", r) not in lines]
    assert missing == [], f"gate registration changed or removed: {missing}"


# Owner 24 Oct 2026 (lean release gate): visual regression and screenshots, the informational mutation floor, the
# Docker image build (the deploy builds them) and the second run of the ADR-8 import tests are out of the gate too.
RETIRED = ("aiadbuild", "aiadtsc", "aiad-web", "aiad/apps/web", "NEXT_PUBLIC_AIAD_URL", "AIAD_WEB",
           "visual regression", "visual-regression", "SHOTS=", "e2e-shots", "mutation_floor", "MUTATION_FLOOR",
           "compose --project-name", " build >>", "pysuite adr8")


def test_the_retired_aiad_web_jobs_stay_out_of_the_gate():
    # T-1526: the unused fork scripts/release-gate-parallel.sh is deleted; release-gate.sh is the one gate
    assert [r for r in RETIRED if r in GATE] == []
    assert not (ROOT / "scripts" / "release-gate-parallel.sh").exists()


def test_timing_files_and_failed_suite_order_are_unchanged():
    # T-1709: the serial phase is every file marked pytest.mark.timing (tests/ops/architecture/source_scan.py); the
    # old hand-kept list is gone and every file it held still carries the marker (the set only grows)
    _ss = importlib.util.spec_from_file_location("source_scan_t929", ROOT / "tests/ops/architecture/source_scan.py")
    ss = importlib.util.module_from_spec(_ss)
    _ss.loader.exec_module(ss)
    assert "TIMING=(" not in GATE and 'source_scan.py" timing "$WORK"' in GATE
    marked = ss.timing_files(ROOT)
    assert [f for f in TIMING if f not in marked] == []
    order = re.search(r"^FAIL_ORDER=\((.*?)\)", GATE, re.S | re.M)
    assert order and order.group(1).split() == FAIL_ORDER


def test_shards_run_the_suite_command_and_only_the_start_order_changes():
    # collection = the suite's own target, args and TIMING --ignore's; each shard = the same args on its files
    assert ('shard_plan "$id" "$label" "$dir" "$ns" "$np" "${prefix[@]}" "$target" "${args[@]}" "${ign[@]}"') in GATE
    assert '-m pytest "$@" --collect-only' in GATE
    assert 'shard_run "$id" "$label" "$k" "$dir" "$np" "${prefix[@]}" "${args[@]}"' in GATE
    assert '-m pytest "${files[@]}" "$@" --junitxml=' in GATE
    # the aggregate keeps the suite's id and label, so its verdict line and FAIL_ORDER slot are the old ones
    assert 'job "$id" 0 "$deps" "$label" shard_agg' in GATE
    # the reorder only permutes registered jobs: it never adds or drops one
    assert '[ -n "${JS[$id]:-}" ] && [ -z "${_seen[$id]:-}" ] && { _order+=("$id"); _seen[$id]=1; }' in GATE
    assert 'for id in "${FIRST[@]}" "${ORDER[@]}"; do' in GATE


COLLECT = """orchestrator/tests/test_a.py::test_one
orchestrator/tests/test_a.py::test_two[x::y]
orchestrator/tests/sub/test_b.py::TestB::test_three
orchestrator/tests/test_c.py::test_four

4 tests collected in 0.10s
"""


def test_plan_puts_every_collected_file_in_exactly_one_shard_in_collection_order():
    files, selected = gs.collected_files(COLLECT)
    assert files == ["orchestrator/tests/test_a.py", "orchestrator/tests/sub/test_b.py", "orchestrator/tests/test_c.py"]
    assert selected == 4
    for n in (1, 2, 3, 5):
        shards = gs.plan(files, n, {"orchestrator/tests/test_c.py": 50.0})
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


def test_real_pytest_shards_match_one_collection_and_a_dropped_file_fails(tmp_path):
    pkg = tmp_path / "proj" / "tests"
    pkg.mkdir(parents=True)
    for i in range(5):
        (pkg / f"test_m{i}.py").write_text(
            "import pytest\n"
            f"@pytest.mark.parametrize('v', range({i + 1}))\n"
            "def test_v(v):\n    assert v >= 0\n"
            "def test_skip():\n    pytest.skip('x')\n", encoding="utf-8")
    proj = tmp_path / "proj"
    run = lambda *a: subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *a],
                                    cwd=proj, capture_output=True, text=True)
    col = run("tests", "-k", "not m4", "--collect-only")
    files, selected = gs.collected_files(col.stdout)
    assert selected == 1 + 2 + 3 + 4 + 4 and len(files) == 4         # -k deselects test_m4 entirely
    shards = gs.plan(files, 3, {})
    results = [run(*s, "-k", "not m4") for s in shards]
    code, line = gs.summarize(selected, [r.returncode for r in results], [r.stdout for r in results])
    assert code == 0, line
    assert line.startswith("10 passed, 4 skipped")
    dropped = [run(*s[1:], "-k", "not m4") if s and len(s) > 1 else run(*s, "-k", "not m4") for s in shards]
    assert gs.summarize(selected, [r.returncode for r in dropped], [r.stdout for r in dropped])[0] == 1
