"""T-2123 (owner 28-29 Oct 2026: "only mandatory tests; remove Playwright and browser/mobile testing after deploy; gates
and release under minutes; industry standard").

* The release gate is the change-impact gate: scripts/hotfix_plan.py impact() selects the tests a change reaches
  (Python import graph, web vitest by import, the always-run safety list; integrity and collector lists on their
  triggers; a file no test reaches runs its whole area suite); T-2307: the Playwright browser set runs on a change to
  what the browser draws, never otherwise.
* The post-deploy check (scripts/post_deploy_check.py) is container health + key HTTP reads, and the one writer of
  good-history.txt.
* The full suite runs nightly as a report (scripts/nightly_report.py files the failures as tickets).
Each test fails on the old behaviour (the full suite per release, the browser smoke after every deploy).
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hp = _load("hotfix_plan_t2123", ROOT / "scripts" / "hotfix_plan.py")
pdc = _load("post_deploy_check_t2123", ROOT / "scripts" / "post_deploy_check.py")
nr = _load("nightly_report_t2123", ROOT / "scripts" / "nightly_report.py")

ALWAYS = """safety core/broker/tests/test_safe.py
integrity core/ideas/tests/test_store_integrity.py
collector core/collector/tests/test_restart.py
"""
TREE = {
    "core/ideas/__init__.py": "",
    "core/ideas/core.py": "X = 1\n",
    "core/ideas/api.py": "from ideas.core import X\n",
    "core/ideas/lonely.py": "Y = 2\n",
    "core/ideas/tests/test_api.py": "import ideas.api\n",
    "core/ideas/tests/test_other.py": "def test_x(): pass\n",
    "core/ideas/tests/test_store_integrity.py": "",
    "core/collector/__init__.py": "",
    "core/collector/collector.py": "",
    "core/collector/tests/test_restart.py": "",
    "core/broker/src/__init__.py": "",
    "core/broker/tests/test_safe.py": "",
    "core/web/lib/format.js": "export const f = 1;\n",
    "core/web/components/Orphan.jsx": "export default 1;\n",
    "core/web/tests/format.test.js": "import {f} from '../lib/format.js';\n",
    "core/web/tests/e2e/page.spec.ts": "await page.goto('/');\n",
    "core/config/thing.yaml": "a: 1\n",
    "core/ideas/tests/test_thing_config.py": "open('core/config/thing.yaml')\n",
    "tests/impact-always.txt": ALWAYS,
    "tests/ops/test_guard.py": "",
}


def fs(tree=TREE):
    def read(p):
        return tree.get(p, "")

    def listdir(prefix, suffixes):
        return sorted(f for f in tree if f.startswith(prefix) and PurePosixPath(f).suffix in suffixes)
    return read, listdir


def plan(changed, diff="", guards=()):
    read, listdir = fs()
    return hp.impact(changed, read, listdir, diff, guards)


def test_a_python_change_selects_the_tests_that_import_it_through_the_graph_and_the_safety_list():
    r = plan(["core/ideas/core.py"])
    assert r["areas"] == ["ideas"]
    # test_api reaches core through api (transitive); test_other does not; safety always; integrity/collector not
    assert r["pytest"] == {"core": ["ideas/tests/test_api.py"], "core/broker": ["tests/test_safe.py"]}
    assert r["always"] == {"safety": 1, "integrity": 0, "collector": 0, "routes": 0}   # T-4154: no route line in the diff
    assert r["full"] == []


def test_a_file_no_test_reaches_runs_its_whole_area_suite():
    r = plan(["core/ideas/lonely.py"])
    assert set(r["pytest"]["core"]) >= {"ideas/tests/test_api.py", "ideas/tests/test_other.py"}
    assert any("no test reaches core/ideas/lonely.py" in why for why in r["full"])


def test_a_web_change_runs_its_vitest_files_and_the_browser_set():
    r = plan(["core/web/lib/format.js", "core/web/tests/e2e/page.spec.ts"])
    assert r["vitest"] == ["tests/format.test.js"] and r["vitest_all"] is False
    assert "e2e" not in json.dumps(r["vitest"])   # a spec is never a Vitest file
    # T-2307 (owner 29 Oct 2026): the Playwright browser set (the config's one list) runs on a change to what the browser
    # draws: web code, a browser spec, the UI tokens; old code: never selected
    assert r["playwright"] == "core/web/playwright.config.ts" and not r["skipped"]
    assert plan(["core/web/tests/e2e/page.spec.ts"])["playwright"] == "core/web/playwright.config.ts"
    assert plan(["core/config/ui/layout.json"])["playwright"] == "core/web/playwright.config.ts"
    assert plan(["core/web/components/Orphan.jsx"])["vitest_all"] is True     # unreached: every vitest file runs


def test_a_vitest_only_or_a_non_web_change_never_runs_the_browser_set():
    for changed in (["core/web/tests/format.test.js"], ["core/ideas/core.py"], ["core/config/thing.yaml"]):
        r = plan(changed)
        assert r["playwright"] == "", changed
        assert any("Playwright browser set" in s for s in r["skipped"]), changed


def test_the_gate_runs_the_browser_set_on_its_own_built_copy_of_the_client():
    impact = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    body = impact.split("set -uo pipefail", 1)[1]
    assert 'pw="$(get PLAYWRIGHT)"' in body
    job = body[body.index('if [ -n "$pw" ]; then\n  # T-2307'):body.index('if [ -n "$vit" ]; then\n  if [ "$vit" = ALL ]')]
    assert 'cp -a "$S/core/web" "$P/core/web"' in job and "./node_modules/.bin/next build" in job
    assert '"$S/scripts/client-e2e.sh"' in job and 'spec "$(job_est browser 180)" browser' in job
    # the plan prints the line the gate reads
    out = (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")
    assert "print(f\"PLAYWRIGHT\\t{r['playwright']}\")" in out
    assert hp.BROWSER_CONFIG == "core/web/playwright.config.ts" and (ROOT / hp.BROWSER_CONFIG).is_file()
    assert "export const BROWSER_SET" in (ROOT / hp.BROWSER_CONFIG).read_text(encoding="utf-8")


def test_a_config_change_runs_the_tests_that_name_the_file():
    r = plan(["core/config/thing.yaml"])
    assert "ideas/tests/test_thing_config.py" in r["pytest"]["core"] and r["areas"] == ["config"]


def test_integrity_runs_on_a_schema_change_and_collector_continuity_on_capture_code():
    assert plan(["core/ideas/core.py"], diff="+    CREATE TABLE ideas (id)\n")["always"]["integrity"] == 1
    r = plan(["core/collector/collector.py"])
    assert r["always"]["collector"] == 1 and "collector/tests/test_restart.py" in r["pytest"]["core"]


def test_the_guard_manifest_entries_are_left_to_the_runner():
    r = plan(["core/ideas/core.py"], guards=("core/broker/tests/test_safe.py",))
    assert "core/broker" not in r["pytest"]


def test_the_always_run_list_names_real_tests():
    lists = hp.read_always((ROOT / "tests" / "impact-always.txt").read_text(encoding="utf-8"))
    assert lists["safety"] and lists["integrity"] and lists["collector"]
    for kind, paths in lists.items():
        for p in paths:
            assert (ROOT / p).exists(), f"{kind}: {p}"
    assert any("mcp_credential_allowlist" in p for p in lists["safety"])   # read-only Kite: place/modify/cancel refused


def test_the_release_gate_is_the_change_impact_gate_and_the_full_suite_is_the_nightly_report():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    gate = mm[mm.index("    'gate' {"):mm.index("    'nightly' {")]
    assert "if (-not $full) { $gateArgs += '--impact' }" in gate and "InWsl 'scripts/run-gate.sh' $gateArgs" in gate
    nightly = mm[mm.index("    'nightly' {"):mm.index("    'guards' {")]
    assert "nightly_report.py" in nightly and "exit 0   # a report" in nightly and "MarketHours" in nightly
    run_gate = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")
    assert '[ "$MODE" = impact ] || python3 "$REPO/scripts/market_hours_guard.py"' in run_gate
    assert 'bash scripts/impact-gate.sh "$ref"' in run_gate
    impact = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    # T-2307: the one browser job (the kept set) and no other Playwright or build step
    body = impact.split("set -uo pipefail", 1)[1]
    assert body.count("client-e2e.sh") == 1 and body.count(".bin/next build") == 1
    assert 'echo "RELEASE GATE PASSED for $sha8' in impact   # the evidence line the deploy reads (DeployEvidence.ps1)


# ---------------------------------------------------------------- the post-deploy check
ROWS = {"web": {"health_reads": ["/api/shell/machine"]}, "jobs": {"health_reads": []},
        "ideas": {"health_reads": ["/api/ideas/health/ready"]}}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_the_check_passes_when_every_container_is_healthy_and_every_read_answers_after_warm_up():
    calls = {"n": 0}

    def get(url):
        if url.endswith("/health/ready"):
            calls["n"] += 1
            return (503, None) if calls["n"] < 3 else (200, {"ready": True})
        return 200, {"build": "abcdef12"}
    clock = Clock()
    r = pdc.check(["web", "ideas", "jobs"], "http://x", "p", "abcdef12", 60, ROWS, get=get,
                  health=lambda n: "healthy", clock=clock, sleep=clock.sleep)
    assert r["ok"] and calls["n"] == 3


def test_the_check_fails_on_an_unhealthy_container_or_a_wrong_build_stamp():
    clock = Clock()
    r = pdc.check(["jobs"], "http://x", "p", "abcdef12", 9, ROWS, get=lambda u: (200, {}),
                  health=lambda n: "unhealthy", clock=clock, sleep=clock.sleep)
    assert not r["ok"] and "p-jobs is unhealthy" in r["problems"]["jobs"]
    clock = Clock()
    r = pdc.check(["web"], "http://x", "p", "abcdef12", 9, ROWS, get=lambda u: (200, {"build": "99999999"}),
                  health=lambda n: "healthy", clock=clock, sleep=clock.sleep)
    assert not r["ok"] and "build stamp is 99999999" in r["problems"]["web"]


def test_the_check_reads_the_key_reads_of_the_deployed_commit():
    """T-2508 R2: a rollback to a commit from before the web address rename checks that commit's own health_reads."""
    old = {"services": [{"name": "ideas", "health_reads": ["/mia-backend/orchestrator/health/ready"]}]}

    class Out:
        returncode, stdout = 0, json.dumps(old)
    asked = []
    rows = pdc.services_rows(ROOT, "abcdef12", show=lambda ref: asked.append(ref) or Out())
    assert asked == ["abcdef12:deploy/docker/services.json"]
    assert rows["ideas"]["health_reads"] == ["/mia-backend/orchestrator/health/ready"]

    class Missing:
        returncode, stdout = 128, ""
    here = pdc.services_rows(ROOT, "abcdef12", show=lambda ref: Missing())
    assert here["ideas"]["health_reads"] == ["/api/ideas/health/ready"]   # unknown commit: this checkout's list
    assert pdc.services_rows(ROOT)["ideas"]["health_reads"] == ["/api/ideas/health/ready"]


