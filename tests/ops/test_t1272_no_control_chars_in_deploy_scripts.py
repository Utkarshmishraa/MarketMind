"""22 Oct deploy: Run-Docker.ps1 listed the data folder 'server-candles<TAB>ickers' (a scripted edit turned the
'\\t' of 'server-candles\\tickers' into a real tab, and the '\\' of a StartsWith prefix into ''). PowerShell refused the
path ("Illegal characters in path"), so no image was built and the deploy stopped before starting anything. A tab or
another control character after text on a line of a deploy or ops script is always such a corruption."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORRUPT = re.compile(r"\S\t|[\x00-\x08\x0b\x0c\x0e-\x1f]")


def test_deploy_and_ops_scripts_hold_no_tab_or_control_character_inside_a_line():
    bad = []
    for base in ("deploy", "scripts"):
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in {".ps1", ".sh", ".py", ".yaml", ".yml"} or ".docker-context" in path.parts:
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
                if CORRUPT.search(line):
                    bad.append(f"{path.relative_to(ROOT).as_posix()}:{n}")
    assert bad == [], "tab / control character inside a line (a '\\t' or '\\x' escape lost in an edit?):\n" + "\n".join(bad)


def test_run_docker_lists_the_server_tickers_folder_with_a_backslash():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "'server-candles\\tickers'" in text and "StartsWith($_[1] + '\\')" in text
