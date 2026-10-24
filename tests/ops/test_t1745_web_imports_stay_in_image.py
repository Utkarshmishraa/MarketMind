"""T-1745: every file the web app imports is inside the web image's build context.

17 Oct (T-960), 24 Oct (T-1574, T-1608): the web image failed to build four times because the web app imported the
Desk's shared modules from mia/orchestrator/dashboard and compose.yaml had to COPY that folder in by hand. T-1745 moved
those modules into the web app (mia/web/lib/desk-logic) and deleted the folder and its COPY lines. This walks every
relative import / require in the web app's source and checks each one resolves inside mia/web or mia/config (the only
other folder the web image copies), so a new import from another service's folder fails here, not in the Docker build.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "mia" / "web"
CONFIG = ROOT / "mia" / "config"
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
SKIP = {"node_modules", ".next", "tests", "test-results", "public"}
EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
IMPORT = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(\s*|\brequire\(\s*)['"](\.{1,2}/[^'"]+)['"]""")


def _outside_imports() -> list[str]:
    bad = []
    for path in WEB.rglob("*"):
        if path.suffix not in EXT or SKIP.intersection(path.relative_to(WEB).parts):
            continue
        for spec in IMPORT.findall(path.read_text(encoding="utf-8", errors="ignore")):
            target = (path.parent / spec).resolve()
            if not (target.is_relative_to(WEB) or target.is_relative_to(CONFIG)):
                bad.append(f"{path.relative_to(ROOT).as_posix()} imports {spec}")
    return bad


def test_web_source_imports_resolve_inside_the_web_image():
    assert _outside_imports() == []


def test_the_desk_logic_lives_in_the_web_app_and_the_old_folder_is_gone():
    assert (WEB / "lib" / "desk-logic" / "desk-model.js").is_file()
    assert not (ROOT / "mia" / "orchestrator" / "dashboard").exists()
    assert "orchestrator/dashboard" not in COMPOSE   # no COPY line for a folder that no longer exists