def test_the_check_writes_one_attempt_folder_and_the_rollback_history_only_for_a_passed_live_check(tmp_path):
    hist = tmp_path / "local-data" / "deploy-smoke" / "good-history.txt"
    hist.parent.mkdir(parents=True)
    hist.write_text("aaaa1111\nbbbb2222\n", encoding="utf-8")
    prod = "http://127.0.0.1:4000"
    pdc.record(tmp_path, "cccc3333dd", prod, prod, {"ok": False}, "t")
    assert hist.read_text().split() == ["aaaa1111", "bbbb2222"]               # a failed check is not good
    pdc.record(tmp_path, "eeee5555", "http://127.0.0.1:3000", prod, {"ok": True}, "t")
    assert hist.read_text().split() == ["aaaa1111", "bbbb2222"]               # the dev stack is not the live stack
    folder = pdc.record(tmp_path, "bbbb2222", prod, prod, {"ok": True}, "t")
    assert hist.read_text().split() == ["bbbb2222", "aaaa1111"]               # newest first, no duplicate
    assert (tmp_path / "local-data" / "deploy-smoke" / "latest.txt").read_text().strip() == str(folder)
    assert "exit\t0" in (folder / "attempt.txt").read_text()


def test_every_deploy_path_runs_the_http_check_and_no_browser_smoke():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    body = mm[mm.index("function DeployWithSmoke"):mm.index("switch ($Command)")]
    assert "PostDeployCheck $sha $service $stamp $aiWasRunning" in body and "post-deploy-smoke.sh" not in body
    assert "post_deploy_check.py" in mm[mm.index("function PostDeployCheck"):mm.index("function Deploy(")]
    runner = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "post-deploy-smoke.sh" not in runner and "post_deploy_check.py" in runner
    assert not (ROOT / "scripts" / "hotfix-check.sh").exists()   # T-3802: the hotfix lane is retired
    rows = {s["name"]: s for s in json.loads((ROOT / "deploy" / "docker" / "services.json").read_text())["services"]}
    assert rows["web"]["health_reads"][0] == "/api/shell/machine" and all("health_reads" in r for r in rows.values())


