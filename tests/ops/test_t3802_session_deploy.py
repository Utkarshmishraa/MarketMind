"""T-3802 (owner 17 Nov 2026 07:40-07:45: "Only collector deployment should be blocked in market hours ... Fix and
optimize it."): a gated deploy runs at any time; inside the session hold it restarts only the app services the change
reaches (scripts/hotfix_plan.py session: the import graph, not the image inputs, because every Python image holds all of
core/), never market-data without the owner's written reason (a restart drops the live quote stream) and never the
collector (its change waits for `mm deploy collector` after the session). Jobs restarts like the other services: its
session recorder re-reads the ideas inbox from its log after a restart, so nothing is lost.

Each test fails on the old code: the session plan did not exist and mm.ps1 refused every full deploy, release and full
rollback in the change freeze. Fixed fake sources and a throw-away git repository; nothing starts Docker."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan_t3802", ROOT / "scripts" / "hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
sys.modules["hotfix_plan_t3802"] = hp
_spec.loader.exec_module(hp)
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
SERVICES = {s["name"]: s for s in json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]}

SOURCES = {
    "core/shared/__init__.py": "",
    "core/shared/quotes.py": "X = 1\n",
    "core/shared/observability/log.py": "Y = 1\n",
    "core/ideas/__init__.py": "",
    "core/ideas/board.py": "from shared import quotes\n",
    "core/ideas/rules.py": "Z = 1\n",
    "core/broker/src/__init__.py": "",
    "core/broker/src/app.py": "CONFIG = 'kite_limits.yaml'\n",
    "core/trades/__init__.py": "",
    "core/trades/track.py": "W = 1\n",
    "core/market_data/__init__.py": "",
    "core/market_data/chain.py": "from shared.quotes import X\n",
    "core/jobs/__init__.py": "",
    "core/jobs/loop.py": "V = 1\n",
    "core/backtest/__init__.py": "",
    "core/backtest/tools/__init__.py": "",
    "core/backtest/tools/fetch.py": "from ideas import rules\n",
    "core/collector/__init__.py": "",
    "core/collector/raw_capture.py": "R = 1\n",
    "ai/src/aiad/__init__.py": "",
}
BATCHES = "jobs:\n  - name: fetch\n    module: backtest.tools.fetch\n"


def reach(*changed: str) -> dict[str, list[str]]:
    return hp.reached_services(list(changed), SOURCES, BATCHES)


def touched(r: dict[str, list[str]]) -> set[str]:
    return {svc for svc, files in r.items() if files}


def test_a_change_reaches_the_services_that_import_it_not_every_python_image():
    assert touched(reach("core/ideas/board.py")) == {"ideas"}
    assert touched(reach("core/trades/track.py")) == {"trades"}
    # jobs: core/jobs plus every module batches.yaml runs (backtest.tools.fetch imports ideas.rules)
    assert touched(reach("core/ideas/rules.py")) == {"ideas", "jobs"}
    # shared code reaches whoever imports it, market-data included (then the plan holds market-data)
    assert touched(reach("core/shared/quotes.py")) == {"ideas", "market-data"}


def test_web_ai_tests_docs_and_config():
    assert touched(reach("core/web/components/Card.jsx")) == {"web"}
    assert touched(reach("core/web/tests/card.test.jsx", "core/ideas/tests/test_board.py", "docs/x.md", "README.md")) == set()
    assert touched(reach("ai/src/aiad/api.py")) == {"ai"}
    assert "ai" in touched(reach("core/shared/observability/log.py"))
    # a config file: web (its image copies core/config) and the Python services whose code names it
    assert touched(reach("core/config/kite_limits.yaml")) == {"web", "broker"}


def test_what_the_graph_cannot_place_reaches_every_image_that_holds_it():
    # safety review S3 (fail closed): a data file no source names, a module only loaded by name (importlib)
    assert touched(reach("core/backtest/studies/log.jsonl")) == set(hp.PY_SERVICES)
    assert set(hp.PY_SERVICES) <= touched(reach("core/shared/table.csv"))
    # a detector loaded by name from a registry (research_rules.yaml): every loader counts as importing it
    sources = {**SOURCES, "core/ideas/detectors/__init__.py": "", "core/ideas/detectors/gap.py": "G = 1\n",
               "core/backtest/research_rules.py": "import importlib\ndef d(r): return importlib.import_module(r)\n"}
    registry = {"core/backtest/studies/research_rules.yaml": "- name: GAP\n  detector: ideas.detectors.gap:check\n"}
    batches = BATCHES + "  - name: rules\n    module: backtest.research_rules\n"
    assert touched(hp.reached_services(["core/ideas/detectors/gap.py"], sources, batches, data=registry)) == {"ideas", "jobs"}
    # a module no source and no registry places at all: every Python image (it may be loaded by a name built at run time)
    lone = {**SOURCES, "core/shared/plugins/x.py": "P = 1\n"}
    assert touched(hp.reached_services(["core/shared/plugins/x.py"], lone, BATCHES)) == set(hp.PY_SERVICES)
    # a core note no code reads reaches nothing; one a source names is read at run time
    assert touched(reach("core/ideas/NOTES.md")) == set()
    named = {**SOURCES, "core/broker/src/app.py": "HELP = 'help.md'\n"}
    assert "broker" in touched(hp.reached_services(["core/broker/src/help.md"], named, BATCHES))


def test_runtime_docs_env_files_and_compose_overlays_are_placed():
    context = "core\nre:^docs/designs/[^/]+\\.md$\n"
    r = hp.reached_services(["docs/designs/ux.md"], SOURCES, BATCHES, context=context)
    assert touched(r) == set(hp.PY_SERVICES)                     # a runtime doc the context copies into every Python image
    assert touched(hp.reached_services(["docs/notes.md"], SOURCES, BATCHES, context=context)) == set()
    compose = ("services:\n  web:\n    environment:\n      PERF_CAPTURE_ENABLED: ${PERF_CAPTURE_ENABLED:-0}\n"
               "  ideas:\n    environment:\n      MIA_FREEZE_START: ${MIA_FREEZE_START:-}\n  trades:\n    image: t\n")
    assert touched(hp.reached_services(["deploy/ops.conf"], SOURCES, BATCHES, compose=compose)) == {"web", "ideas"}
    assert touched(reach("deploy/docker/environments.json")) == set(hp.APP)
    assert touched(reach("deploy/docker/compose.ai-always.yaml")) == {"ai"}


def test_the_build_recipe_reaches_every_image_and_the_collector_has_its_own():
    assert touched(reach("deploy/docker/compose.yaml")) == set(hp.APP)          # the app project's file
    assert touched(reach("deploy/docker/context-paths.txt")) == set(SERVICES)
    assert touched(reach("deploy/docker/compose.feed.yaml")) == {"collector"}
    assert touched(reach("core/collector/raw_capture.py")) == {"collector"}


def test_the_plan_restarts_app_services_and_holds_market_data_and_the_collector():
    r = reach("core/shared/quotes.py", "core/web/app.jsx", "core/collector/raw_capture.py", "core/jobs/loop.py")
    plan = hp.session_plan(r, [], owner_reason=False, partial_ok=True)
    assert plan["restart"] == ["web", "ideas", "jobs"]                        # services.json order
    assert "owner's written reason" in plan["wait"]["market-data"] and "quote stream" in plan["wait"]["market-data"]
    assert "after the session" in plan["wait"]["collector"]
    assert plan["keep"]["broker"] == "no change reaches it"
    assert plan["old_code"] == {"market-data": ["core/shared/quotes.py"]} and plan["refused"] == []
    with_reason = hp.session_plan(r, [], owner_reason=True)
    assert "market-data" in with_reason["restart"] and "collector" not in with_reason["restart"]
    assert "collector" in with_reason["wait"] and with_reason["refused"] == []   # its own file only: not shared


def test_a_shared_change_that_would_leave_a_waiting_service_on_old_code_is_refused():
    # safety review S2: core/shared/quotes.py reaches ideas (restarts) and market-data (waits without the reason)
    plan = hp.session_plan(reach("core/shared/quotes.py"), [], owner_reason=False)
    assert plan["restart"] == ["ideas"] and len(plan["refused"]) == 1
    why = plan["refused"][0]
    assert why.startswith("market-data would keep running the old code of core/shared/quotes.py while ideas run the new")
    assert "-OwnerReason" in why and "-PartialDeploy" in why
    # the collector: shared code with an app service needs the owner's acceptance; the reason does not restart it
    shared = dict(reach("core/shared/quotes.py"), collector=["core/shared/quotes.py"])
    plan = hp.session_plan(shared, [], owner_reason=True)
    assert [r for r in plan["refused"] if r.startswith("collector would keep running the old code")]
    assert hp.session_plan(shared, [], owner_reason=True, partial_ok=True)["refused"] == []


def test_schema_changes_and_dependency_locks_wait_for_the_session_end():
    blockers = hp.session_blockers(["core/trades/migrations/0007_add.py", "core/requirements/runtime.lock.txt",
                                    "core/web/package-lock.json", "core/ideas/board.py", "core/trades/tests/test_m.py"])
    assert len(blockers) == 3 and "schema migration" in blockers[0] and "dependency lock" in blockers[1]
    assert hp.session_blockers(["core/ideas/store.py"], "+    CREATE TABLE ideas_x (id INTEGER)\n")
    plan = hp.session_plan(reach("core/web/app.jsx"), [], owner_reason=False, partial_ok=True, blockers=blockers)
    assert plan["refused"] == blockers                                       # the owner's acceptance does not lift it


def test_named_services_restrict_the_plan_and_an_unreached_name_keeps_running():
    r = reach("core/ideas/board.py", "core/web/app.jsx")
    plan = hp.session_plan(r, ["ideas", "trades"], owner_reason=False)
    assert plan["restart"] == ["ideas"]
    assert plan["keep"]["trades"] == "no change reaches it"                   # never restarted without a change
    # second review: a reached service the command did not name waits like market-data (a partial deploy, exit 5)
    assert plan["wait"]["web"].startswith("not named, but the change reaches it (core/web/app.jsx)")
    assert plan["refused"] == [] and plan["keep"]["broker"] == "not named"


def test_naming_one_service_never_splits_shared_code_silently():
    # second review 17 Nov: `mm deploy <sha> ideas` with a shared module change used to restart ideas and leave the other
    # importers on old code with no refusal; they now count as waiting: refused unless the owner accepts it
    sources = {**SOURCES, "core/trades/track.py": "from shared import quotes\n"}
    r = hp.reached_services(["core/shared/quotes.py"], sources, BATCHES)
    plan = hp.session_plan(r, ["ideas"], owner_reason=False)
    assert plan["restart"] == ["ideas"] and set(plan["old_code"]) == {"trades", "market-data"}
    assert [x for x in plan["refused"] if x.startswith("trades would keep running the old code of core/shared/quotes.py")]
    accepted = hp.session_plan(r, ["ideas"], owner_reason=False, partial_ok=True)
    assert accepted["refused"] == [] and set(accepted["wait"]) == {"trades", "market-data"}   # exit 5 + session-waits


def test_every_app_service_but_market_data_restarts_in_session_and_jobs_loses_nothing():
    restart = {n for n, s in SERVICES.items() if s["session"] == "restart"}
    assert restart == set(SERVICES) - {"market-data", "collector"}
    assert SERVICES["market-data"]["session"] == "owner_reason" and SERVICES["collector"]["session"] == "never"
    assert "nothing is lost" in SERVICES["jobs"]["restart"]
    recorder = (ROOT / "core" / "backtest" / "tools" / "live_session_recorder.py").read_text(encoding="utf-8")
    assert "# Recover seen IDs from a prior run of the same session" in recorder   # the restart re-reads its own log
    assert '"limit": 100' in recorder                                            # and the inbox still holds the gap


@pytest.mark.usefixtures("git_sandbox")
def test_the_cli_diffs_each_service_against_the_commit_it_runs(tmp_path):
    repo = tmp_path / "r"
    for rel, text in {**SOURCES, "core/config/batches.yaml": BATCHES}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)  # noqa: E731
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    base = git("rev-parse", "HEAD").stdout.strip()
    (repo / "core/shared/quotes.py").write_text("X = 2\n", encoding="utf-8")
    (repo / "core/web").mkdir(parents=True)
    (repo / "core/web/page.jsx").write_text("x\n", encoding="utf-8")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "change")
    head = git("rev-parse", "HEAD").stdout.strip()
    run = lambda *extra: subprocess.run([sys.executable, str(ROOT / "scripts" / "hotfix_plan.py"), "session", "--repo",  # noqa: E731
                                         str(repo), "--sha", head, *extra], capture_output=True, text=True)
    apps = [n for n, s in SERVICES.items() if s.get("project") != "feed" and n != "ai"]
    running = [a for svc in apps for a in ("--running", f"{svc}={base}")]
    out = run(*running)                       # the shared quotes.py would leave market-data on old code: refused
    assert out.returncode == 3 and "REFUSED\tmarket-data would keep running the old code of core/shared/quotes.py" in out.stdout
    assert "OLD\tmarket-data\tcore/shared/quotes.py" in out.stdout
    out = run(*running, "--partial")
    lines = dict((ln.split("\t", 1)[0], ln) for ln in out.stdout.splitlines() if not ln.startswith(("WAIT", "KEEP", "OLD")))
    assert out.returncode == 0, out.stderr
    assert lines["RESTART"] == "RESTART\tweb ideas"
    assert "WAIT\tmarket-data\t" in out.stdout and "KEEP\tbroker\tno change reaches it" in out.stdout
    # web already runs the new commit: nothing of its change is new to it
    out = run(*running, "--running", f"web={head}", "--partial")
    assert out.stdout.splitlines()[0] == "RESTART\tideas"
    out = run(*running, "--owner-reason")
    assert out.returncode == 0 and "RESTART\tweb ideas market-data" in out.stdout
    bad = run("--running", "web=0000000000000000000000000000000000000000")
    assert bad.returncode == 2 and bad.stdout.startswith("ERROR\t")              # cannot tell = nothing restarts


def test_mm_deploys_release_and_rolls_back_in_session_through_the_plan():
    deploy = MM[MM.index("    'deploy' {"):MM.index("    'release' {")]
    assert "refused: full deploys wait until" not in MM and "refused: a release waits until" not in MM
    assert "refused: a full rollback waits until" not in MM
    i = deploy.index("if (MarketHours) {")
    body = deploy[i:]
    assert body.index("SessionPlan $full $named -OwnerReason:([bool]$ownReason.Reason)") < body.index("DeployWithSmoke $pos[0] ($plan.Restart -join ',') -Reuse")
    assert "if ($plan.Exit -ne 0) { Say 'refused: the session plan could not tell" in body          # never on a guess
    assert body.index("if ($plan.Exit -eq 3)") < body.index("DeployWithSmoke")                      # refused: nothing restarts
    assert "-NoGate is off-market only" in body and body.index("-NoGate is off-market only") < body.index("SessionPlan")
    # safety review S5: never a silent success: nothing restarted = exit 4, partial = exit 5 (the release stops)
    assert "exit 4" in body and "exit 5" in body and "SessionWaits -sha8" in body
    release = MM[MM.index("    'release' {"):MM.index("    'push-develop' {")]
    assert "if ($r -in @(4, 5))" in release and "nothing pushed" in release
    assert "NOTHING RESTARTED in session" in body
    assert deploy.index("TakeDeployLock") < i and deploy.index("if (-not $ev.Allowed)") < i       # lock and gate first
    rollback = MM[MM.index("    'rollback' {"):MM.index("    'dev' {")]
    assert "SessionPlan $full" in rollback and "DeployWithSmoke $sha ($plan.Restart -join ',') -Reuse" in rollback


def test_the_session_plan_says_what_restarts_what_keeps_running_and_what_waits():
    fn = MM[MM.index("function SessionPlan"):MM.index("function DeployCollector")]
    assert "Say \"in session: restarts" in fn and "keeps running:" in fn and "the collector keeps running" in fn
    assert "the collector change waits for scripts\\mm.ps1 deploy collector" in fn and "after $end" in fn
    assert "ideas restarts: the Desk, alerts and new ideas pause" in fn and "start allowance 60 s" in fn
    assert "jobs restarts: the session recorder starts again" in fn
    assert "Get-MmDesiredMap" in fn and "'--running'" in fn                     # each service against what it runs


def test_the_post_deploy_check_and_the_rollback_cover_exactly_the_restarted_services():
    smoke = MM[MM.index("function DeployWithSmoke"):MM.index("switch ($Command)")]
    assert """$covered = if ($service) { @("$service" -split ','""" in smoke         # 'web,ideas' = two services
    assert MM.count("""-Service @("$service" -split ',' | Where-Object { $_ })""") == 2   # PostDeployCheck, RunningShaMismatch
    assert """if ($service -and @("$service" -split ',') -notcontains 'web') { return 'none' }""" in MM
    assert """if ($service -and @("$service" -split ',') -notcontains 'ideas') { return $null }""" in MM


def test_run_docker_keeps_the_collector_out_and_market_data_behind_the_reason():
    block = RUN[RUN.index("T-1130: market data capture keeps running"):RUN.index("# T-897")]
    assert "T-2123: the collector is not changed" in block                           # feed-up refused in session
    assert "Get-MmInSessionDecision" in block and "-EmergencyReason $EmergencyReason" in block


def test_the_hotfix_lane_is_gone_not_aliased():
    # retire means delete: no hotfix verb, check script, evidence folder rule or per-service suite is left
    assert "HotfixAlias" not in MM and "'hotfix' {" not in MM and "hotfix-check.sh" not in MM
    assert not (ROOT / "scripts" / "hotfix-check.sh").exists()
    assert not any(hasattr(hp, n) for n in ("plan", "refusals", "session_refusals", "services_of", "PY_SUITE", "HOTFIXABLE"))
    commands = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    assert "| `hotfix" not in commands


def test_the_watchdog_reminds_after_the_session_about_services_left_waiting(tmp_path):
    spec = importlib.util.spec_from_file_location("watchdog_t3802", ROOT / "deploy" / "docker" / "watchdog.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    assert wd.session_wait_actions(smoke, freeze_held=False) == []                    # nothing waiting
    (smoke / wd.SESSION_WAITS_FILE).write_text(json.dumps({"sha8": "abcd1234ef", "services": ["market-data", "collector"],
                                                          "at": "2026-11-17 10:05"}), encoding="utf-8")
    assert wd.session_wait_actions(smoke, freeze_held=True) == []                     # in session: no reminder yet
    [row] = wd.session_wait_actions(smoke, freeze_held=False)
    assert row["action"] == "report" and row["action"] in wd.INCIDENT_ACTIONS        # an incident row, plain words
    assert "market-data, collector still run an older commit" in row["reason"]
    assert "scripts\\mm.ps1 deploy abcd1234 market-data" in row["reason"] and "deploy collector abcd1234" in row["reason"]
    mm = MM[MM.index("function SessionWaits"):MM.index("function DeployCollector")]
    assert "session-waits.json" in mm and "-notin $Covered" in mm
    assert "SessionWaits -Covered $covered" in MM and "SessionWaits -Covered @($FeedServices)" in MM


def test_in_session_builds_one_image_at_a_time():
    assert "if ($script:SessionAtStart -and $rest.Count -gt 0) {" in RUN and "foreach ($one in $rest)" in RUN


def test_a_rollback_the_session_cannot_run_is_an_alert_at_once(tmp_path):
    # second review 17 Nov: an off-market deploy that fails its check inside the session rolls back only what it
    # recreated; what cannot be rolled back now (market-data without the reason) is a report row every run, in session too
    spec = importlib.util.spec_from_file_location("watchdog_t3802b", ROOT / "deploy" / "docker" / "watchdog.py")
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)
    smoke = tmp_path / "deploy-smoke"
    smoke.mkdir()
    assert wd.rollback_failed_actions(smoke) == []
    (smoke / wd.ROLLBACK_FAILED_FILE).write_text(json.dumps({"sha8": "1a2b3c4d", "services": ["market-data"],
                                                            "why": "the session refuses it", "at": "2026-11-17 09:20"}),
                                                 encoding="utf-8")
    [row] = wd.rollback_failed_actions(smoke)
    assert row["action"] in wd.INCIDENT_ACTIONS and "market-data still run the failed build 1a2b3c4d" in row["reason"]
    assert "rollback <good sha> market-data -OwnerReason" in row["reason"]
    smoke_fn = MM[MM.index("function DeployWithSmoke"):MM.index("switch ($Command)")]
    assert "if (MarketHours) {" in smoke_fn and "RollbackAlert $sha8 $held" in smoke_fn
    assert "Remove-Item -LiteralPath (Join-Path $localData 'deploy-smoke\\rollback-failed.json')" in MM
