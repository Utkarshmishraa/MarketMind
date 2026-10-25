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
    changed = ["mia/trade_tracker/api.py", "mia/trade_tracker/tests/test_api.py", "docs/BOARD.md", "docs/board.json"]
    assert hp.refusals("trades", changed) == []


def test_more_than_one_service_is_refused():
    r = hp.refusals("trades", ["mia/trade_tracker/api.py", "mia/insight_data/api.py"])
    assert any("touches 2 services" in x for x in r)


def test_a_change_in_another_service_than_named_is_refused():
    assert any("not trades" in x for x in hp.refusals("trades", ["mia/server/src/app.py"]))


def test_the_desk_logic_is_a_web_file():
    # T-1745: the Desk's shared modules moved from the decisions folder into mia/web; a change there is a web hotfix
    assert hp.services_of("mia/web/lib/desk-logic/alerts-fx.js") == {"web"}
    assert any("not decisions" in x for x in hp.refusals("decisions", ["mia/web/lib/desk-logic/alerts-fx.js"]))


def test_compose_deploy_and_dependency_files_are_refused():
    for f, why in [("deploy/docker/compose.yaml", "deploy"), ("mia/web/package-lock.json", "dependency lock"),
                   ("mia/requirements/runtime.lock.txt", "dependency"), ("mia/deploy/systemd/x.service", "deploy")]:
        assert any(why in x for x in hp.refusals("web" if "web" in f else "decisions", [f])), f


def test_schema_migrations_are_refused_by_file_and_by_diff():
    assert any("schema migration" in x for x in hp.refusals("trades", ["mia/trade_tracker/personal_migrations.py"]))
    assert any("schema migration" in x for x in hp.refusals("server", ["mia/server/migrations/003_x.sql"]))
    diff = "+++ b/mia/trade_tracker/store.py\n+    conn.execute('ALTER TABLE trades ADD COLUMN x')\n"
    assert any("schema change" in x for x in hp.refusals("trades", ["mia/trade_tracker/store.py"], diff))
    # a test that creates a table in a temp database is not a schema change of the service
    assert hp.refusals("trades", ["mia/trade_tracker/tests/test_migrations_x.py"], "") == []


def test_risk_and_shared_config_and_shared_code_are_refused():
    assert any("risk limits" in x for x in hp.refusals("decisions", ["mia/config/risk.yaml"]))
    assert any("shared MIA code" in x for x in hp.refusals("decisions", ["mia/kite_limiter.py"]))
    assert any("shared MIA code" in x for x in hp.refusals("decisions", ["mia/market_observability/log.py"]))


def test_capture_and_unknown_services_are_refused():
    assert any("captures market data" in x for x in hp.refusals("live-signals", ["mia/signal_engine/x.py"]))
    assert any("captures market data" in x for x in hp.refusals("jobs", ["mia/batch_scheduler/loop.py"]))
    assert any("not a hotfix service" in x for x in hp.refusals("ai", ["aiad/src/aiad/x.py"]))
    assert any("no changed files" in x for x in hp.refusals("web", []))


# ---------------------------------------------------------------- python selection
TESTS = {
    "orchestrator/tests/test_risk_gate.py": "from orchestrator.risk_gate import evaluate\n",
    "orchestrator/tests/test_other.py": "import json\n",
    "orchestrator/tests/test_mod_import.py": "from orchestrator import picks\n",
    "orchestrator/tests/test_contract_validity.py": "import json\n",
    "orchestrator/tests/test_t262_monitor_load.py": "import pytest\nfrom orchestrator.risk_gate import x\n"
                                                    "pytestmark = pytest.mark.timing\n",
}


