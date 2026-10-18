"""T-1025: Run-Docker.ps1 (Windows deploy) and run-docker.sh (Linux deploy and the release gate) each assembled the
Docker build context with their own path list, so adding aiad/apps/web (T-1015) needed two edits. Both now read
deploy/docker/context-paths.txt from the commit being built; their fallback (for commits from before that file) must
say exactly the same thing, so the copies cannot drift."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"


def spec_lines() -> list[str]:
    return [ln.strip() for ln in (DOCKER / "context-paths.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def test_both_runners_read_the_one_list_from_the_commit():
    for name in ("Run-Docker.ps1", "run-docker.sh"):
        text = (DOCKER / name).read_text(encoding="utf-8")
        assert "deploy/docker/context-paths.txt" in text, name
        assert re.search(r"show \"\$\{?sha\}?:deploy/docker/context-paths\.txt\"", text), name


def test_the_fallbacks_equal_the_list():
    want = spec_lines()
    sh = (DOCKER / "run-docker.sh").read_text(encoding="utf-8")
    sh_fallback = re.search(r"\|\| printf '%s\\n' (.*?)\)\"", sh, re.S).group(1)
    sh_items = [t.strip("'") for t in re.findall(r"'[^']*'|[^\s']+", sh_fallback) if t != "\\"]   # skip the line continuation
    assert sh_items == want
    ps = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8")
    ps_fallback = ps.split("if (-not $spec) {", 1)[1].split("}", 1)[0]
    assert re.findall(r"'([^']*)'", ps_fallback) == want


def test_the_list_keeps_secrets_and_local_data_out():
    for line in spec_lines():
        # design-system/tokens.json holds colour tokens, not credentials
        assert not re.search(r"\.env|secret|token(?!s\\.json)|local-data|\.git", line, re.I), line
