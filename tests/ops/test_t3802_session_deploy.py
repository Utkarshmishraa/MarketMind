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


def test_a_data_file_no_source_names_reaches_its_own_service_and_jobs_or_else_every_python_service():
    assert touched(reach("core/backtest/studies/log.jsonl")) == {"ideas", "jobs"}
    every = touched(reach("core/shared/table.csv"))
    assert set(hp.PY_SERVICES) <= every


def test_the_build_recipe_reaches_every_image_and_the_collector_has_its_own():
    assert touched(reach("deploy/docker/compose.yaml")) == set(SERVICES)
    assert touched(reach("deploy/docker/compose.feed.yaml")) == {"collector"}
    assert touched(reach("core/collector/raw_capture.py")) == {"collector"}


def test_the_plan_restarts_app_services_and_holds_market_data_and_the_collector():
    r = reach("core/shared/quotes.py", "core/web/app.jsx", "core/collector/raw_capture.py", "core/jobs/loop.py")
    plan = hp.session_plan(r, [], owner_reason=False)
    assert plan["restart"] == ["web", "ideas", "jobs"]                        # services.json order
    assert "owner's written reason" in plan["wait"]["market-data"] and "quote stream" in plan["wait"]["market-data"]
    assert "after the session" in plan["wait"]["collector"]
    assert plan["keep"]["broker"] == "no change reaches it"
    with_reason = hp.session_plan(r, [], owner_reason=True)
    assert "market-data" in with_reason["restart"] and "collector" not in with_reason["restart"]
    assert "collector" in with_reason["wait"]


def test_named_services_restrict_the_plan_and_an_unreached_name_keeps_running():
    r = reach("core/ideas/board.py", "core/web/app.jsx")
    plan = hp.session_plan(r, ["ideas", "trades"], owner_reason=False)
    assert plan["restart"] == ["ideas"]
    assert plan["keep"]["trades"] == "no change reaches it"                   # never restarted without a change
    assert plan["keep"]["web"].startswith("not named (the change reaches it")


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
    out = run(*running)
    lines = dict((ln.split("\t", 1)[0], ln) for ln in out.stdout.splitlines() if not ln.startswith(("WAIT", "KEEP")))
    assert out.returncode == 0, out.stderr
    assert lines["RESTART"] == "RESTART\tweb ideas"
    assert "WAIT\tmarket-data\t" in out.stdout and "KEEP\tbroker\tno change reaches it" in out.stdout
    # web already runs the new commit: nothing of its change is new to it
    out = run(*running, "--running", f"web={head}")
    assert out.stdout.splitlines()[0] == "RESTART\tideas"
    assert "RESTART\tideas market-data" in run(*running, "--owner-reason").stdout.replace("web ", "")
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
    assert "nothing to restart in session" in body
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