def test_a_hotfix_of_a_backtest_input_warns_and_still_plans():
    """T-1358: a hotfix that changes a backtest fingerprint file is planned as usual and carries one warning."""
    files = {f"mia/{k}": v for k, v in TESTS.items()}
    files[hp.GATE_STORE] = (ROOT / hp.GATE_STORE).read_text(encoding="utf-8")
    files["mia/orchestrator/tests/test_lifecycle.py"] = "from orchestrator.ideas import lifecycle\n"
    read = lambda p: files.get(p, "")   # noqa: E731
    ls = lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf))   # noqa: E731
    inputs = hp.backtest_inputs(read)
    assert "mia/orchestrator/ideas/lifecycle.py" in inputs and "mia/orchestrator/ideas/policy.py" not in inputs
    res = hp.plan("decisions", ["mia/orchestrator/ideas/lifecycle.py"], read, ls, "")
    assert "refused" not in res
    assert len(res["warn"]) == 1 and "mia/orchestrator/ideas/lifecycle.py" in res["warn"][0]
    assert hp.plan("decisions", ["mia/orchestrator/risk_gate.py"], read, ls, "")["warn"] == []


def test_the_hotfix_check_prints_the_backtest_warning_and_never_stops_on_it():
    line = next(ln for ln in CHECK.splitlines() if "(get WARN)" in ln)
    assert 'say "[hotfix-check] WARNING: $w"' in line and "exit" not in line and "fail" not in line


def test_python_selects_importing_tests_changed_tests_and_contract_tests():
    chosen, unc = hp.select_python("decisions", ["mia/orchestrator/risk_gate.py", "mia/orchestrator/picks.py"], TESTS)
    assert unc == []
    assert chosen == ["orchestrator/tests/test_contract_validity.py", "orchestrator/tests/test_mod_import.py",
                      "orchestrator/tests/test_risk_gate.py", "orchestrator/tests/test_t262_monitor_load.py"]
    assert "orchestrator/tests/test_other.py" not in chosen


def test_python_source_without_a_test_is_uncovered_and_refused_by_plan():
    _, unc = hp.select_python("decisions", ["mia/orchestrator/lonely.py"], TESTS)
    assert unc == ["mia/orchestrator/lonely.py"]
    files = {f"mia/{k}": v for k, v in TESTS.items()}
    res = hp.plan("decisions", ["mia/orchestrator/lonely.py"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre)))
    assert "refused" in res and "no test reaches" in res["refused"][0]


def test_plan_runs_timing_files_separately_and_always_adds_the_ops_guards():
    files = {f"mia/{k}": v for k, v in TESTS.items()}
    files.update({"tests/ops/test_t929_gate_selection_guard.py": "", "tests/ops/test_t1253_hotfix_lane.py": "",
                  "tests/ops/test_unrelated.py": ""})
    res = hp.plan("decisions", ["mia/orchestrator/risk_gate.py"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf)), "")
    assert res["run_dir"] == "mia"
    assert "orchestrator/tests/test_t262_monitor_load.py" in res["pytest_timing"]
    assert "orchestrator/tests/test_t262_monitor_load.py" not in res["pytest"]
    assert res["ops"] == ["tests/ops/test_t1253_hotfix_lane.py", "tests/ops/test_t929_gate_selection_guard.py"]
    assert res["pages"] == ["/dashboard", "/orchestrator", "/backtesting"]


def test_the_plan_reads_the_timing_marker_of_the_real_files():
    # T-1709: the serial-phase files are the ones marked `pytest.mark.timing` (no hand-kept TIMING list in the gate)
    real = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("mia/orchestrator/tests/test_t530_loop_stall.py",
                                                                "mia/orchestrator/tests/test_t413_kite_limiter_shared.py")}
    # T-1541: the limiter test moved to an injected clock and left the timing phase
    assert hp.timing_files(real) == {"mia/orchestrator/tests/test_t530_loop_stall.py"}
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
SPECS = {
    "tests/e2e/trades.spec.ts": "await page.goto('/personal-trades');\n",
    "tests/e2e/trades-q.spec.ts": "await page.goto(`/personal-trades?x=1`);\n",
    "tests/e2e/news.spec.ts": "await page.goto('/news');\n",
    "tests/e2e/newsletter.spec.ts": "await page.goto('/newsletter');\n",
}


