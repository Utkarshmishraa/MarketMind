"""T-1575 (owner 24 Oct 2026: "remove proxies if not needed ... simplify the app so even I can run and test the
application ... one localhost and one prod env").

Two lists and nothing beside them: deploy/docker/environments.json (prod and the local copy) and
mia/web/lib/front-door-routes.json (every browser route to a service). This fails when a third environment, another app
port or a hand-written copy of an environment's URL/port/name appears in the scripts, when compose's defaults drift from
production, when only one service stops being the published one, when the doc misses a route, or when a removed route
or launcher comes back. The route table itself is checked against the code by mia/web/tests/t1575-front-door.test.js."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from architecture.source_scan import code_lines

ROOT = Path(__file__).resolve().parents[2]
ENVS = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]
ROUTES = json.loads((ROOT / "mia" / "web" / "lib" / "front-door-routes.json").read_text(encoding="utf-8"))
COMPOSE_TEXT = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load(COMPOSE_TEXT)
DOC = (ROOT / "docs" / "architecture" / "routes-and-environments.md").read_text(encoding="utf-8")

# An app address or stack name written by hand in code (comments excluded). The two lists are the only home of these.
APP_ADDRESS = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\]):(?:3000|3017|3100|3300|3400|4000|4173|5173)\b")
STACK_NAME = re.compile(r"""['"]marketmind-(?:prod|dev|local)['"]""")
CODE_GLOBS = ["deploy/docker/*.ps1", "deploy/docker/*.sh", "deploy/docker/*.py", "scripts/*.ps1", "scripts/*.sh",
              "scripts/*.py", "scripts/*.cjs"]
# Live docs a person follows to open or run the app (history, reviews, designs and the board are records, not guides).
LIVE_DOCS = ["README.md", "AGENTS.md", "CLAUDE.md", "docs/OWNER-GUIDE.md", "docs/COMMANDS.md", "docs/ARCHITECTURE.md",
             "docs/OPERATIONS.md", "docs/DOCKER-LOCAL.md", "docs/PROJECT_CONTEXT.md", "docs/MONDAY_RUNBOOK.md",
             "docs/AI_MIGRATION_PLAN.md", "docs/missions/2026-10-ui-quality-mission.md", "mia/README.md", "mia/AGENTS.md",
             "mia/CLAUDE.md", "mia/SERVICE_RESPONSIBILITIES.md", "aiad/AGENTS.md", "docs/CURRENT_STATE.md", "docs/PROCESS.md",
             "docs/architecture/routes-and-environments.md", "docs/transformation/README.md",
             ".claude/skills/mm-live-check/SKILL.md"]
# T-1603 (owner 24 Oct 2026): live 127.0.0.1:4000, local copy localhost:3000. The old live/local ports 3300 and 3400
# (with or without a host) and the long-retired preview ports are gone from every live doc and from the scripts.
RETIRED_PORT = re.compile(r"(?<![\d.,])(?:3300|3400)(?![\d.,])")
RETIRED_ADDRESS = re.compile(r"(?:localhost|127\.0\.0\.1):(?:3017|3100|4173|5173)\b|" + RETIRED_PORT.pattern)
SCRIPT_GLOBS = CODE_GLOBS + ["deploy/docker/*.json", "deploy/docker/*.yaml", "mia/web/playwright*.ts"]


def test_exactly_two_environments_with_separate_identity():
    assert set(ENVS) == {"prod", "dev"}
    prod, dev = ENVS["prod"], ENVS["dev"]
    # T-1603 (owner 24 Oct 2026): the live app on 127.0.0.1:4000, the local copy on localhost:3000
    assert (prod["url"], prod["port"], prod["name"], prod["kite_login"]) == ("http://127.0.0.1:4000", 4000, "marketmind-prod", True)
    assert (dev["url"], dev["port"], dev["name"], dev["kite_login"]) == ("http://localhost:3000", 3000, "marketmind-dev", False)
    for key in ("port", "name", "image_tag", "data_dir"):
        assert prod[key] != dev[key], key   # the local copy never shares production's port, containers, images or data
    assert dev["market_source"] == "replay" and prod["market_source"] == "kite"


def test_compose_defaults_are_production_and_only_the_web_app_is_published():
    prod = ENVS["prod"]
    assert COMPOSE["name"] == prod["name"]
    assert COMPOSE["services"]["web"]["ports"] == [f"127.0.0.1:${{MARKETMIND_WEB_PORT:-{prod['port']}}}:3000"]
    # T-1603: the Desk's top-level redirect (orchestrator/api.py web_desk_url) learns the published port the same way
    assert COMPOSE["services"]["decisions"]["environment"]["MARKETMIND_WEB_PORT"] == f"${{MARKETMIND_WEB_PORT:-{prod['port']}}}"
    assert [n for n, s in COMPOSE["services"].items() if "ports" in s] == ["web"]
    assert COMPOSE["networks"]["backend"]["internal"] is True
    for name, service in COMPOSE["services"].items():
        assert service["container_name"] == f"${{MARKETMIND_NAME_PREFIX:-{prod['name']}}}-{name}"
        assert f"${{MARKETMIND_IMAGE_TAG:-{prod['image_tag']}}}" in service["image"]
    for name in re.findall(r"name: \$\{MARKETMIND_NAME_PREFIX:-([a-z-]+)\}-", COMPOSE_TEXT):
        assert name == prod["name"]