# ---------------------------------------------------------------- the nightly report
def test_the_nightly_report_files_one_ticket_per_failed_suite_and_notes_a_repeat(tmp_path):
    log = tmp_path / "gate.log"
    log.write_text("[PASS] server — 10 passed\n[FAIL] client e2e\n[FAIL] orchestrator+replay — 2 failed\n"
                   "RELEASE GATE FAILED for abcdef12: client-e2e\nEXIT=1\n", encoding="utf-8")
    calls = []

    def tasks(root, args):
        calls.append(args)
        return 0, "added T-9001" if args[0] == "add" else "updated"
    known = {"[nightly] orchestrator+replay failed": "T-5"}
    r = nr.report(tmp_path, "abcdef1234", 1, log, now=datetime(2026, 10, 29, 21, tzinfo=timezone.utc),
                  tasks=tasks, open_ticket=lambda root, key: known.get(key))
    assert r["failed"] == ["client e2e", "orchestrator+replay"]
    assert calls[0][:5] == ["add", "--owner", "Claude", "--title", "[nightly] client e2e failed"]
    assert calls[1][:2] == ["update", "T-5"] and r["tickets"] == ["T-9001", "T-5"]
    assert "FAILED (2 suite(s))" in Path(r["file"]).read_text(encoding="utf-8")


