"""The web app image copies every Desk module that the web app imports, and everything those modules require.

17 Oct 2026: the release gate passed (it builds from the full tree) but the client Docker build failed with
"Can't resolve './desk-format.js'": alerts-fx.js had started to require desk-format.js (T-960) and compose.yaml
copied only alerts-fx.js into the image. 24 Oct 2026 (T-1575, found by `mm dev up`): the same failure again for
desk-model.js, which the Charts list (components/chart/desk-list.js, T-1510) imports, because this guard walked only
alerts-fx.js. Now the roots are every orchestrator/dashboard file any web source (not its tests) imports or requires,
then their require() chain; both the build and the runtime stage must copy each file.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASH = ROOT / "mia" / "orchestrator" / "dashboard"
WEB = ROOT / "mia" / "web"
WEB_IMPORT = re.compile(r"""(?:from\s+|require\(\s*|import\(\s*)['"][./]*orchestrator/dashboard/([\w.-]+\.js)['"]""")


def _web_roots() -> set[str]:
    roots = set()
    for path in WEB.rglob("*"):
        rel = path.relative_to(WEB).parts
        if not path.is_file() or path.suffix not in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
            continue
        if rel[0] in {"node_modules", ".next", "tests", "test-results"}:
            continue
        roots.update(WEB_IMPORT.findall(path.read_text(encoding="utf-8", errors="replace")))
    return roots


COMPOSE = (ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8")


def _required(name: str, seen: set[str]) -> set[str]:
    if name in seen:
        return seen
    seen.add(name)
    for dep in re.findall(r"require\(\s*['\"]\./([\w.-]+\.js)['\"]\s*\)", (DASH / name).read_text(encoding="utf-8")):
        _required(dep, seen)
    return seen


def test_client_image_copies_every_desk_module_the_web_app_imports_and_their_requires():
    roots = _web_roots()
    assert {"alerts-fx.js", "desk-model.js"} <= roots, roots   # the pattern still finds the known imports
    seen: set[str] = set()
    for root in roots:
        _required(root, seen)
    for name in sorted(seen):
        build = f"COPY orchestrator/dashboard/{name} /opt/mia/orchestrator/dashboard/{name}"
        runtime = f"COPY --from=build --chown=node:node /opt/mia/orchestrator/dashboard/{name} /opt/mia/orchestrator/dashboard/{name}"
        assert build in COMPOSE, f"client build stage does not copy {name}"
        assert runtime in COMPOSE, f"client runtime stage does not copy {name}"
