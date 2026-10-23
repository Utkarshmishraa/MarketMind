#!/usr/bin/env python3
"""T-1253 market-hours hotfix lane: which change may be hotfixed, and the changed-area checks it gets.

Owner, 22 Oct 2026: "keep one light weight hotfix pipeline in place always for market hour fix". The lane deploys ONE
service from a commit after a reduced gate (scripts/hotfix-check.sh, run by `scripts/mm.ps1 hotfix <sha> <service>`).
This module is the rule book, pure functions over the changed paths and the exported tree's text:

* refusals(): the change must touch at most one deployable service, and that one must be the named, hotfixable service;
  no compose / Docker / deploy file, no dependency lock, no schema migration (file or CREATE/ALTER/DROP TABLE in the
  diff), no shared config (mia/config: risk limits, calendars, settings), no shared MIA code (it is in every Python
  image), and every changed source file must be covered by at least one selected test. Those changes wait for 15:45 IST
  and the full gate.
* plan(): the checks. Python service: its test files that import or name a changed module, the changed test files, the
  service's contract tests (wall-clock TIMING files of the release gate run one per process afterwards). Web: the vitest
  files and e2e specs that reach a changed file through the import graph (a spec reaches a component through the page
  route it opens). Always: the ops guards (tests/ops/*guard*.py, this lane's own tests, changed tests/ops files).

  python3 scripts/hotfix_plan.py plan --root <exported tree> --service <svc> --changed <file> [--diff <file>]
      prints the plan as TAB-separated lines (KEY<TAB>item item ...); exit 0, or 3 with REFUSED lines.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath

# T-1495: from the one service list. Hotfixable = tier 1 and not capture; capture services record market data and are
# never rebuilt in market hours (T-1130).
_SERVICES = json.loads((Path(__file__).resolve().parents[1] / "deploy" / "docker" / "services.json")
                       .read_text(encoding="utf-8"))["services"]
HOTFIXABLE = tuple(s["name"] for s in _SERVICES if s["tier"] == 1 and not s["capture"])
CAPTURE = tuple(s["name"] for s in _SERVICES if s["capture"])
# Deployable service -> repository path prefixes whose files enter only that service's image.
OWNED = {
    "web": ("mia/web/",),
    "server": ("mia/server/",),
    "decisions": ("mia/orchestrator/", "mia/replay_lab/", "mia/tests/"),
    "trades": ("mia/trade_tracker/",),
    "market-data": ("mia/insight_data/",),
    "live-signals": ("mia/signal_engine/",),
    "jobs": ("mia/batch_scheduler/",),
    "ai": ("aiad/",),
}
# Files one service owns by path but a second image COPYs too (deploy/docker/compose.yaml, the web build).
ALSO_IN = {"mia/orchestrator/dashboard/alerts-fx.js": "web", "mia/orchestrator/dashboard/desk-format.js": "web"}
# Python services: (directory pytest runs in, its tests directory relative to that directory).
PY_SUITE = {
    "server": ("mia/server", "tests"),
    "decisions": ("mia", "orchestrator/tests"),
    "trades": ("mia", "trade_tracker/tests"),
    "market-data": ("mia", "insight_data/tests"),
}
# The smoke's pages for each service (scripts/post-deploy-smoke.cjs --pages); web = every page.
PAGES = {
    "web": (),
    "server": ("/dashboard", "/news", "/system", "/chart"),
    "decisions": ("/dashboard", "/orchestrator", "/backtesting"),
    "trades": ("/dashboard", "/personal-trades", "/portfolio"),
    "market-data": ("/dashboard", "/market-insight", "/chart"),
}
E2E_MAX = 15   # more specs than this = a shared layout / shell change: not a hotfix
REFUSE_PREFIX = {
    "deploy/": "deploy / compose / Docker files",
    "mia/deploy/": "deploy files",
    "mia/requirements/": "Python dependency locks (rebuilds every image's dependency layer)",
    "mia/config/": "shared config (risk limits, calendars, settings) read by every service",
    "docs/designs/": "runtime design register copied into every image",
}
REFUSE_NAME = {
    "package.json": "a web dependency manifest", "package-lock.json": "a web dependency lock",
    "pyproject.toml": "a Python dependency manifest", "compose.yaml": "a compose file",
    "Dockerfile": "a Dockerfile", "docker-compose.yml": "a compose file",
}
SCHEMA_SQL = re.compile(r"^\+(?!\+\+).*\b(CREATE|ALTER|DROP)\s+(TABLE|INDEX|VIEW|TRIGGER)\b", re.I | re.M)
SRC_EXT = (".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".css", ".html", ".json", ".yaml", ".yml")


def _neutral(path: str) -> bool:
    """Files no image runs: docs, notes, the board, repo tooling and its tests (the ops guards still run)."""
    p = PurePosixPath(path)
    if path.startswith(("docs/designs/",)):
        return False
    return (path.startswith(("docs/", "tests/", "scripts/", ".githooks/", ".claude/", "local-data/"))
            or p.suffix.lower() == ".md" or "/" not in path)


def _is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return ("/tests/" in f"/{path}" or name.startswith("test_") or ".test." in name or ".spec." in name
            or name == "conftest.py")


def services_of(path: str) -> set[str]:
    """The deployable services whose image a changed path enters; {'*shared'} = every Python image; set() = none."""
    if _neutral(path):
        return set()
    hit = {"web"} if path in ALSO_IN else set()
    for svc, prefixes in OWNED.items():
        if path.startswith(prefixes):
            hit.add(svc)
            break
    if not hit and path.startswith("mia/"):
        return {"*shared"}
    if not hit and path.startswith("aiad/"):
        return {"ai"}
    return hit or {"*unknown"}


def refusals(service: str, changed: list[str], diff: str = "") -> list[str]:
    """Why this change may not be hotfixed now (empty = allowed). Order: service, scope, then each file."""
    out: list[str] = []
    if service in CAPTURE:
        out.append(f"{service} captures market data; it is not rebuilt in market hours (T-1130)")
    elif service not in HOTFIXABLE:
        out.append(f"'{service}' is not a hotfix service (one of: {', '.join(HOTFIXABLE)})")
    if not changed:
        out.append("no changed files since the last good deploy")
    touched: set[str] = set()
    for f in changed:
        name = PurePosixPath(f).name
        for prefix, why in REFUSE_PREFIX.items():
            if f.startswith(prefix):
                out.append(f"{f}: {why}")
                break
        else:
            if name in REFUSE_NAME:
                out.append(f"{f}: {REFUSE_NAME[name]}")
            elif not _is_test(f) and ("migrat" in name.lower() or name.lower().endswith(".sql")):
                out.append(f"{f}: a schema migration")
        svcs = services_of(f)
        if "*shared" in svcs:
            out.append(f"{f}: shared MIA code (in every Python image)")
        elif "*unknown" in svcs:
            out.append(f"{f}: not part of a known service")
        touched |= {s for s in svcs if not s.startswith("*")}
    if len(touched) > 1:
        out.append(f"the change touches {len(touched)} services ({', '.join(sorted(touched))}); a hotfix deploys one")
    elif touched and service not in touched:
        out.append(f"the change is in {next(iter(touched))}, not {service}")
    if SCHEMA_SQL.search(diff or ""):
        out.append("the diff adds a CREATE / ALTER / DROP TABLE|INDEX statement: a schema change")
    return out


# ---------------------------------------------------------------- Python selection
def _module_names(rel: str) -> tuple[str, str]:
    """('orchestrator.foo.bar', 'bar') for orchestrator/foo/bar.py; a package's __init__ names the package."""
    parts = list(PurePosixPath(rel).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts), (parts[-1] if parts else "")


