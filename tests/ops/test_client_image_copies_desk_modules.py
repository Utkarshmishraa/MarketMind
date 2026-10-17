"""The web app image copies every Desk module that the shared alerts script requires.

17 Oct 2026: the release gate passed (it builds from the full tree) but the client Docker build failed with
"Can't resolve './desk-format.js'": alerts-fx.js had started to require desk-format.js (T-960) and compose.yaml
copied only alerts-fx.js into the image. This walks the require() chain from alerts-fx.js and checks both the build
and the runtime stage copy each file.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "mia" / "orchestrator" / "dashboard"
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")


def _required(name: str, seen: set[str]) -> set[str]:
    if name in seen:
        return seen
    seen.add(name)
    for dep in re.findall(r"require\(\s*['\"]\./([\w.-]+\.js)['\"]\s*\)", (DASH / name).read_text(encoding="utf-8")):
        _required(dep, seen)
    return seen


def test_client_image_copies_alerts_fx_and_everything_it_requires():
    for name in sorted(_required("alerts-fx.js", set())):
        build = f"COPY orchestrator/dashboard/{name} /opt/mia/orchestrator/dashboard/{name}"
        runtime = f"COPY --from=build --chown=node:node /opt/mia/orchestrator/dashboard/{name} /opt/mia/orchestrator/dashboard/{name}"
        assert build in COMPOSE, f"client build stage does not copy {name}"
        assert runtime in COMPOSE, f"client runtime stage does not copy {name}"
