"""T-1225 (owner 22 Oct 2026: "no same pages should stay at both places mia and aiad... one role and responsibilities").

Domain `ui` of docs/architecture/owners.yaml: every screen is a page of the web app (mia/web). AIAD is backend only
(models, news ingestion, knowledge/RAG, the AI JSON APIs): it holds no web app, no page and no HTML-serving route. The
separate AIAD web app (aiad/apps/web, port 3100) and the older aiad/apps/workspace preview were retired; these checks
fail if either comes back, or if a second browser app appears anywhere in the repository."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
OWNERS = ROOT / "docs" / "architecture" / "owners.yaml"
SKIP = {"node_modules", ".next", ".venv", "__pycache__", ".pytest_cache"}
PAGE_FILE = re.compile(r"\.(html?|jsx|tsx|vue|svelte)$|^(page|layout)\.(js|ts)$", re.I)
# a FastAPI / Starlette route that serves a page instead of JSON
HTML_SERVING = re.compile(r"HTMLResponse|Jinja2Templates|jinja2|StaticFiles|TemplateResponse|text/html|\.mount\(")


def _files(base: Path):
    for path in base.rglob("*"):
        if path.is_file() and not SKIP & set(path.relative_to(ROOT).parts):
            yield path


def test_owners_yaml_gives_screens_to_the_web_app_only():
    domains = {d["id"]: d for d in yaml.safe_load(OWNERS.read_text(encoding="utf-8"))["domains"]}
    ui = domains["ui"]
    assert ui["owner"]["service"] == "web" and ui["owner"]["modules"] == ["mia/web/"]
    assert "AIAD is backend only" in ui["owner"]["label"]


def test_aiad_holds_no_web_app_and_no_page():
    aiad = ROOT / "aiad"
    assert not (aiad / "apps").exists(), "aiad/apps is retired (T-1225): AI screens are mia/web pages under /ai"
    bad = []
    for path in _files(aiad):
        rel = path.relative_to(ROOT).as_posix()
        if path.name == "package.json":
            bad.append(f"{rel}: a JavaScript app")
        elif PAGE_FILE.search(path.name) or {"app", "pages", "public", "static", "templates"} & set(path.parent.relative_to(aiad).parts):
            if not rel.startswith("aiad/docs/") and not rel.startswith("aiad/tests/"):
                bad.append(f"{rel}: a page or UI asset")
    assert bad == [], "AIAD is backend only; put the screen in mia/web:\n" + "\n".join(bad)


def test_aiad_serves_no_html_routes():
    bad = [f"{p.relative_to(ROOT).as_posix()}:{n}" for p in _files(ROOT / "aiad" / "src") if p.suffix == ".py"
           for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if HTML_SERVING.search(line)]
    assert bad == [], "AIAD serves JSON only (T-1225); an HTML page belongs in mia/web:\n" + "\n".join(bad)


def test_the_web_app_is_the_only_browser_app_in_the_repository():
    apps = []
    # walk the tree, not git: the release gate tests an exported copy that has no .git
    for path in (p for base in ("mia", "aiad", "deploy", "scripts", "tests") for p in _files(ROOT / base)):
        if path.name != "package.json" or {"local-data", "dist", "build", ".docker-context"} & set(path.relative_to(ROOT).parts):
            continue
        rel = path.relative_to(ROOT).as_posix()
        deps = json.loads((ROOT / rel).read_text(encoding="utf-8") or "{}")
        names = {**deps.get("dependencies", {}), **deps.get("devDependencies", {})}
        if {"next", "react", "vue", "svelte"} & set(names):
            apps.append(rel)
    assert apps == ["mia/web/package.json"], f"one browser app (mia/web); found {apps}"