def test_web_component_reaches_specs_through_its_page_route_and_unit_tests_through_imports():
    vit, e2e, unc = hp.select_web(["mia/web/lib/format.js"], WEB, SPECS)
    assert unc == []
    assert vit == ["tests/format.test.js"]
    assert e2e == ["tests/e2e/trades-q.spec.ts", "tests/e2e/trades.spec.ts"]
    _, e2e, _ = hp.select_web(["mia/web/components/NewsList.jsx"], WEB, SPECS)
    assert e2e == ["tests/e2e/news.spec.ts"]          # '/news' never matches '/newsletter'


def test_web_layout_change_reaches_every_spec_and_unreached_file_is_uncovered():
    _, e2e, _ = hp.select_web(["mia/web/components/Shell.jsx"], WEB, SPECS)
    assert e2e == sorted(SPECS)
    _, _, unc = hp.select_web(["mia/web/components/Orphan.jsx"], WEB, SPECS)
    assert unc == ["mia/web/components/Orphan.jsx"]


def test_web_plan_refuses_a_shell_wide_change():
    many = {f"tests/e2e/s{i}.spec.ts": "await page.goto('/news');\n" for i in range(hp.E2E_MAX + 1)}
    files = {f"mia/web/{k}": v for k, v in {**WEB, **many}.items()}
    res = hp.plan("web", ["mia/web/components/Shell.jsx"], lambda p: files.get(p, ""),
                  lambda pre, suf: sorted(f for f in files if f.startswith(pre) and f.endswith(suf)))
    assert "refused" in res and "e2e specs" in res["refused"][0]


# ---------------------------------------------------------------- the lane's runner and the command
def test_runner_is_low_priority_records_evidence_and_reminds_of_the_full_gate():
    assert "LOW=(nice -n 15); command -v ionice >/dev/null 2>&1 && LOW+=(ionice -c 3)" in CHECK
    assert 'JOBS="${HOTFIX_JOBS:-$( [ "$(nproc 2>/dev/null || echo 2)" -ge 16 ] && echo 4 || echo 2)}"' in CHECK
    # T-1253: the parts are balanced by the gate's per-file seconds, and every selected file still runs
    assert 'gate_shards.py" plan --files "$WORK/pyt.txt" --shards "$JOBS"' in CHECK
    assert "local-data/deploy-smoke/hotfix/" in CHECK and "log.tsv" in CHECK
    assert "After the freeze end ($(freeze_end)) run the FULL gate" in CHECK   # G9: computed, never a typed 15:45
    assert "market_hours_guard.py\" --json" in CHECK and "15:45" not in CHECK
    assert 'row REFUSED; exit 3' in CHECK
    assert "'hotfix' {" in MM and "hotfix-check.sh" in MM and "After $(FreezeEnd) run the FULL gate" in MM
    assert "DeployWithSmoke $sha $service $pages" in MM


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
    files = [f"orchestrator/tests/t{i}.py" for i in range(8)]
    (tmp_path / "list.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    (tmp_path / "w.json").write_text(json.dumps({"files": {files[0]: 50, files[2]: 40, files[4]: 30}}), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "gate_shards.py"), "plan", "--files", str(tmp_path / "list.txt"),
                    "--shards", "2", "--out-prefix", str(tmp_path / "p"), "--weights", str(tmp_path / "w.json")], check=True)
    parts = [(tmp_path / f"p.{k}").read_text(encoding="utf-8").split() for k in (1, 2)]
    assert sorted(parts[0] + parts[1]) == sorted(files) and not (tmp_path / "p.expected").exists()
    assert files[0] in parts[0] and files[2] in parts[1] and files[4] in parts[1]   # 50 | 40 + 30, not 50+40+30 | ~1