def test_a_green_night_files_nothing_and_a_crashed_gate_is_never_green(tmp_path):
    ok = tmp_path / "ok.log"
    ok.write_text("RELEASE GATE PASSED for abcdef12 — safe\nEXIT=0\n", encoding="utf-8")
    assert nr.report(tmp_path, "abcdef12", 0, ok, tasks=lambda *a: (0, ""), open_ticket=lambda *a: None)["failed"] == []
    assert nr.failed_suites("", 1) == ["gate run (no verdict line; see the gate log)"]


def test_fixture_sample_projects_are_never_selected_as_tests():
    """29 Oct gate: ai/tests/fixtures/bugfix* (sample projects broken on purpose, skipped by pytest norecursedirs in
    the full gate) were selected and failed the release gate."""
    tree = {**TREE, "ai/src/aiad/__init__.py": "", "ai/src/aiad/core.py": "",
            "ai/tests/test_core.py": "import aiad.core\n",
            "ai/tests/fixtures/bugfix/chunks/test_listutil.py": "def test_broken(): assert False\n",
            "tests/fixtures/sample/test_x.py": "def test_broken(): assert False\n"}
    read, listdir = fs(tree)
    r = hp.impact(["ai/src/aiad/core.py"], read, listdir, "", ())
    picked = [f for files in r["pytest"].values() for f in files]
    assert not [f for f in picked if "fixtures" in f], picked


def test_a_node_test_the_change_deleted_is_not_queued():
    # 29 Oct night: T-1935 deleted core/tests/test_desk_review_closed_tracker.js and the release gate tried to run it
    tree = {**TREE, "core/tests/test_kept.js": "require('x')\n"}
    read, listdir = fs(tree)
    r = hp.impact(["core/tests/test_gone.js", "core/tests/test_kept.js"], read, listdir, "", ())
    assert r["node"] == ["core/tests/test_kept.js"]


def test_a_windows_script_test_the_change_deleted_is_not_queued():
    # 30 Oct night: T-2315 deleted deploy/docker/tests/Test-GateImages.ps1 and the gate tried to run it
    kept = hp.PS_TESTS + "Test-Kept.ps1"
    tree = {**TREE, kept: "Write-Host ok\n"}
    read, listdir = fs(tree)
    r = hp.impact([hp.PS_TESTS + "Test-Gone.ps1", kept], read, listdir, "", ())
    assert r["ps"] == [kept]
