"""T-1749: a commit that changes only the web app, a tests folder or the board leaves the Python images byte-identical.

Root cause (batch 2 group 8, 24 Oct): every Python recipe in deploy/docker/compose.yaml did `COPY . /opt/mia`, so the
web app (its build-info.json carries the commit through export-subst), every tests folder and docs/BOARD.md (changed by
nearly every commit) went into all API images and live-signals/jobs; each deploy then recreated every service. Now the
source comes from a `source` stage that drops them, and only the server (the board's one reader,
server/src/services/development_workspace.py) adds docs/BOARD.md in its own `server` target. Proven once with real
builds on 24 Oct (decisions and live-signals content ids equal across a web/tests/board-only change, different on a code
change; entrypoint import smoke in each image). No Docker is called here."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
FEED = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.feed.yaml").read_text(encoding="utf-8"))   # T-2123
PRUNE = re.compile(r"rm -rf /src/web /src/docs/BOARD\.md && find /src -depth -type d \\\( -name tests -o -name __pycache__ \\\)")


def _python_builds() -> dict[str, dict]:
    return {name: svc["build"] for name, svc in COMPOSE["services"].items()
            if name not in ("web", "ai") and svc.get("build")}


def test_no_python_image_copies_the_whole_tree():
    for name, build in _python_builds().items():
        df = build["dockerfile_inline"]
        assert "COPY . /opt/mia" not in df, name                    # old recipe: the whole mia/ tree
        assert "COPY --from=source /src /opt/mia" in df, name
        assert PRUNE.search(df), name


def test_no_image_carries_the_board():
    # T-2358: the server reads the live board from the read-only docs bind (MIA_BOARD_FILE); no image holds a copy,
    # so a board-only commit changes no image and the page never shows the board as of the last build
    builds = _python_builds()
    for name in ("server", "decisions", "trades", "market-data"):
        assert builds[name].get("target") == "api", name
    builds["live-signals"] = FEED["services"]["live-signals"]["build"]   # T-2123: its own project and context
    for name, build in builds.items():
        assert "BOARD.md /opt" not in build["dockerfile_inline"] and "AS server" not in build["dockerfile_inline"], name
    assert builds["server"]["dockerfile_inline"] == COMPOSE["x-python-defaults"]["build"]["dockerfile_inline"]