def _imports(text: str, dotted: str, stem: str) -> bool:
    if dotted and dotted in text:
        return True
    if not stem:
        return False
    s = re.escape(stem)
    return bool(re.search(rf"(?m)^\s*(from\s+[\w.]*\b{s}\b|from\s+[\w.]+\s+import\s+[^\n#]*\b{s}\b|import\s+[\w.]*\b{s}\b)",
                          text))


def select_python(service: str, changed: list[str], tests: dict[str, str]) -> tuple[list[str], list[str]]:
    """(test files relative to the suite's run dir, changed source files no test covers). ``tests`` maps every test
    file of the suite (relative to its run dir, e.g. 'orchestrator/tests/test_x.py') to its text."""
    run_dir, tdir = PY_SUITE[service]
    base = run_dir.rstrip("/") + "/"
    chosen: set[str] = {t for t in tests if "contract" in PurePosixPath(t).name}
    uncovered: list[str] = []
    for f in changed:
        if not f.startswith(base):
            continue
        rel = f[len(base):]
        if rel in tests:
            chosen.add(rel)
            continue
        if _is_test(f) or not f.endswith(".py"):
            if not _is_test(f) and f.endswith(SRC_EXT):
                hits = {t for t, txt in tests.items() if PurePosixPath(f).name in txt}
                chosen |= hits
                if not hits:
                    uncovered.append(f)
            continue
        dotted, stem = _module_names(rel)
        hits = {t for t, txt in tests.items() if _imports(txt, dotted, stem)}
        chosen |= hits
        if not hits:
            uncovered.append(f)
    return sorted(chosen), uncovered


