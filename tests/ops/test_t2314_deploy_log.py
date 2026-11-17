"""T-2314 (29 Oct 2026 night): two deploys failed "docker compose build failed" and mm.ps1's output filter hid the cause.
The whole Run-Docker output is kept in one log beside the smoke folders and a failure prints its last lines."""
from __future__ import annotations

import re
from pathlib import Path

MM = (Path(__file__).resolve().parents[2] / "scripts/mm.ps1").read_text(encoding="utf-8")
DEPLOY = MM[MM.index("function Deploy("):MM.index("$bad =@(& docker ps", MM.index("function Deploy("))]


def test_the_deploy_keeps_the_whole_run_docker_output_in_a_log():
    assert re.search(r"Tee-Object -FilePath \$rdLog", DEPLOY)
    assert r"local-data\deploy-smoke\run-docker-" in DEPLOY


def test_a_failed_run_docker_prints_the_log_tail():
    # T-3796: a lock wait that timed out (exit $RunDockerLockTimeoutExit) is "never started", printed by its caller, not
    # a failure with a log tail; every other non-zero exit still prints the tail
    failed = DEPLOY[DEPLOY.index("if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne $RunDockerLockTimeoutExit) {"):]
    assert "Get-Content -LiteralPath $rdLog -Tail" in failed
