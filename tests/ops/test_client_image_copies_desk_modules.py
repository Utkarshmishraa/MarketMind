"""The web app image copies every Desk module that the web app imports, and everything those modules require.

17 Oct 2026: the release gate passed (it builds from the full tree) but the client Docker build failed with
"Can't resolve './desk-format.js'": alerts-fx.js had started to require desk-format.js (T-960) and compose.yaml
copied only alerts-fx.js into the image. 24 Oct (T-1574): the Charts Desk list (T-1510) imported desk-model.js, which
the image did not copy either; the React Desk imports more of the Desk's modules. This walks every
`import ... from '.../orchestrator/dashboard/<file>.js'` in mia/web and the require() chain from each, and checks both
the build and the runtime stage copy each file.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "mia" / "orchestrator" / "dashboard"
WEB = ROOT / "mia" / "web"
COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")
SKIP = {"node_modules", ".next", "tests", "test-results"}


def _required(name: str, seen: set[str]) -> set[str]:
    if name in seen:
        return seen
    seen.add(name)
    for dep in re.findall(r"require\(\s*['\"]\./([\w.-]+\.js)['\"]\s*\)", (DASH / name).read_text(encoding="utf-8")):
        _required(dep, seen)
    return seen


def _web_imports() -> set[str]:
    found: set[str] = set()
    for path in WEB.rglob("*"):
        if path.suffix not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"} or SKIP.intersection(path.relative_to(WEB).parts):
            continue
        found.update(re.findall(r"from\s+['\"](?:\.\./)+orchestrator/dashboard/([\w.-]+\.js)['\"]", path.read_text(encoding="utf-8", errors="ignore")))
    return found


def test_web_imports_desk_modules():
    # the walk itself finds the known importers (alerts-fx for the shell, desk-model for Charts and the React Desk)
    assert {"alerts-fx.js", "desk-model.js"} <= _web_imports()


def test_client_image_copies_every_imported_desk_module_and_what_it_requires():
    names: set[str] = set()
    for start in _web_imports():
        _required(start, names)
    # T-1608: both stages copy the whole Desk folder (per-file lines kept missing new imports); every imported module
    # and what it requires must exist in that folder
    assert "COPY orchestrator/dashboard/ /opt/mia/orchestrator/dashboard/" in COMPOSE, "client build stage does not copy the Desk folder"
    assert "COPY --from=build --chown=node:node /opt/mia/orchestrator/dashboard/ /opt/mia/orchestrator/dashboard/" in COMPOSE,         "client runtime stage does not copy the Desk folder"
    for name in sorted(names):
        assert (DASH / name).is_file(), f"web imports {name}, which is not in mia/orchestrator/dashboard"
