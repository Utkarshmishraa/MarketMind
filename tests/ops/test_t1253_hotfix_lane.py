"""T-1253: the market-hours hotfix lane's rules (scripts/hotfix_plan.py) and the faster full gate's scheduling.

Owner, 22 Oct 2026: "keep one light weight hotfix pipeline in place always for market hour fix and also improve
performance of gates". The lane may deploy one service after a changed-area gate; these tests pin what it refuses and
which checks it selects, and that the gate's speed-ups changed only the start order and slot counts, never the tests."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan", ROOT / "scripts/hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)
GATE = (ROOT / "scripts/release-gate.sh").read_text(encoding="utf-8")
CHECK = (ROOT / "scripts/hotfix-check.sh").read_text(encoding="utf-8")
MM = (ROOT / "scripts/mm.ps1").read_text(encoding="utf-8")


# ---------------------------------------------------------------- refusal rules
def test_one_service_change_with_docs_and_its_tests_is_allowed():
    changed = ["core/trades/api.py", "core/trades/tests/test_api.py", "docs/BOARD.md", "docs/board.json"]
    assert hp.refusals("trades", changed) == []


def test_more_than_one_service_is_refused():
    r = hp.refusals("trades", ["core/trades/api.py", "core/market_data/api.py"])
    assert any("touches 2 services" in x for x in r)


def test_a_change_in_another_service_than_named_is_refused():
    assert any("not trades" in x for x in hp.refusals("trades", ["core/broker/src/app.py"]))


def test_the_desk_logic_is_a_web_file():
    # T-1745: the Desk's shared modules moved from the ideas folder into core/web; a change there is a web hotfix
    assert hp.services_of("core/web/lib/desk-logic/alerts-fx.js") == {"web"}
    assert any("not ideas" in x for x in hp.refusals("ideas", ["core/web/lib/desk-logic/alerts-fx.js"]))


def test_compose_deploy_and_dependency_files_are_refused():
    for f, why in [("deploy/docker/compose.yaml", "deploy"), ("core/web/package-lock.json", "dependency lock"),
                   ("core/requirements/runtime.lock.txt", "dependency"), ("core/deploy/systemd/x.service", "deploy")]:
        assert any(why in x for x in hp.refusals("web" if "web" in f else "ideas", [f])), f


def test_schema_migrations_are_refused_by_file_and_by_diff():
    assert any("schema migration" in x for x in hp.refusals("trades", ["core/trades/personal_migrations.py"]))
    assert any("schema migration" in x for x in hp.refusals("broker", ["core/broker/migrations/003_x.sql"]))
    diff = "+++ b/core/trades/store.py\n+    conn.execute('ALTER TABLE trades ADD COLUMN x')\n"
    assert any("schema change" in x for x in hp.refusals("trades", ["core/trades/store.py"], diff))
    # a test that creates a table in a temp database is not a schema change of the service
    assert hp.refusals("trades", ["core/trades/tests/test_migrations_x.py"], "") == []


def test_risk_and_shared_config_and_shared_code_are_refused():
    assert any("risk limits" in x for x in hp.refusals("ideas", ["core/config/risk.yaml"]))
    assert any("shared MIA code" in x for x in hp.refusals("ideas", ["core/kite_limiter.py"]))
    assert any("shared MIA code" in x for x in hp.refusals("ideas", ["core/shared/observability/log.py"]))


def test_capture_and_unknown_services_are_refused():
    assert any("captures market data" in x for x in hp.refusals("collector", ["core/collector/x.py"]))
    assert any("captures market data" in x for x in hp.refusals("jobs", ["core/jobs/loop.py"]))
    assert any("not a hotfix service" in x for x in hp.refusals("ai", ["ai/src/aiad/x.py"]))
    assert any("no changed files" in x for x in hp.refusals("web", []))


CAPTURE_LINE = "market-data captures market data; it is not rebuilt in market hours (T-1130)"


def test_t2208_market_data_without_the_owner_reason_keeps_the_refusal_plus_one_line_naming_the_flag():
    r = hp.refusals("market-data", ["core/market_data/chain.py"])
    assert r[0] == CAPTURE_LINE   # word for word
    assert len(r) == 2 and "-OwnerReason" in r[1] and "market-data" in r[1]


def test_t2208_market_data_with_the_owner_reason_is_planned_with_its_own_tests():
    assert hp.EMERGENCY == ("market-data",)
    changed = ["core/market_data/chain.py", "core/market_data/tests/test_chain.py", "docs/BOARD.md"]
    assert hp.refusals("market-data", changed, owner_approved=True) == []
    files = {"core/market_data/tests/test_chain.py": "from market_data.chain import x\n",
             "core/market_data/tests/test_other.py": "import json\n", "tests/ops/test_t1253_hotfix_lane.py": ""}
    read = lambda p: files.get(p, "")   # noqa: E731
    ls = lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf))   # noqa: E731
    assert "refused" in hp.plan("market-data", changed, read, ls, "")   # without the reason: refused as before
    res = hp.plan("market-data", changed, read, ls, "", owner_approved=True)
    assert "refused" not in res and res["run_dir"] == "core" and res["pytest"] == ["market_data/tests/test_chain.py"]


def test_t2208_the_owner_reason_lifts_no_other_rule():
    for changed, why in ((["core/market_data/x.py", "core/config/risk.yaml"], "shared config"),
                         (["core/market_data/x.py", "core/ideas/y.py"], "touches 2 services"),
                         (["core/market_data/x.py", "deploy/docker/compose.yaml"], "deploy")):
        assert any(why in x for x in hp.refusals("market-data", changed, owner_approved=True)), changed
    # a change outside market-data's own files is refused even with the reason
    assert any("not market-data" in x for x in hp.refusals("market-data", ["core/broker/src/app.py"], owner_approved=True))


def test_t2208_jobs_and_the_collector_stay_refused_with_the_owner_reason():
    for svc, f in (("jobs", "core/jobs/loop.py"), ("collector", "core/collector/x.py")):
        r = hp.refusals(svc, [f], owner_approved=True)
        assert r[0] == f"{svc} captures market data; it is not rebuilt in market hours (T-1130)"
        assert any("market-data only" in x for x in r)
        assert not any("-OwnerReason '" in x for x in hp.refusals(svc, [f]))   # no flag hint where it cannot help


def test_t2208_the_cli_and_the_runner_pass_the_owner_approval(tmp_path):
    (tmp_path / "core/market_data/tests").mkdir(parents=True)
    (tmp_path / "core/market_data/tests/test_chain.py").write_text("from market_data.chain import x\n", encoding="utf-8")
    (tmp_path / "changed.txt").write_text("core/market_data/chain.py\n", encoding="utf-8")
    args = ["plan", "--root", str(tmp_path), "--service", "market-data", "--changed", str(tmp_path / "changed.txt"),
            "--off-market"]
    assert hp.main(args) == 3
    assert hp.main(args + ["--owner-approved"]) == 0
    assert 'OWNER=(); [ "${3:-}" = "--owner-approved" ] && OWNER=(--owner-approved)' in CHECK
    assert '"${OFF[@]}" "${OWNER[@]}" >"$OUT/plan.txt"' in CHECK
    hot = MM[MM.index("'hotfix' {"):MM.index("'dev' {")]
    assert "TakeOption $Rest '-OwnerReason'" in hot and "Get-MmEmergencyHotfix" in hot
    assert "if ($em.Lane) { $checkArgs += '--owner-approved'" in hot
    # the old refusal line stays word for word
    assert ('Say "hotfix REFUSED for $sha ($service): it waits for $(FreezeEnd) and the full gate (mm gate, then mm '
            'deploy)"; exit 3') in hot
    assert "feed-up" not in hot and "DeployCollector" not in hot   # the collector's project is never touched


# ---------------------------------------------------------------- python selection
TESTS = {
    "ideas/tests/test_risk_gate.py": "from orchestrator.risk_gate import evaluate\n",
    "ideas/tests/test_other.py": "import json\n",
    "ideas/tests/test_mod_import.py": "from orchestrator import picks\n",
    "ideas/tests/test_contract_validity.py": "import json\n",
    "ideas/tests/test_t262_monitor_load.py": "import pytest\nfrom orchestrator.risk_gate import x\n"
                                                    "pytestmark = pytest.mark.timing\n",
}


def test_an_off_market_hotfix_of_a_backtest_input_plans_with_a_rebuild_note():
    """T-1358 / T-2269: off-market, a hotfix that changes a backtest fingerprint file is planned as usual and carries
    one note (the refusal inside the change freeze: tests/ops/test_t2269_backtest_freeze.py)."""
    files = {f"core/{k}": v for k, v in TESTS.items()}
    files[hp.GATE_STORE] = (ROOT / hp.GATE_STORE).read_text(encoding="utf-8")
    files["core/ideas/tests/test_lifecycle.py"] = "from ideas.ideas import lifecycle\n"
    read = lambda p: files.get(p, "")   # noqa: E731
    ls = lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf))   # noqa: E731
    inputs = hp.backtest_inputs(read)
    assert "core/ideas/ideas/lifecycle.py" in inputs and "core/ideas/ideas/policy.py" not in inputs
    res = hp.plan("ideas", ["core/ideas/ideas/lifecycle.py"], read, ls, "", held=False)
    assert "refused" not in res
    assert len(res["warn"]) == 1 and "core/ideas/ideas/lifecycle.py" in res["warn"][0]
    assert hp.plan("ideas", ["core/ideas/risk_gate.py"], read, ls, "")["warn"] == []


def test_the_hotfix_check_prints_the_backtest_warning_and_never_stops_on_it():
    line = next(ln for ln in CHECK.splitlines() if "(get WARN)" in ln)
    assert 'say "[hotfix-check] WARNING: $w"' in line and "exit" not in line and "fail" not in line


def test_python_selects_importing_tests_changed_tests_and_contract_tests():
    chosen, unc = hp.select_python("ideas", ["core/ideas/risk_gate.py", "core/ideas/picks.py"], TESTS)
    assert unc == []
    assert chosen == ["ideas/tests/test_contract_validity.py", "ideas/tests/test_mod_import.py",
                      "ideas/tests/test_risk_gate.py", "ideas/tests/test_t262_monitor_load.py"]
    assert "ideas/tests/test_other.py" not in chosen


def test_python_source_without_a_test_is_uncovered_and_refused_by_plan():
    _, unc = hp.select_python("ideas", ["core/ideas/lonely.py"], TESTS)
    assert unc == ["core/ideas/lonely.py"]
    files = {f"core/{k}": v for k, v in TESTS.items()}
    res = hp.plan("ideas", ["core/ideas/lonely.py"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre)))
    assert "refused" in res and "no test reaches" in res["refused"][0]


def test_plan_runs_timing_files_separately_and_always_adds_the_ops_guards():
    files = {f"core/{k}": v for k, v in TESTS.items()}
    files.update({"tests/ops/test_t929_gate_selection_guard.py": "", "tests/ops/test_t1253_hotfix_lane.py": "",
                  "tests/ops/test_unrelated.py": ""})
    res = hp.plan("ideas", ["core/ideas/risk_gate.py"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf)), "")
    assert res["run_dir"] == "core"
    assert "ideas/tests/test_t262_monitor_load.py" in res["pytest_timing"]
    assert "ideas/tests/test_t262_monitor_load.py" not in res["pytest"]
    assert res["ops"] == ["tests/ops/test_t1253_hotfix_lane.py", "tests/ops/test_t929_gate_selection_guard.py"]
    assert "pages" not in res and "e2e" not in res   # T-2123: no browser smoke or Playwright in the release path


def test_the_plan_reads_the_timing_marker_of_the_real_files():
    # T-1709: the serial-phase files are the ones marked `pytest.mark.timing` (no hand-kept TIMING list in the gate)
    real = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("core/ideas/tests/test_t530_loop_stall.py",
                                                                "core/ideas/tests/test_t413_kite_limiter_shared.py")}
    # T-1541: the limiter test moved to an injected clock and left the timing phase
    assert hp.timing_files(real) == {"core/ideas/tests/test_t530_loop_stall.py"}
    assert "TIMING=(" not in GATE


# ---------------------------------------------------------------- web selection
WEB = {
    "app/layout.jsx": "import Shell from '@/components/Shell';\n",
    "app/personal-trades/page.jsx": "import TradesTable from '../../components/trades/TradesTable';\n",
    "app/news/page.jsx": "import NewsList from '@/components/NewsList';\n",
    "components/trades/TradesTable.jsx": "import {fmt} from '@/lib/format';\n",
    "components/NewsList.jsx": "export default function NewsList() {}\n",
    "components/Shell.jsx": "export default function Shell() {}\n",
    "components/Orphan.jsx": "export default function Orphan() {}\n",
    "lib/format.js": "export const fmt = 1;\n",
    "tests/format.test.js": "import {fmt} from '../lib/format.js';\n",
}


def test_web_unit_tests_are_reached_through_imports_and_no_playwright_spec_is_selected():
    vit, unc = hp.select_web(["core/web/lib/format.js"], WEB)
    assert unc == [] and vit == ["tests/format.test.js"]
    assert hp.select_web(["core/web/tests/e2e/news.spec.ts"], WEB) == ([], [])   # T-2123: specs run nightly only


def test_web_file_no_unit_test_reaches_runs_every_vitest_file_instead_of_a_refusal():
    _, unc = hp.select_web(["core/web/components/Orphan.jsx"], WEB)
    assert unc == ["core/web/components/Orphan.jsx"]
    files = {f"core/web/{k}": v for k, v in WEB.items()}
    res = hp.plan("web", ["core/web/components/Orphan.jsx"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf)))
    assert "refused" not in res and res["vitest_all"] is True


# ---------------------------------------------------------------- the lane's runner and the command
def test_runner_is_low_priority_and_records_evidence():
    assert "LOW=(nice -n 15); command -v ionice >/dev/null 2>&1 && LOW+=(ionice -c 3)" in CHECK
    assert 'JOBS="${HOTFIX_JOBS:-$(source "$REPO/scripts/heavy-run.sh" && heavy_freeze_jobs)}"' in CHECK   # T-2384
    # T-1253: the parts are balanced by the gate's per-file seconds, and every selected file still runs
    assert 'gate_shards.py" plan --files "$WORK/pyt.txt" --shards "$JOBS"' in CHECK
    assert "local-data/deploy-smoke/hotfix/" in CHECK and "log.tsv" in CHECK
    assert "next build" not in CHECK.replace("no next build", "") and "client-e2e.sh" not in CHECK   # T-2123
    assert "market_hours_guard.py\" --json" in CHECK and "15:45" not in CHECK
    assert 'row REFUSED; exit 3' in CHECK
    assert "'hotfix' {" in MM and "hotfix-check.sh" in MM
    assert "DeployWithSmoke $sha $service -HotfixEvidence $evidence" in MM


def test_t1253_ops_node_and_vitest_run_in_the_parallel_phase_and_timing_files_stay_serial():
    """29 Oct: ideas 139 s / trades 121 s: the ops guards (24 s) ran last on their own after the timing files. Now
    they start with the Python parts (as scripts/impact-gate.sh), and the timing files still run one process each, one
    after the other, once everything else of the lane has finished. Every plan key is still run."""
    body = CHECK[CHECK.index("T_PAR=$(date +%s)"):CHECK.index("secs=$(( $(date +%s) - T0 ))")]
    lines = body.splitlines()
    barrier = lines.index("wait")   # the one barrier between the parallel phase and the timing files
    assert lines.count("wait") == 1
    before, after = "\n".join(lines[:barrier]), "\n".join(lines[barrier + 1:])
    for job in ('check "pytest $SERVICE part $k"', 'check "ops guards', 'check "desk node tests"',
                'check "mia-client vitest (all files)"', 'check "mia-client vitest (${#VIT[@]} files)"'):
        line = next(ln for ln in lines[:barrier] if job in ln)
        assert line.rstrip().endswith(("&", "& fi")), line   # started in the background, before the barrier
    assert "node --check" in before
    timing = [ln for ln in lines[barrier + 1:] if '"${PYTT[@]}"' in ln]
    assert len(timing) == 1 and '"${PYCMD[@]}" "$f"' in timing[0] and not timing[0].rstrip().endswith("&")
    assert 'check "' not in after.replace(timing[0], "")   # nothing else runs beside the timing files
    for key in ("PYTEST", "PYTEST_TIMING", "NODE", "JSCHECK", "VITEST", "OPS"):   # no plan key is dropped
        assert f"$(get {key})" in CHECK
    assert '"${DUR[@]}"' in before and '"${DUR[@]}"' in after   # the evidence names the slowest tests


# ---------------------------------------------------------------- the faster full gate
def test_gate_speedups_change_only_order_and_slots():
    # one archive of the commit, extracted once (owner 24 Oct 2026: web/ is a hard-link copy of src/)
    assert GATE.count('archive "$COMMIT"') == 1 and 'archive "$COMMIT" | tar -x -C "$WORK"' in GATE
    assert 'cp -al "$WORK/." "$WEB/"' in GATE
    # timing files: still one process per file; only the start order (longest first) and the lanes changed
    assert '-m pytest "$f" "$@") >"$log.one.$k" 2>&1' in GATE
    assert '[ "$GATE_MARKET_HOURS" = 1 ] && par=1' in GATE
    assert 'if [ "$GATE_MARKET_HOURS" = 1 ] || [ "${GATE_TIMING_LANES:-2}" = 1 ]; then timing_lane' in GATE

# (the gate's content-keyed Docker build reuse is gone with the build itself, owner 24 Oct 2026:
#  tests/ops/test_t979_gate_docker_images.py covers the COPY-source check that replaced it)


def test_t1253_hotfix_parts_are_balanced_and_keep_every_file(tmp_path):
    """Old: every 2nd file per part (73bb0a41: parts of 140 s and 184 s). New: longest first on the lightest part."""
    import json
    import subprocess
    import sys
    files = [f"ideas/tests/t{i}.py" for i in range(8)]
    (tmp_path / "list.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    (tmp_path / "w.json").write_text(json.dumps({"files": {files[0]: 50, files[2]: 40, files[4]: 30}}), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "gate_shards.py"), "plan", "--files", str(tmp_path / "list.txt"),
                    "--shards", "2", "--out-prefix", str(tmp_path / "p"), "--weights", str(tmp_path / "w.json")], check=True)
    parts = [(tmp_path / f"p.{k}").read_text(encoding="utf-8").split() for k in (1, 2)]
    assert sorted(parts[0] + parts[1]) == sorted(files) and not (tmp_path / "p.expected").exists()
    assert files[0] in parts[0] and files[2] in parts[1] and files[4] in parts[1]   # 50 | 40 + 30, not 50+40+30 | ~1


def test_a_node_test_the_change_deleted_is_not_selected():
    # 29 Oct night gate: T-1935 deleted core/tests/test_desk_review_closed_tracker.js and the gate tried to run it
    present = {"core/tests/test_t389_review.js": "require('../web/lib/desk-logic/desk-review.js')"}
    chosen, _ = hp.select_node(["core/tests/test_desk_review_closed_tracker.js", "core/tests/test_t389_review.js"], present)
    assert chosen == ["core/tests/test_t389_review.js"]


def test_ops_guards_are_picked_by_what_they_test_not_by_their_name():
    # T-2313 (T-2308 review: 12-15 s of every web / server hotfix): the lane's own ops tests always; the memory guard,
    # the AI resource guard and the signal-engine stack guard only when the change touches what they test
    ops = {"tests/ops/test_t1253_hotfix_lane.py": "", "tests/ops/test_t1704_guard_manifest.py": "",
           "tests/ops/test_t929_gate_selection_guard.py": "",
           "tests/ops/test_t1665_memory_guard.py": 'HEAVY = ROOT / "scripts" / "heavy-run.sh"\n',
           "tests/ops/test_ai_resource_guard.py": "import go_no_go\n",
           "tests/ops/test_t867_signal_engine_stack_guard.py": 'CONFTEST = MIA / "collector/tests/conftest.py"\n'
                                                               "from collector import capabilities\n",
           "tests/ops/test_unrelated.py": "scripts/heavy-run.sh\n"}
    files = sorted(ops)
    always = ["tests/ops/test_t1253_hotfix_lane.py", "tests/ops/test_t1704_guard_manifest.py",
              "tests/ops/test_t929_gate_selection_guard.py"]
    assert hp.ops_guards(["core/web/components/Shell.jsx"], files, ops.get) == always
    assert hp.ops_guards(["core/broker/src/routes.py"], files, ops.get) == always
    assert hp.ops_guards(["scripts/heavy-run.sh"], files, ops.get) == sorted(always + ["tests/ops/test_t1665_memory_guard.py"])
    assert hp.ops_guards(["scripts/go_no_go.py"], files, ops.get) == sorted(always + ["tests/ops/test_ai_resource_guard.py"])
    for change in ("core/collector/capabilities.py", "core/collector/tests/conftest.py"):
        assert "tests/ops/test_t867_signal_engine_stack_guard.py" in hp.ops_guards([change], files, ops.get), change
    # a changed ops test always runs; an unreadable candidate runs (fail safe), and so does every candidate without a reader
    assert "tests/ops/test_unrelated.py" in hp.ops_guards(["tests/ops/test_unrelated.py"], files, ops.get)
    assert "tests/ops/test_t1665_memory_guard.py" in hp.ops_guards(["core/web/x.js"], files, lambda f: None)
    assert set(hp.ops_guards(["core/web/x.js"], files)) == set(files) - {"tests/ops/test_unrelated.py"}
    assert set(hp.OPS_ALWAYS) == set(always)
    real = {f: (ROOT / f).read_text(encoding="utf-8") for f in (*always, "tests/ops/test_t1665_memory_guard.py")}
    assert hp.ops_guards(["core/web/app/page.jsx"], sorted(real), real.get) == always   # the real memory guard too


def test_t2884_a_desk_node_test_belongs_to_the_web_image():
    """5 Nov 15:30: a web hotfix with its core/tests/*.js node test was refused as two services (ideas + web)."""
    assert hp.services_of("core/tests/test_desk_view.js") == {"web"}
    assert hp.services_of("core/tests/test_t1601_desk_shared_views.js") == {"web"}
    assert hp.services_of("core/tests/test_something.py") == {"ideas"}   # its Python files stay with ideas


# ---------------------------------------------------------------- T-3376: in-session discipline
BOARD = {"T-9001": "P0 Alerts fire on a stale price", "T-9002": "P1 · Desk drops a live alert",
         "T-9003": "P3 Trades range figures redesign", "T-9004": "P10 not a priority"}
FIX = ("a" * 40, "Desk: keep the live alert (T-9002)\n\nCo-Authored-By: x\n")


def test_t3376_in_session_one_commit_naming_a_p0_or_p1_ticket_on_one_service_is_allowed():
    assert hp.session_refusals("web", ["core/web/lib/x.js", "core/web/tests/x.test.js"], [FIX], BOARD) == []
    p0 = ("b" * 40, "Fix stale price gate T-9001 and note T-9003")   # one urgent ticket named is enough
    assert hp.session_refusals("ideas", ["core/ideas/x.py"], [p0], BOARD) == []


def test_t3376_in_session_more_than_one_commit_is_refused():
    r = hp.session_refusals("ideas", ["core/ideas/x.py"], [FIX, ("c" * 40, "Fix T-9001")], BOARD)
    assert any("one commit since the last good deploy; this is 2" in x for x in r)
    assert any("this is 0" in x for x in hp.session_refusals("ideas", ["core/ideas/x.py"], [], BOARD))


def test_t3376_in_session_a_commit_without_a_p0_p1_ticket_is_refused():
    cosmetic = [("d" * 40, "Trades range figures redesign (T-9003)")]
    r = hp.session_refusals("trades", ["core/trades/a.py"], cosmetic, BOARD)
    assert any("names T-9003, none P0 or P1" in x for x in r)
    r = hp.session_refusals("trades", ["core/trades/a.py"], [("e" * 40, "tweak")], BOARD)
    assert any("names no ticket" in x for x in r)
    for commits in ([("f" * 40, "T-9004")], [("f" * 40, "T-9999 unknown ticket")]):
        assert any("none P0 or P1" in x for x in hp.session_refusals("trades", ["core/trades/a.py"], commits, BOARD))
    # an unreadable board names no P0/P1 ticket: refused (fail closed)
    unreadable = hp.board_titles("{")
    assert any("none P0 or P1" in x for x in hp.session_refusals("web", ["core/web/lib/x.js"], [FIX], unreadable))


def test_t3376_in_session_a_change_that_touches_no_file_of_the_service_is_refused():
    assert any("touches no web file" in x for x in hp.session_refusals("web", ["docs/BOARD.md"], [FIX], BOARD))


def test_t3376_plan_applies_the_rule_only_in_session_and_the_owner_reason_does_not_lift_it():
    changed = ["core/market_data/chain.py", "core/market_data/tests/test_chain.py"]
    files = {"core/market_data/tests/test_chain.py": "from market_data.chain import x\n"}
    read = lambda p: files.get(p, "")   # noqa: E731
    ls = lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf))   # noqa: E731
    two = [FIX, ("c" * 40, "more")]
    held = hp.plan("market-data", changed, read, ls, "", held=True, owner_approved=True, commits=two, tickets=BOARD)
    assert any("this is 2" in x for x in held["refused"])           # T-2208 lifts only the capture refusal
    off = hp.plan("market-data", changed, read, ls, "", held=False, owner_approved=True, commits=two, tickets=BOARD)
    assert "refused" not in off                                      # off-market: the session rule is not used
    ok = hp.plan("market-data", changed, read, ls, "", held=True, owner_approved=True, commits=[FIX], tickets=BOARD)
    assert "refused" not in ok


def test_t3376_the_cli_reads_the_log_and_board_and_fails_closed_without_them(tmp_path):
    import json
    (tmp_path / "core/market_data/tests").mkdir(parents=True)
    (tmp_path / "core/market_data/tests/test_chain.py").write_text("from market_data.chain import x\n", encoding="utf-8")
    (tmp_path / "changed.txt").write_text("core/market_data/chain.py\n", encoding="utf-8")
    board = tmp_path / "board.json"
    board.write_text(json.dumps({"elements": [{"item": {"id": k, "title": v}} for k, v in BOARD.items()]}),
                     encoding="utf-8")
    log = tmp_path / "commits.txt"
    log.write_text(f"{FIX[0]}\x1f{FIX[1]}\x1e\n", encoding="utf-8")
    args = ["plan", "--root", str(tmp_path), "--service", "market-data", "--changed", str(tmp_path / "changed.txt"),
            "--owner-approved"]
    assert hp.main(args + ["--log", str(log), "--board", str(board)]) == 0
    assert hp.main(args) == 3                              # in session with no commit log: refused (fail closed)
    assert hp.main(args + ["--off-market"]) == 0           # off-market: unchanged
    log.write_text(f"{FIX[0]}\x1f{FIX[1]}\x1e\n{'c' * 40}\x1fmore\n\x1e\n", encoding="utf-8")
    assert hp.main(args + ["--log", str(log), "--board", str(board)]) == 3
    assert "log --format='%H%x1f%B%x1e' \"$BASE..$SHA\" >\"$OUT/commits.txt\"" in CHECK
    assert '--log "$OUT/commits.txt" --board "$REPO/docs/board.json"' in CHECK