def test_no_script_writes_an_app_address_or_stack_name_by_hand():
    offenders = []
    for pattern in CODE_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path.name.endswith((".test.cjs",)) or "/tests/" in path.as_posix():
                continue
            text = path.read_text(encoding="utf-8-sig")
            # T-1706: code only (the one comment stripper: # / <# #> / // / /* */ per language, ticket ids blanked)
            for number, code in code_lines(path, text=text):
                if APP_ADDRESS.search(code) or STACK_NAME.search(code):
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {code.strip()[:120]}")
    assert not offenders, "read deploy/docker/environments.json instead:\n" + "\n".join(offenders)


def test_every_reader_uses_the_one_list():
    readers = {
        "deploy/docker/Run-Docker.ps1": "Get-MmEnvironment $Stack", "scripts/mm.ps1": "Get-MmEnvironment prod",
        "deploy/docker/run-docker.sh": "environments.json", "deploy/docker/watchdog.py": "environments.json",
        "scripts/go_no_go.py": "environments.json", "scripts/post-deploy-smoke.sh": "environments.json",
        "scripts/post-deploy-smoke.cjs": "environments.json", "mia/web/playwright.verification.config.ts": "environments.json",
        "deploy/docker/Daily-Cleanup.ps1": "Get-MmEnvironment prod", "deploy/docker/Volume-Copy.ps1": "Get-MmEnvironment prod",
        "deploy/docker/Migrate-ToVolumes.ps1": "Get-MmEnvironment prod",
    }
    for rel, needle in readers.items():
        assert needle in (ROOT / rel).read_text(encoding="utf-8-sig"), rel


def test_mm_dev_up_reports_its_failure_and_its_one_url():
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    block = mm[mm.index("    'dev' {"):mm.index("    'ai' {")]
    assert "if ($devExit -ne 0)" in block and "exit 1" in block   # a failed up was exit 0 before T-1575
    assert 'Say "local app: $($DevEnv.url)"' in block


def test_the_doc_names_every_route_service_and_environment():
    for handler in ROUTES["handlers"]:
        assert f"`{handler['path']}" in DOC, handler["path"]
    for proxy in ROUTES["proxies"]:
        assert f"`{proxy['prefix']}/*`" in DOC, proxy["prefix"]
    for service in ROUTES["services"].values():
        assert f"| {service['compose']} | {service['port']} | no" in DOC, service["compose"]
    for env in ENVS.values():
        assert env["url"] in DOC and f"`{env['name']}`" in DOC
    assert "deleted the framed Desk" in DOC   # T-1645: the framed Desk's routes are gone (route table "removed")
    assert "service token" in DOC and "internal network" in DOC   # why the web app is the one front door


def test_removed_routes_and_launchers_stay_removed():
    assert "/documentation" not in (ROOT / "mia" / "orchestrator" / "api.py").read_text(encoding="utf-8")
    assert not (ROOT / "mia" / "web" / "lib" / "server-backends.js").exists()
    # T-1166: the data-source selector is gone end to end (web relay + helpers, market-data's /api/sources)
    assert not (ROOT / "mia" / "web" / "app" / "api" / "data-sources").exists()
    assert not (ROOT / "mia" / "web" / "lib" / "data-sources.js").exists()
    assert '"/api/sources"' not in (ROOT / "mia" / "insight_data" / "api.py").read_text(encoding="utf-8")
    assert not (ROOT / "mia" / "web" / "scripts" / "ensure-single-dev-server.mjs").exists()
    assert not (ROOT / "docs" / "RUN-AND-DEBUG.md").exists()   # duplicate of docs/OWNER-GUIDE.md + this page
    assert '"tasks"' not in (ROOT / "MarketMind.code-workspace").read_text(encoding="utf-8")   # the :3017 preview task
    assert "marketmind-local" not in (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert {r["path"] for r in ROUTES["removed"]} >= {"/documentation/:id", "/api/data-sources", "/api/shell/context",
                                                      "/api/market-insight/context",
                                                      "/orchestrator-ui/*, the framed Desk's root files, /ui-core/:file"}
    assert "desk_frame" not in ROUTES   # T-1645
    # T-1208: mia/config is read by the Orchestrator only; the web's config readers stay deleted
    web = ROOT / "mia" / "web"
    for rel in ("app/api/shell/context", "app/api/market-insight/context", "lib/server/mia-config.js",
                "components/dashboard/server-config.js", "components/personal/server-config.js",
                "components/market-insight/lib/context-config.js"):
        assert not (web / rel).exists(), rel


def test_live_docs_name_no_retired_address():
    offenders = []
    for rel in LIVE_DOCS:
        for number, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            if RETIRED_ADDRESS.search(line):
                offenders.append(f"{rel}:{number}: {line.strip()[:120]}")
    assert not offenders, "\n".join(offenders)


def test_no_script_or_config_names_the_old_live_or_local_port():
    """T-1603: 3300/3400 were the live/local ports until 24 Oct 2026; a leftover would point at nothing (or at an old
    stack). Comments count too: a comment naming 3300 tells the next reader the wrong port."""
    offenders = []
    for pattern in SCRIPT_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path.name.endswith(".test.cjs"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                if RETIRED_PORT.search(line):
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()[:120]}")
    assert not offenders, "\n".join(offenders)


def test_the_desk_redirect_has_no_hand_written_port():
    api = (ROOT / "mia" / "orchestrator" / "api.py").read_text(encoding="utf-8")
    block = api[api.index("def web_desk_url"):api.index("return f\"{base}/orchestrator\"")]
    assert 'os.environ.get("MARKETMIND_WEB_PORT"' in block and not RETIRED_PORT.search(block)
