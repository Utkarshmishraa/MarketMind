"""T-1810: the web app's build stamp is read at RUN time, so a commit that does not change the web app leaves its image
identical (no rebuild, no recreate).

Root cause (T-1749 follow-up, 24 Oct): the stamp was inlined at build time - the web recipe took ARG MARKETMIND_BUILD_SHA
into NEXT_PUBLIC_MARKETMIND_VERSION (next.config.js env, layout meta, client bundle) and lib/build-info.json was filled
by git archive export-subst - so every commit produced a different web image. Now the web container's environment
carries MARKETMIND_BUILD_SHA like every service, GET /api/shell/machine answers it as `build` (the ? menu reads that one
read), and the post-deploy smoke checks that answer (T-1507's head meta is gone). No Docker is called here."""
import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "core" / "web"
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))


def test_the_web_image_inputs_carry_no_commit_stamp():
    web = COMPOSE["services"]["web"]
    recipe = web["build"]["dockerfile_inline"]
    assert "MARKETMIND_BUILD_SHA" not in recipe and "NEXT_PUBLIC_MARKETMIND_VERSION" not in recipe
    assert "MARKETMIND_BUILD_SHA" not in (web["build"].get("args") or {})
    assert not (WEB / "lib" / "build-info.json").exists()
    assert "export-subst" not in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "NEXT_PUBLIC_MARKETMIND_VERSION" not in (WEB / "next.config.js").read_text(encoding="utf-8")


def test_the_container_environment_carries_the_stamp():
    assert COMPOSE["services"]["web"]["environment"]["MARKETMIND_BUILD_SHA"].startswith("${MARKETMIND_BUILD_SHA")


def test_the_machine_read_answers_the_run_time_stamp_and_the_shell_shows_it():
    route = (WEB / "app" / "api" / "shell" / "machine" / "route.js").read_text(encoding="utf-8")
    assert "build: buildVersion()" in route and "marketMindVersion()" in route
    shell = (WEB / "components" / "shell" / "Shell.jsx").read_text(encoding="utf-8")
    assert "version={status?.machine?.build" in shell
    assert "marketmind-build" not in (WEB / "app" / "layout.jsx").read_text(encoding="utf-8")


def test_the_smoke_checks_the_run_time_stamp():
    js = ("const s = require(process.argv[1]);"
          "console.log(JSON.stringify([s.stampProblem({build: 'abcdef12'}, 'abcdef1234'),"
          " s.stampProblem({build: '01234567'}, 'abcdef1234'), s.stampProblem(null, 'abcdef1234')]))")
    out = subprocess.run(["node", "-e", js, str(ROOT / "scripts" / "post-deploy-smoke.cjs")], capture_output=True,
                         text=True, timeout=60, check=True).stdout
    ok, other, missing = json.loads(out.strip().splitlines()[-1])
    assert ok is None
    assert other == "build stamp is 01234567, not abcdef1"
    assert missing == "build stamp is missing, not abcdef1"
    assert "/api/shell/machine" in (ROOT / "scripts" / "post-deploy-smoke.cjs").read_text(encoding="utf-8")