def select_node(changed: list[str], node_tests: dict[str, str]) -> tuple[list[str], list[str]]:
    """Desk / dashboard JS (mia/orchestrator/dashboard, mia/tests): the node --test files naming a changed file."""
    chosen: set[str] = set()
    uncovered: list[str] = []
    for f in changed:
        if f.startswith("mia/tests/") and f.endswith(".js"):
            chosen.add(f)
        elif f.startswith("mia/orchestrator/dashboard/") and f.endswith((".js", ".html", ".css")):
            stem = PurePosixPath(f).stem
            hits = {t for t, txt in node_tests.items() if re.search(rf"\b{re.escape(stem)}(\.js)?\b", txt)}
            chosen |= hits
            if not hits:
                uncovered.append(f)
    return sorted(chosen), uncovered


# ---------------------------------------------------------------- web (mia/web) selection
_IMPORT_RE = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|require\(\s*|import\s+|export\s[^'"]*?from\s*)['"]([^'"]+)['"]""")
_WEB_EXT = ("", ".js", ".jsx", ".ts", ".tsx", ".mjs", "/index.js", "/index.jsx", "/index.ts", "/index.tsx")


def _resolve(spec: str, importer: str, files: set[str]) -> str | None:
    if spec.startswith("@/"):
        base = PurePosixPath(spec[2:])
    elif spec.startswith("."):
        base = PurePosixPath(importer).parent / spec
    else:
        return None
    norm: list[str] = []
    for part in base.parts:
        if part == "..":
            if norm:
                norm.pop()
        elif part != ".":
            norm.append(part)
    stem = "/".join(norm)
    for ext in _WEB_EXT:
        if stem + ext in files:
            return stem + ext
    return None


def importers(sources: dict[str, str]) -> dict[str, set[str]]:
    """Reverse import graph of mia/web (paths relative to mia/web): file -> files that import it directly."""
    files = set(sources)
    rev: dict[str, set[str]] = {}
    for f, text in sources.items():
        for spec in _IMPORT_RE.findall(text):
            target = _resolve(spec, f, files)
            if target and target != f:
                rev.setdefault(target, set()).add(f)
    return rev


def _reach(start: str, rev: dict[str, set[str]]) -> set[str]:
    seen, todo = {start}, [start]
    while todo:
        for nxt in rev.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def _route_of(app_file: str) -> str | None:
    """'/personal-trades' for app/personal-trades/page.jsx (route groups and the api tree aside); '/' for app/page.jsx;
    '*' for the root layout (every route)."""
    p = PurePosixPath(app_file)
    if not p.parts or p.parts[0] != "app" or (len(p.parts) > 1 and p.parts[1] == "api"):
        return None
    segs = [s for s in p.parts[1:-1] if not (s.startswith("(") and s.endswith(")"))]
    if p.name.startswith(("layout.", "template.")) and not segs:
        return "*"
    return "/" + "/".join(segs) if segs else "/"


def select_web(changed: list[str], sources: dict[str, str], specs: dict[str, str]) -> tuple[list[str], list[str], list[str]]:
    """(vitest files, e2e specs, uncovered changed files), all relative to mia/web. ``sources`` = every non-e2e file
    of mia/web (unit tests included), ``specs`` = tests/e2e/*.spec.ts texts."""
    rev = importers(sources)
    unit = {f for f in sources if f.startswith("tests/") and ".test." in f}
    vitest: set[str] = set()
    e2e: set[str] = set()
    uncovered: list[str] = []
    for full in changed:
        if not full.startswith("mia/web/"):
            continue
        f = full[len("mia/web/"):]
        if f in specs:
            e2e.add(f)
            continue
        if f in unit:
            vitest.add(f)
            continue
        if not f.endswith(SRC_EXT) or f.startswith("tests/e2e/__screenshots__/"):
            continue
        reached = _reach(f, rev)
        v = reached & unit
        routes = {r for r in (_route_of(x) for x in reached) if r}
        hits = {s for s, txt in specs.items()
                if "*" in routes or any(re.search(rf"""goto\(\s*[`'"]{re.escape(r)}(?:[`'"?#]|/[^`'"]*[`'"])""", txt)
                                        for r in routes)}
        vitest |= v
        e2e |= hits
        if not v and not hits:
            uncovered.append(full)
    return sorted(vitest), sorted(e2e), uncovered


def ops_guards(changed: list[str], ops_files: list[str]) -> list[str]:
    """tests/ops guards every hotfix runs: *guard* files, this lane's tests, and changed tests/ops files."""
    keep = {f for f in ops_files if "guard" in PurePosixPath(f).name or "hotfix" in PurePosixPath(f).name}
    keep |= {f for f in changed if f.startswith("tests/ops/") and f.endswith(".py") and f in ops_files}
    return sorted(keep)


def timing_files(gate_text: str) -> set[str]:
    """The release gate's wall-clock-sensitive files (its TIMING list), repo-relative."""
    m = re.search(r"^TIMING=\(\n(.*?)^\)", gate_text, re.S | re.M)
    return set(m.group(1).split()) if m else set()


def plan(service: str, changed: list[str], read, listdir, diff: str = "", gate_text: str = "") -> dict:
    """The whole decision. ``read(path)`` -> text of a repo-relative file (or ''); ``listdir(prefix, suffixes)`` ->
    repo-relative files under prefix. Returns {'refused': [...]} or the checks."""
    refused = refusals(service, changed, diff)
    if refused:
        return {"refused": refused}
    out: dict = {"service": service, "pytest": [], "pytest_timing": [], "run_dir": "", "node": [], "jscheck": [],
                 "vitest": [], "e2e": [], "pages": list(PAGES.get(service, ()))}
    uncovered: list[str] = []
    if service in PY_SUITE:
        run_dir, tdir = PY_SUITE[service]
        tests = {f[len(run_dir) + 1:]: read(f) for f in listdir(f"{run_dir}/{tdir}/", (".py",))
                 if PurePosixPath(f).name.startswith("test_")}
        chosen, unc = select_python(service, changed, tests)
        uncovered += unc
        timing = {t[len(run_dir) + 1:] for t in timing_files(gate_text) if t.startswith(run_dir + "/")}
        out["run_dir"] = run_dir
        out["pytest"] = [t for t in chosen if t not in timing]
        out["pytest_timing"] = [t for t in chosen if t in timing]
    if service == "decisions":
        node_tests = {f: read(f) for f in listdir("mia/tests/", (".js",))}
        chosen, unc = select_node(changed, node_tests)
        out["node"] = chosen
        out["jscheck"] = [f for f in changed if f.startswith("mia/orchestrator/dashboard/") and f.endswith(".js")]
        uncovered = [u for u in uncovered if not u.startswith("mia/orchestrator/dashboard/")] + unc
    if service == "web":
        files = listdir("mia/web/", SRC_EXT)
        sources = {f[len("mia/web/"):]: read(f) for f in files
                   if not f.startswith(("mia/web/tests/e2e/", "mia/web/node_modules/", "mia/web/.next/"))}
        specs = {f[len("mia/web/"):]: read(f) for f in files
                 if f.startswith("mia/web/tests/e2e/") and f.endswith(".spec.ts")}
        vitest, e2e, unc = select_web(changed, sources, specs)
        uncovered += unc
        if len(e2e) > E2E_MAX:
            return {"refused": [f"the change reaches {len(e2e)} e2e specs (more than {E2E_MAX}: a shared layout or shell "
                                "change); it waits for the full gate after 15:45"]}
        out["vitest"], out["e2e"] = vitest, e2e
    if uncovered:
        return {"refused": [f"{u}: no test reaches this file; a hotfix ships with a test that covers it"
                            for u in uncovered]}
    out["ops"] = ops_guards(changed, listdir("tests/ops/", (".py",)))
    return out


def _fs(root: Path):
    def read(rel: str) -> str:
        try:
            return (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def listdir(prefix: str, suffixes: tuple[str, ...]) -> list[str]:
        base = root / prefix
        if not base.is_dir():
            return []
        skip = {"node_modules", ".next", "__pycache__", ".git"}
        return sorted(p.relative_to(root).as_posix() for p in base.rglob("*")
                      if p.is_file() and p.suffix in suffixes and not skip & set(p.relative_to(root).parts))
    return read, listdir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hotfix_plan")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--root", required=True, help="the exported tree of the commit")
    p.add_argument("--service", required=True)
    p.add_argument("--changed", required=True, help="file with one changed repo-relative path per line")
    p.add_argument("--diff", help="file with the unified diff base..sha")
    a = ap.parse_args(argv)
    root = Path(a.root)
    changed = [ln.strip() for ln in Path(a.changed).read_text(encoding="utf-8").splitlines() if ln.strip()]
    diff = Path(a.diff).read_text(encoding="utf-8", errors="replace") if a.diff else ""
    read, listdir = _fs(root)
    result = plan(a.service, changed, read, listdir, diff, read("scripts/release-gate.sh"))
    if "refused" in result:
        for r in result["refused"]:
            print(f"REFUSED\t{r}")
        return 3
    for key in ("service", "run_dir"):
        print(f"{key.upper()}\t{result[key]}")
    for key in ("pytest", "pytest_timing", "node", "jscheck", "vitest", "e2e", "ops", "pages"):
        print(f"{key.upper()}\t{' '.join(result[key])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
