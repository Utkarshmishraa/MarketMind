#!/usr/bin/env python3
"""Deploy planning: which tests a change needs, and which services an in-session deploy restarts.

* impact() (T-2123): the change-impact gate's selection for every area (scripts/impact-gate.sh), the default of every
  release: the tests that reach the changed files (Python and web through their import graphs, the Desk's node tests and
  the PowerShell stubbed tests by name), plus the always-run lists of tests/impact-always.txt.
* reached_services() / session_plan() (T-3802, owner 17 Nov 2026: only the collector deploy is blocked in market hours):
  inside the session hold a gated deploy restarts only the app services the change reaches; market-data only with the
  owner's written reason; a change that reaches the collector waits for `mm deploy collector` after the session.
* backtest_check() (T-2269): a change to a backtest fingerprint file is a note (the deploy queues the rebuild); since
  17 Nov 2026 it is allowed in session too (the rebuild is queued for the after-close chain).

The market-hours hotfix lane (T-1253: one service, one commit naming a P0/P1 ticket, its own reduced checks) is retired
(T-3802): every deploy carries the change-impact gate, and in session the plan below.

  python3 scripts/hotfix_plan.py impact --root <exported tree> --changed <file> [--diff <file>] [--cache <file>]
  python3 scripts/hotfix_plan.py session --repo <repo> --sha <sha> --running <svc>=<sha> ... [--service <svc> ...]
      [--owner-reason]      RESTART / WAIT / KEEP / NOTE lines for scripts/mm.ps1 deploy and rollback in session
  python3 scripts/hotfix_plan.py backtest --repo <repo> --base <last good sha> --sha <sha>
      NOTE lines for a backtest fingerprint change (scripts/mm.ps1 deploy)
Standard library only.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath

# T-1495: from the one service list (capture services record market data; services.json `session` says what a deploy
# may do to each inside the session hold, T-3802).
_SERVICES = json.loads((Path(__file__).resolve().parents[1] / "deploy" / "docker" / "services.json")
                       .read_text(encoding="utf-8"))["services"]
CAPTURE = tuple(s["name"] for s in _SERVICES if s["capture"])
# T-1532: the per-service facts live in the services.json rows (never a second per-service table here):
#   owns         repository path prefixes of the service's own code (session_plan's entry files)
OWNED = {s["name"]: tuple(s["owns"]) for s in _SERVICES}
DESK_LOGIC = "core/web/lib/desk-logic/"   # T-1745: the Desk's shared logic modules (web image; node tests in core/tests)
SCHEMA_SQL = re.compile(r"^\+(?!\+\+).*\b(CREATE|ALTER|DROP)\s+(TABLE|INDEX|VIEW|TRIGGER)\b", re.I | re.M)
SRC_EXT = (".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".css", ".html", ".json", ".yaml", ".yml")


def _is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return ("/tests/" in f"/{path}" or name.startswith("test_") or ".test." in name or ".spec." in name
            or name == "conftest.py")


def select_node(changed: list[str], node_tests: dict[str, str]) -> tuple[list[str], list[str]]:
    """The Desk's shared logic (core/web/lib/desk-logic, T-1745) and core/tests: the node --test files naming a changed file."""
    chosen: set[str] = set()
    uncovered: list[str] = []
    for f in changed:
        if f.startswith("core/tests/") and f.endswith(".js"):
            if f in node_tests:   # a node test this change deleted is not run (29 Oct: the gate ran a deleted file)
                chosen.add(f)
        elif f.startswith(DESK_LOGIC) and f.endswith(".js"):
            stem = PurePosixPath(f).stem
            hits = {t for t, txt in node_tests.items() if re.search(rf"\b{re.escape(stem)}(\.js)?\b", txt)}
            chosen |= hits
            if not hits:
                uncovered.append(f)
    return sorted(chosen), uncovered


# ---------------------------------------------------------------- web (core/web) selection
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
    """Reverse import graph of core/web (paths relative to core/web): file -> files that import it directly."""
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


# T-4049 (17 Nov 2026: t2357-card-grid and t3663-page-packing read every stylesheet by path, so a CSS change did not
# select them in the authors' runs and failed the gate): a unit test that lists folders is a "walker"; it runs when a
# file of a kind it filters on (".css", "jsx?", ...) changes. Found by its text, so a new walker needs no list (the
# Python walkers are guards: tests/ops/test_t1704_guard_manifest.py keeps them in tests/guards.txt).
_WALK_RE = re.compile(r"\b(readdirSync|readdir|opendirSync|opendir|globSync|glob)\s*\(")


def walks_kind(text: str, path: str) -> bool:
    """A unit test (text) lists folders and filters on the kind of ``path`` (its extension; js/ts also as jsx?/tsx?)."""
    ext = PurePosixPath(path).suffix.lstrip(".")
    if not ext or not _WALK_RE.search(text):
        return False
    kinds = [re.escape(ext)] + ([re.escape(ext) + r"x\?"] if ext in ("js", "ts") else [])
    return any(re.search(rf"(?<![\w-]){k}(?![\w-])", text) for k in kinds)


def select_web(changed: list[str], sources: dict[str, str]) -> tuple[list[str], list[str]]:
    """(vitest files, uncovered changed files), relative to core/web / repo-relative. ``sources`` = every non-e2e file of
    core/web (unit tests included). T-2123: Playwright specs are not selected (the nightly full suite runs them).
    T-4049: also the unit tests that read a changed file by path (name it) or list its folder by kind (walks_kind), and
    for a data file outside core/web (core/config/ui/layout.json) the unit tests naming it; neither changes which files
    count as uncovered (the fail-safe "every vitest file" stays as it was)."""
    rev = importers(sources)
    unit = {f for f in sources if f.startswith("tests/") and ".test." in f}
    vitest: set[str] = set()
    uncovered: list[str] = []
    for full in changed:
        if full.startswith("core/web/tests/e2e/"):
            continue
        if not full.startswith("core/web/"):
            if not full.endswith(".py") and full.endswith(SRC_EXT):
                vitest |= {t for t in unit if _mentions(sources[t], full)}
            continue
        f = full[len("core/web/"):]
        if f in unit:
            vitest.add(f)
            continue
        if not f.endswith(SRC_EXT) or f not in sources:   # 17 Nov gate: a deleted file has nothing left to test
            continue
        v = _reach(f, rev) & unit
        if not v:
            # 17 Nov gate (7c2883c2): a file no module imports (server.mjs, the generated architecture.json) is tested by
            # the unit tests that name it; only a file nothing reaches or names runs every vitest file
            v = {t for t in unit if _mentions(sources[t], full) or _mentions(sources[t], f)}
        if not v:
            uncovered.append(full)
        vitest |= v
        vitest |= {t for t in unit if _mentions(sources[t], full) or _mentions(sources[t], f) or walks_kind(sources[t], f)}
    return sorted(vitest), uncovered


def _source_scan():
    """tests/ops/architecture/source_scan.py: the one reader of the timing marker (T-1709)."""
    spec = importlib.util.spec_from_file_location(
        "mm_source_scan", Path(__file__).resolve().parents[1] / "tests" / "ops" / "architecture" / "source_scan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def timing_files(tests: dict[str, str]) -> set[str]:
    """T-1709: the files of `tests` (path -> text) that carry `pytestmark = pytest.mark.timing` (the release gate's
    wall-clock-sensitive files, run one per process afterwards)."""
    scan = _source_scan()
    return {f for f, text in tests.items() if scan.has_timing_marker(text)}


GATE_STORE = "core/backtest/core/gate_store.py"


def backtest_inputs(read) -> set[str]:
    """T-1358: the repo paths of the backtest fingerprint, read from the tree's own gate_store.py with ast (standard
    library only): IMPLEMENTATION_FILES (relative to core/) and, T-2269, VERSIONED_CONFIG (core/config/). The one place
    the list is read; never copied. Empty when the file cannot be parsed."""
    try:
        tree = ast.parse(read(GATE_STORE))
    except SyntaxError:
        return set()
    out: set[str] = set()
    for node in tree.body:
        name = next((t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)), "")
        if name in ("IMPLEMENTATION_FILES", "VERSIONED_CONFIG"):
            try:
                out |= {f"core/{n}" if name == "IMPLEMENTATION_FILES" else f"core/config/{n}" for n in ast.literal_eval(node.value)}
            except ValueError:
                return set()
    return out


REBUILD_NOTE = ("the deploy queues the backtest rebuild when ideas or jobs restarts (python -m "
                "backtest.core.stale_check --request in the jobs service, deploy/docker/Run-Docker.ps1): a request "
                "after the morning cut-off is rebuilt by the after-close chain (core/jobs/loop.py rebuild_plan); until "
                "then the Ideas cards show the previous build's figures labelled as such")


def backtest_check(changed: list[str], read) -> list[str]:
    """T-2269 / T-3802: the note for a change that touches a backtest fingerprint file (gate_store.py's own lists). Since
    17 Nov 2026 it is allowed in session as well: a deploy only queues the rebuild."""
    hit = sorted(set(changed) & backtest_inputs(read))
    if not hit:
        return []
    return [f"changes the backtest fingerprint ({', '.join(hit)}): {REBUILD_NOTE}"]


# ================================================================ T-2123: the change-impact gate (every release)
# Owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes; industry standard". The changed-area
# selection is the default for every change: impact() maps the changed paths to their areas and selects
# the tests that reach them (Python through the import graph, web through the import graph to its vitest files, the
# Desk's node tests and the PowerShell stubbed tests by name), plus the always-run lists of tests/impact-always.txt
# (safety every time; integrity when a store schema changed; collector continuity when capture code changed). A
# changed source file no test reaches runs its whole area suite (fail safe: more tests, never fewer). The guard
# manifest (tests/guards.txt: architecture lane) is run by the runner itself (scripts/impact-gate.sh), so it is left out
# here. T-2307 (owner 29 Oct 2026): a change that can alter what the browser draws (web code, styles, the Playwright
# set, or the UI tokens of core/config/ui/) also runs the Playwright browser set, the list BROWSER_SET of
# core/web/playwright.config.ts (PLAYWRIGHT line); a change to Vitest files only does not. The nightly full suite runs it too.
ALWAYS_FILE = "tests/impact-always.txt"
BROWSER_CONFIG = "core/web/playwright.config.ts"
BROWSER_INPUTS = ("core/web/", "core/config/ui/")
# T-3643 (15 Nov 2026: a TypeScript error passed the gate while the browser set was off and broke the deploy's next
# build): any change to the client or the UI tokens it imports also runs the web type check of next build on its own
# (TYPECHECK line, scripts/web-typecheck.cjs), whatever deploy/ops.conf PLAYWRIGHT_OFF_UNTIL says.
WEB_TSCONFIG = "core/web/tsconfig.json"


def browser_set_needed(changed: list[str]) -> list[str]:
    """T-2307: the changed paths that can alter what the browser draws (every core/web path but a Vitest file, and the UI
    tokens); non-empty = the browser set runs."""
    return [c for c in changed if c.startswith(BROWSER_INPUTS) and not (
        c.startswith("core/web/tests/") and not c.startswith("core/web/tests/e2e/") and ".test." in PurePosixPath(c).name)]
PY_ROOTS = (("core/broker/", ""), ("core/", ""), ("ai/src/", ""))   # repo prefix -> import root (PYTHONPATH order)
PS_TESTS = "deploy/docker/tests/"
AREA_PREFIX = (   # path prefix -> area (first match wins); services.json `owns` give the service areas
    ("core/config/", "config"), ("core/requirements/", "config"), ("docs/designs/", "config"),
    ("deploy/", "deploy tooling"), ("scripts/", "deploy tooling"), ("tests/ops/", "deploy tooling"),
    (".githooks/", "deploy tooling"), ("core/deploy/", "deploy tooling"), ("core/scripts/", "deploy tooling"),
    ("tests/", "deploy tooling"),
)


def area_of(path: str) -> str:
    """The one area a changed path belongs to: a service name (services.json owns), config, shared (other core code in
    every Python image), deploy tooling, or '' (docs, notes, the board: nothing runs them)."""
    for prefix, area in AREA_PREFIX:
        if path.startswith(prefix):
            return area
    if path.startswith("docs/") or PurePosixPath(path).suffix.lower() == ".md" or "/" not in path:
        return ""
    for svc, prefixes in OWNED.items():
        if path.startswith(prefixes):
            return svc
    if path.startswith("ai/"):
        return "ai"
    return "shared" if path.startswith("core/") else ""


def _module_of(path: str) -> list[str]:
    """The import names of a repo .py file under each import root (core/broker/src/x.py is both src.x and server.src.x)."""
    out = []
    for prefix, _ in PY_ROOTS:
        if path.startswith(prefix):
            parts = list(PurePosixPath(path[len(prefix):]).with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            if parts:
                out.append(".".join(parts))
    return out


_STMT_FIELDS = ("body", "orelse", "finalbody", "handlers", "cases")


def _import_nodes(tree: ast.AST):
    """Every Import / ImportFrom of a module, also inside functions, classes, if / try / with / match blocks: the same
    nodes ast.walk finds (an import is a statement, so only statement lists can hold one), without walking every
    expression. Pipeline 17 Nov 2026: ast.walk was 10 of the plan's 16 s (2,756 files, 4.4 M nodes)."""
    stack = list(getattr(tree, "body", []))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
            continue
        for field in _STMT_FIELDS:
            children = getattr(node, field, None)
            if isinstance(children, list):
                stack.extend(c for c in children if isinstance(c, ast.AST))


def _imported(text: str, path: str) -> set[str]:
    """Every dotted name a module imports (absolute, and relative ones resolved against its package), with the
    `from a import b` member names as a.b candidates. A file that does not parse imports nothing."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    names: set[str] = set()
    pkg = _module_of(path)
    here = pkg[0].split(".") if pkg else []
    is_pkg = PurePosixPath(path).name == "__init__.py"
    for node in _import_nodes(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = here if is_pkg else here[:-1]
                up = up[: len(up) - (node.level - 1)] if node.level > 1 else up
                base = ".".join(up + ([base] if base else []))
            if base:
                names.add(base)
            names |= {f"{base}.{a.name}" if base else a.name for a in node.names}
    return names


def python_graph(sources: dict[str, str], cache: dict | None = None) -> dict[str, set[str]]:
    """Reverse import graph over repo .py files: file -> files that import it (or a module inside its package).
    ``cache`` (Pipeline 17 Nov 2026: parsing was 5 of the plan's 8 s): path -> [sha1 of the text, imported names]; an
    entry whose text is unchanged is reused, every other file is parsed and its entry replaced (the caller saves it)."""
    by_name: dict[str, str] = {}
    for f in sources:
        for name in _module_of(f):
            by_name.setdefault(name, f)
    rev: dict[str, set[str]] = {}
    for f, text in sources.items():
        if cache is None:
            imported = _imported(text, f)
        else:
            digest = hashlib.sha1(text.encode("utf-8", "surrogatepass")).hexdigest()
            hit = cache.get(f)
            if isinstance(hit, list) and len(hit) == 2 and hit[0] == digest:
                imported = set(hit[1])
            else:
                imported = _imported(text, f)
                cache[f] = [digest, sorted(imported)]
        for name in imported:
            parts = name.split(".")
            for i in range(len(parts), 0, -1):
                target = by_name.get(".".join(parts[:i]))
                if target:
                    for j in range(1, i + 1):   # importing a.b.c runs a/__init__ and a/b/__init__ too
                        parent = by_name.get(".".join(parts[:j]))
                        if parent and parent != f:
                            rev.setdefault(parent, set()).add(f)
                    break
    return rev


def suite_of(test: str) -> str:
    """The directory a Python test file runs from (its suite's run dir), as the release gate runs it."""
    if test.startswith("core/broker/"):
        return "core/broker"
    if test.startswith("ai/"):
        return "ai"
    if test.startswith("core/"):
        return "core"
    return "."


# T-4154 (19 Nov 2026): a route of a proxied service added, removed or renamed (its decorator line in the diff), or
# the browser's route table itself changed
ROUTE_LINE = re.compile(r"^[+-](?![+-])\s*@\w+\.(?:get|post|put|patch|delete|api_route|websocket)\(", re.M)
ROUTE_TABLES = ("core/web/lib/front-door-routes.json", "core/web/lib/service-write-routes.js")


def read_always(text: str) -> dict[str, list[str]]:
    """tests/impact-always.txt: '<kind> <repo path>' lines (kinds safety, integrity, collector, routes; '#' comments)."""
    out: dict[str, list[str]] = {"safety": [], "integrity": [], "collector": [], "routes": []}
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        kind, _, path = line.partition(" ")
        if kind not in out or not path.strip():
            raise ValueError(f"{ALWAYS_FILE}: bad line {raw!r} (want '<safety|integrity|collector|routes> <path>')")
        out[kind].append(path.strip())
    return out


def _mentions(text: str, path: str) -> bool:
    """A test names a changed file: its repo path, or (a non-Python file) its file name, or (Python) parent/name."""
    p = PurePosixPath(path)
    if path in text:
        return True
    if p.suffix == ".py" and path.startswith(("core/", "ai/")):   # import roots: the graph finds the importers
        return f"{p.parent.name}/{p.name}" in text
    if p.name not in text:   # Pipeline 17 Nov 2026: the regex below needs the name verbatim; skip it (7.7 s of the plan)
        return False
    return bool(re.search(rf"(?<![\w.-]){re.escape(p.name)}(?![\w-])", text))


def _naming_deleted(path: str, texts: dict[str, str], tests: set[str], rev: dict[str, set[str]]) -> set[str]:
    """The tests a deleted ``path`` can still break: tests that name it (path, file name, its import name) and the tests
    that reach a source file still naming it."""
    pats = []
    if path.endswith(".py"):
        for mod in _module_of(path):
            pkg, _, last = mod.rpartition(".")
            pats.append(re.compile(rf"(?<![\w.]){re.escape(mod)}(?![\w])"))
            if pkg:
                pats.append(re.compile(rf"from\s+{re.escape(pkg)}\s+import\s[^\n]*\b{re.escape(last)}\b"))

    def names(txt: str) -> bool:
        return _mentions(txt, path) or any(p.search(txt) for p in pats)

    out = {t for t in tests if names(texts.get(t, ""))}
    for src, txt in texts.items():
        if src not in tests and not _is_test(src) and src.startswith(("core/", "ai/")) and names(txt):
            out |= {t for t in _reach(src, rev) if t in tests}
    return out


def impact(changed: list[str], read, listdir, diff: str = "", guards: tuple[str, ...] = (), cache: dict | None = None) -> dict:
    """The change-impact plan of one change set. ``read``/``listdir`` as in plan(); ``guards`` = the guard manifest's
    entries (tests/guards.txt, run by the runner first), left out of the selection. Returns
    {areas, pytest: {run_dir: [test files relative to it]}, timing: {run_dir: [...]}, vitest, vitest_all, node, ps,
     always: {kind: count}, full: [why a whole suite runs], skipped: [...], playwright: the browser set's config or '',
     typecheck: the client's tsconfig (T-3643: the web type check runs) or ''}."""
    changed = [c for c in changed if c]
    areas = sorted({a for a in (area_of(c) for c in changed) if a})
    py_files = [f for f in listdir("core/", (".py",)) + listdir("ai/", (".py",)) + listdir("tests/", (".py",))
                if "/node_modules/" not in f]
    texts = {f: read(f) for f in py_files}
    # tests/fixtures/** are sample projects (aiad bugfix trials: broken on purpose); pytest's norecursedirs skips them in
    # the full gate (ai/pyproject.toml), so the impact selection never lists them either (29 Oct gate failure)
    tests = {f for f in py_files if _is_test(f) and PurePosixPath(f).name.startswith("test_")
             and not f.startswith("core/tests/") and "/fixtures/" not in f and not f.startswith("tests/fixtures/")}
    def guarded(t: str) -> bool:
        return any(t == e or t.startswith(e.rstrip("/") + "/") for e in guards)

    rev = python_graph({f: t for f, t in texts.items() if f.startswith(("core/", "ai/"))}, cache)
    chosen: set[str] = set()
    full: list[str] = []
    vitest: set[str] = set()
    vitest_all = False
    node: set[str] = set()
    ps: set[str] = set()
    ps_tests = [f for f in listdir(PS_TESTS, (".ps1",)) if PurePosixPath(f).name.startswith("Test-")]
    node_tests = {f: read(f) for f in listdir("core/tests/", (".js",))}
    web_changed: list[str] = []
    web_named: list[str] = []

    readers: list[list[str]] = []

    def web_readers() -> list[str]:
        """The Python tests that build a path into the client (computed once, only when a client file changed)."""
        if not readers:
            readers.append([t for t in tests if "web" in texts.get(t, "")])
        return readers[0]

    def whole(dir_prefix: str, why: str) -> None:
        hits = {t for t in tests if t.startswith(dir_prefix)}
        if hits:
            chosen.update(hits)
            full.append(f"{dir_prefix} (all {len(hits)} files): {why}")

    for f in changed:
        name = PurePosixPath(f).name
        if f in tests:
            chosen.add(f)
            continue
        if name == "conftest.py":
            whole(str(PurePosixPath(f).parent) + "/", f"{f} changed")
            continue
        if f.startswith("core/web/"):
            web_changed.append(f)
            # T-4154 (nightly 18 Nov: tests/ops/test_t2681 failed on a route-table change no gate had run it for): a
            # Python test may read a client file by path (front-door-routes.json, a stylesheet, a config): it runs too
            chosen |= {t for t in web_readers() if _mentions(texts.get(t, ""), f)}
            continue
        if f.startswith("core/tests/") and f.endswith(".js"):
            if f in node_tests:   # a node test the change deleted is not run (29 Oct gate)
                node.add(f)
            continue
        if f.startswith(PS_TESTS) and name.startswith("Test-") and f.endswith(".ps1"):
            if f in ps_tests:   # a Windows script test the change deleted is not run (30 Oct gate)
                ps.add(f)
            continue
        if not area_of(f) or not f.endswith(SRC_EXT + (".ps1", ".sh", ".txt", ".toml", ".sql", ".ini", ".cfg")):
            continue
        p = PurePosixPath(f)
        if f not in listdir(f"{p.parent}/", (p.suffix,)):
            # 17 Nov gate (7c2883c2): a file the change deleted is never a whole suite; what still names it (a stale
            # import or path) is what can break: those tests, and the tests that reach a source still naming it, run
            chosen |= _naming_deleted(f, texts, tests, rev)
            continue
        if not f.endswith(".py") and f.endswith(SRC_EXT):
            web_named.append(f)   # T-4049: a client unit test may read it by path (select_web)
        hits: set[str] = set()
        if f.endswith(".py") and f.startswith(("core/", "ai/")):
            reached = _reach(f, rev)
            hits |= {t for t in reached if t in tests}
        hits |= {t for t in tests if _mentions(texts.get(t, ""), f)}
        if not f.endswith(".py"):
            # T-3452: a data file (core/config/kite_limits.yaml) is read by the source modules that name it; the tests
            # that import such a reader directly (test_t413 imports kite_limiter) run too, not only the tests naming
            # the file. One hop only: a reader like shared.contracts is imported almost everywhere (1,386 files)
            for reader in (s for s, txt in texts.items() if s.startswith(("core/", "ai/")) and s not in tests
                           and not _is_test(s) and _mentions(txt, f)):
                hits |= {t for t in rev.get(reader, ()) if t in tests}
        if f.endswith(".ps1"):
            ps |= {t for t in ps_tests if _mentions(read(t), f)}
        if f.startswith(DESK_LOGIC):
            n, _ = select_node([f], node_tests)
            node |= set(n)
        chosen |= hits
        if not hits and not (f.endswith(".ps1") and ps):
            # fail safe: the file's own area suite runs whole
            top = PurePosixPath(f).parts
            if f.startswith("core/broker/"):
                whole("core/broker/tests/", f"no test reaches {f}")
            elif f.startswith("ai/"):
                whole("ai/tests/", f"no test reaches {f}")
            elif f.startswith("core/") and len(top) > 2 and any(t.startswith(f"core/{top[1]}/tests/") for t in tests):
                whole(f"core/{top[1]}/tests/", f"no test reaches {f}")
            elif f.startswith("core/config/"):
                whole("core/ideas/tests/", f"no test names {f} (the settings registry owner reads core/config)")
            elif area_of(f) == "deploy tooling":
                whole("tests/ops/", f"no test reaches {f}")
                if f.endswith(".ps1"):
                    ps |= set(ps_tests)
            else:
                full.append(f"{f}: no test reaches it and it has no area suite (covered by the guard manifest only)")
    if web_changed or web_named:
        files = listdir("core/web/", SRC_EXT)
        sources = {x[len("core/web/"):]: read(x) for x in files
                   if not x.startswith(("core/web/tests/e2e/", "core/web/node_modules/", "core/web/.next/"))}
        v, unc = select_web(web_changed + web_named, sources)
        vitest |= set(v)
        unc_src = unc
        if unc_src:
            vitest_all = True
            full.append(f"core/web vitest (all files): no unit test reaches {', '.join(unc_src[:5])}"
                        + (f" and {len(unc_src) - 5} more" if len(unc_src) > 5 else ""))
        dl = [w for w in web_changed if w.startswith(DESK_LOGIC)]
        if dl:
            n, unc_n = select_node(dl, node_tests)
            node |= set(n)
            if unc_n:
                node |= set(node_tests)
    always = read_always(read(ALWAYS_FILE))
    triggers = {"safety": True,
                "integrity": bool(SCHEMA_SQL.search(diff or "")) or any(
                    not _is_test(c) and ("migrat" in c.lower() or c.lower().endswith(".sql")) for c in changed),
                "collector": any(c.startswith(OWNED[s]) for c in changed for s in CAPTURE),
                "routes": bool(ROUTE_LINE.search(diff or "")) or any(c in ROUTE_TABLES for c in changed)}
    counts = {}
    for kind, paths in always.items():
        if not triggers[kind]:
            counts[kind] = 0
            continue
        hit = set()
        for p in paths:
            hit |= {t for t in tests if t == p or t.startswith(p.rstrip("/") + "/")}
        chosen |= hit
        counts[kind] = len(hit)
    chosen = {t for t in chosen if not guarded(t)}
    timing = timing_files({t: texts.get(t, "") for t in chosen})
    by_dir: dict[str, list[str]] = {}
    by_dir_t: dict[str, list[str]] = {}
    for t in sorted(chosen):
        d = suite_of(t)
        rel = t if d == "." else t[len(d) + 1:]
        (by_dir_t if t in timing else by_dir).setdefault(d, []).append(rel)
    browser = bool(browser_set_needed(changed))
    typecheck = any(c.startswith(BROWSER_INPUTS) for c in changed)
    skipped = [] if browser else ["the Playwright browser set and its next build (no change to what the browser draws)"]
    return {"areas": areas, "pytest": by_dir, "timing": by_dir_t, "vitest": sorted(vitest), "vitest_all": vitest_all,
            "node": sorted(node), "ps": sorted(ps), "always": counts, "full": full, "skipped": skipped,
            "playwright": BROWSER_CONFIG if browser else "", "typecheck": WEB_TSCONFIG if typecheck else ""}


# ================================================================ T-3802: which services an in-session deploy restarts
# Owner, 17 Nov 2026 07:40-07:45: "Only collector deployment should be blocked in market hours ... Fix and optimize it."
# Inside the session hold a gated deploy restarts only the app services the change REACHES (each Python image holds all
# of core/, so the image inputs alone would restart every Python service, market-data included, for any core change):
#   web     a change under core/web/ or core/config/ (its two COPY lines), not a test file
#   ai      ai/ (not tests) and what its image copies from core (core/shared/__init__.py, core/shared/observability/,
#           core/config/logging.yaml); deploy/docker/compose.ai-always.yaml
#   Python  a changed core module some file of the service imports, directly or through others (the import graph), or
#           a non-Python core file that such a file names; jobs' own files are core/jobs/ plus every module
#           core/config/batches.yaml runs
#   env     deploy/ops.conf reaches the services whose compose block reads the values Run-Docker takes from it;
#           deploy/docker/environments.json and compose.yaml every app service; compose.feed.yaml the collector
#   every image: core/deploy/, core/requirements/, context-paths.txt
# Fail closed (safety review 17 Nov, S3): whatever the graph cannot place (a module only loaded by name, e.g. the research
# detectors through importlib, a data file no source names, a runtime doc the image copies) reaches every service whose
# image holds it (the image inputs of deploy/docker/DeployImages.ps1 Get-MmImageInputs).
# The collector (its own image) is never restarted by an app deploy; services.json `session` decides the rest.
SESSION = {s["name"]: s.get("session", "restart") for s in _SERVICES}
APP = tuple(s["name"] for s in _SERVICES if s.get("project") != "feed")
FEED = tuple(s["name"] for s in _SERVICES if s.get("project") == "feed")
PY_SERVICES = tuple(s["name"] for s in _SERVICES if s["name"] not in ("web", "ai"))   # the core Python images (feed too)
AI_FROM_CORE = ("core/shared/__init__.py", "core/config/logging.yaml")
EVERY_IMAGE = ("deploy/docker/context-paths.txt",)
EVERY_IMAGE_PREFIX = ("core/deploy/", "core/requirements/")
BATCHES = "core/config/batches.yaml"
COMPOSE = "deploy/docker/compose.yaml"
CONTEXT = "deploy/docker/context-paths.txt"
OPS_CONF = "deploy/ops.conf"
OPS_ENV = ("${PERF_CAPTURE_ENABLED", "${MM_FREEZE_", "${MIA_FREEZE_", "${JOBS_CPUS", "${MARKETMIND_")   # what Run-Docker passes from it
# safety review S2 / S4: in session a schema change (writer on new code, readers on old) and a dependency lock (every
# image's dependency layer: pip / npm in the build) wait for the session end
LOCK_NAMES = ("package.json", "package-lock.json", "pyproject.toml")
LOCK_PREFIX = ("core/requirements/", "ai/requirements/")
_MODULE_LINE = re.compile(r"(?:^\s*module:\s*|python3?\s+-m\s+)([A-Za-z_][\w.]*)", re.M)


def _entries(sources: dict[str, str], batches: str) -> dict[str, set[str]]:
    """Each Python service's own source files: its services.json `owns` (no tests); jobs also every module batches.yaml
    runs (`module:` rows and `python -m` commands)."""
    by_name: dict[str, str] = {}
    for f in sources:
        for name in _module_of(f):
            by_name.setdefault(name, f)
    out = {svc: {f for f in sources if f.startswith(OWNED[svc]) and not _is_test(f)} for svc in PY_SERVICES}
    if "jobs" in out:
        out["jobs"] |= {by_name[m] for m in _MODULE_LINE.findall(batches) if m in by_name}
    return out


def _doc_res(context: str) -> list[str]:
    return [ln.strip()[3:] for ln in context.splitlines() if ln.strip().startswith("re:")]


def image_services(path: str, context: str = "") -> set[str]:
    """The services whose image holds ``path`` (Get-MmImageInputs, without the build recipe files): the fail-closed
    answer for a path the import graph cannot place."""
    out: set[str] = set()
    if path.startswith(("core/web/", "core/config/")):
        out.add("web")
    if path.startswith("ai/") or path in AI_FROM_CORE or (path.startswith("core/shared/observability/") and "/tests/" not in path):
        out.add("ai")
    if path.startswith("core/") and not path.startswith("core/web/") and path != "core/docs/BOARD.md" \
            and not re.search(r"/(tests|__pycache__)/", path):
        out |= set(PY_SERVICES)
    if path.startswith("docs/") and any(re.search(r, path) for r in _doc_res(context)):
        out |= set(PY_SERVICES)
    return out


IMAGE_RECIPE = ("deploy/docker/compose.yaml", "deploy/docker/context-paths.txt", "deploy/docker/Run-Docker.ps1")


def enters_image(service: str, path: str, context: str = "") -> bool:
    """Does ``path`` enter ``service``'s image (Get-MmImageInputs: its files, plus the build recipe every image shares)?
    scripts/settings_overview.py asks it for ideas (T-2587: same code, earlier build); fails closed on the recipe."""
    if path in IMAGE_RECIPE or path.startswith(EVERY_IMAGE_PREFIX):
        return True
    return service in image_services(path, context)


def compose_readers(compose: str, needles: tuple[str, ...]) -> set[str]:
    """The compose services whose block names one of ``needles`` (standard library only: the block is the lines under
    `  <name>:` up to the next service)."""
    out: set[str] = set()
    name, block = "", []
    for line in compose.splitlines() + ["  __end__:"]:
        m = re.match(r"^  ([A-Za-z0-9][\w-]*):\s*$", line)
        if m:
            if name and any(n in "\n".join(block) for n in needles):
                out.add(name)
            name, block = m.group(1), []
        elif name:
            block.append(line)
    return out


_DOTTED = re.compile(r"\b([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+)")


def dynamic_edges(rev: dict[str, set[str]], sources: dict[str, str], data: dict[str, str]) -> None:
    """S3: a module loaded by name (importlib.import_module of a name a registry file holds, e.g. the research detectors
    of core/backtest/studies/research_rules*.yaml) counts as imported by every source that loads modules by name.
    Mutates ``rev`` (file -> importers)."""
    loaders = {f for f, t in sources.items() if "import_module(" in t and not _is_test(f)}
    if not loaders:
        return
    by_name: dict[str, str] = {}
    for f in sources:
        for name in _module_of(f):
            by_name.setdefault(name, f)
    for text in data.values():
        for m in set(_DOTTED.findall(text)):
            f = by_name.get(m)
            if f:
                rev.setdefault(f, set()).update(loaders - {f})


def reached_services(changed: list[str], sources: dict[str, str], batches: str = "", compose: str = "",
                     context: str = "", data: dict[str, str] | None = None) -> dict[str, list[str]]:
    """{service: [the changed files that reach it]} for every service of services.json (app and feed). ``sources`` =
    every .py file of core/ and ai/ at the deployed commit (repo path -> text); ``batches`` / ``compose`` / ``context``
    = its batches.yaml, compose.yaml and context-paths.txt; ``data`` = its core/ YAML files (the registries that name
    modules loaded by name)."""
    rev = python_graph({f: t for f, t in sources.items() if f.startswith(("core/", "ai/"))})
    dynamic_edges(rev, sources, data or {})
    entries = _entries(sources, batches)
    out: dict[str, list[str]] = {s["name"]: [] for s in _SERVICES}

    def hit(svcs, f: str) -> None:
        for svc in svcs:
            if svc in out and f not in out[svc]:
                out[svc].append(f)

    for f in changed:
        name = PurePosixPath(f).name
        if not f or _is_test(f):
            continue
        if f in EVERY_IMAGE or f.startswith(EVERY_IMAGE_PREFIX):
            hit(out, f)
            continue
        if f in (COMPOSE, "deploy/docker/environments.json"):
            hit(APP, f)
            continue
        if f == "deploy/docker/compose.feed.yaml":
            hit(FEED, f)
            continue
        if f == "deploy/docker/compose.ai-always.yaml":
            hit(["ai"], f)
            continue
        if f == OPS_CONF:
            readers = compose_readers(compose, OPS_ENV) if compose else set(APP)
            hit([s for s in APP if s in readers] or APP, f)
            continue
        if f.startswith("docs/"):
            hit(image_services(f, context), f)   # a runtime doc the context copies (S3); any other doc: nothing
            continue
        if name.endswith(".md") and not any(_mentions(t, f) for t in sources.values()):
            continue   # notes in core/ no code reads
        if f.startswith("core/web/") or f.startswith("core/config/"):
            hit(["web"], f)
        if f.startswith("ai/") or f in AI_FROM_CORE or (f.startswith("core/shared/observability/") and "/tests/" not in f):
            hit(["ai"], f)
        if not f.startswith("core/") or f.startswith("core/web/"):
            continue
        if f.endswith(".py"):
            starts = {f}
        else:
            starts = {s for s, t in sources.items() if s.startswith("core/") and not _is_test(s) and _mentions(t, f)}
            if f == BATCHES:
                starts.add("core/jobs/loop.py")
        reach: set[str] = set()
        for s in starts:
            reach |= _reach(s, rev)
        placed = [svc for svc in PY_SERVICES if reach & entries[svc]]
        if not placed:   # S3: the graph cannot place it (loaded by name, read by path): every image that holds it
            placed = sorted(image_services(f, context) & set(PY_SERVICES))
        hit(placed, f)
    return out


def session_blockers(changed: list[str], diff: str = "") -> list[str]:
    """S2 / S4: what makes a change wait for the session end whatever is named: a schema change (a migration file or
    CREATE / ALTER / DROP TABLE|INDEX in the diff) or a dependency lock (every image's dependency layer is rebuilt)."""
    out = []
    for f in changed:
        name = PurePosixPath(f).name
        if _is_test(f):
            continue
        if f.startswith(LOCK_PREFIX) or name in LOCK_NAMES:
            out.append(f"{f}: a dependency lock (the image's dependency layer is rebuilt: pip / npm); it waits for the session end")
        elif "migrat" in f.lower() or name.lower().endswith(".sql"):
            out.append(f"{f}: a schema migration (a writer on new code beside readers on old); it waits for the session end")
    if SCHEMA_SQL.search(diff or ""):
        out.append("the diff adds a CREATE / ALTER / DROP TABLE|INDEX statement: a schema change; it waits for the session end")
    return out


def session_plan(reach: dict[str, list[str]], requested: list[str], owner_reason: bool, partial_ok: bool = False,
                 blockers: list[str] | None = None) -> dict:
    """The in-session decision from reached_services(): {restart, wait: {svc: why}, keep: {svc: why}, old_code: {svc:
    shared files}, refused: [...]} over the app services in services.json order, plus the feed (collector) under wait
    when the change reaches it. ``requested`` = the services the command named (empty = every one it reaches).
    S2 (safety review 17 Nov): a file that reaches a restarting service AND a waiting one would leave the waiting one on
    old code beside the others on new code; refused unless the owner's reason restarts market-data, or the owner accepts
    the partial deploy (``partial_ok``, scripts/mm.ps1 -PartialDeploy, logged with the Windows user)."""
    restart: list[str] = []
    wait: dict[str, str] = {}
    keep: dict[str, str] = {}
    for svc in APP:
        files = reach.get(svc) or []
        if requested and svc not in requested and not files:
            keep[svc] = "not named"
        elif requested and svc not in requested:
            # second review 17 Nov: a service the change reaches but the command did not name keeps its old code like a
            # waiting one: the same old-code refusal, partial exit and session-waits entry (never a silent split)
            wait[svc] = f"not named, but the change reaches it ({files[0]}); it keeps its older commit"
        elif not files:
            keep[svc] = "no change reaches it"
        elif SESSION.get(svc) == "owner_reason" and not owner_reason:
            wait[svc] = (f"the change reaches it ({files[0]}); in session it restarts only with the owner's written "
                         "reason (-OwnerReason), because a restart drops the live quote stream")
        elif SESSION.get(svc) in ("restart", "owner_reason"):
            restart.append(svc)
        else:
            wait[svc] = f"the change reaches it ({files[0]}); it is not restarted in session"
    for svc in FEED:
        if reach.get(svc):
            wait[svc] = f"the change reaches it ({reach[svc][0]}); the collector changes only after the session"
    moving = {f for svc in restart for f in reach.get(svc) or []}
    old_code = {svc: sorted(set(reach.get(svc) or []) & moving) for svc in wait}
    old_code = {svc: files for svc, files in old_code.items() if files}
    refused = list(blockers or [])
    if old_code and not partial_ok and restart:
        for svc, files in old_code.items():
            how = ("-OwnerReason '<why>' restarts it too, or -PartialDeploy '<why>'" if SESSION.get(svc) == "owner_reason"
                   else "-PartialDeploy '<why>' (the owner accepts it)")
            refused.append(f"{svc} would keep running the old code of {', '.join(files[:3])}"
                           f"{f' and {len(files) - 3} more' if len(files) > 3 else ''} while {', '.join(restart)} run the new: {how}")
    return {"restart": restart, "wait": wait, "keep": keep, "old_code": old_code, "refused": refused}


def _git_sources(repo: str, sha: str) -> tuple[dict[str, str], dict]:
    """Every .py of core/ and ai/ at ``sha`` (one `git cat-file --batch`), and its batches.yaml, compose.yaml and
    context-paths.txt (by path)."""
    import subprocess
    ls = subprocess.run(["git", "-C", repo, "-c", "core.quotePath=false", "ls-tree", "-r", sha, "--", "core", "ai"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    want, yamls = [], []
    for row in ls.stdout.splitlines():
        meta, _, path = row.partition("\t")
        if meta.split()[1:2] != ["blob"]:
            continue
        if path.endswith(".py"):
            want.append((meta.split()[2], path))
        elif path.endswith((".yaml", ".yml")) and path.startswith("core/") and not path.startswith("core/web/"):
            yamls.append((meta.split()[2], path))
    py_count = len(want)
    want += yamls
    extra = (BATCHES, COMPOSE, CONTEXT)
    want += [("", p) for p in extra]
    batch_in = "".join(f"{blob or f'{sha}:{path}'}\n" for blob, path in want).encode()
    cat = subprocess.run(["git", "-C", repo, "cat-file", "--batch"], input=batch_in, capture_output=True, check=True)
    data, pos, texts = cat.stdout, 0, []
    for _ in want:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] == b"missing":
            texts.append("")
            continue
        size = int(header[2])
        texts.append(data[pos:pos + size].decode("utf-8", "replace"))
        pos += size + 1
    n = len(extra)
    sources = {path: text for (blob, path), text in zip(want[:py_count], texts[:py_count])}
    files = dict(zip(extra, texts[-n:]))
    files["_yaml"] = {path: text for (blob, path), text in zip(want[py_count:-n], texts[py_count:-n])}
    return sources, files


def main_session(a) -> int:
    """SESSION lines for scripts/mm.ps1 (deploy / rollback inside the session hold): RESTART<TAB>services,
    WAIT<TAB>svc<TAB>why, KEEP<TAB>svc<TAB>why, OLD<TAB>svc<TAB>files it would keep running old, REFUSED<TAB>why,
    NOTE<TAB>text. Each running commit (svc=sha) is diffed against --sha. Exit 0; 3 refused (nothing restarts);
    2 = git failed (the caller refuses: never restart on a guess)."""
    import subprocess
    running: dict[str, str] = {}
    for item in a.running or []:
        svc, _, sha = item.partition("=")
        if svc and sha:
            running[svc] = sha
    try:
        sources, files = _git_sources(a.repo, a.sha)
        changed_by_base: dict[str, list[str]] = {}
        diffs: list[str] = []
        for base in sorted(set(running.values())):
            git = lambda *args: subprocess.run(["git", "-C", a.repo, *args], capture_output=True, text=True,  # noqa: E731
                                               encoding="utf-8", errors="replace", check=True).stdout
            changed_by_base[base] = [ln.strip() for ln in git("diff", "--name-only", base, a.sha).splitlines() if ln.strip()]
            diffs.append(git("diff", base, a.sha, "--", "core", "ai", ":(exclude,glob)**/tests/**", ":(exclude,glob)**/*.md"))   # the code the images run
    except (subprocess.CalledProcessError, OSError, ValueError) as exc:
        print(f"ERROR\tgit: {exc}")
        return 2
    # each service against the commit it runs; one with no record (not running) against the most common one
    per_base = {base: reached_services(changed, sources, files[BATCHES], files[COMPOSE], files[CONTEXT], files["_yaml"])
                for base, changed in changed_by_base.items()}
    common = max(running.values(), key=list(running.values()).count) if running else ""
    reach = {s["name"]: (per_base.get(running.get(s["name"], common)) or {}).get(s["name"], []) for s in _SERVICES}
    requested = [s for s in (a.service or []) if s]
    every = sorted({f for fs in changed_by_base.values() for f in fs})
    plan = session_plan(reach, requested, a.owner_reason, a.partial, session_blockers(every, "\n".join(diffs)))
    print(f"RESTART\t{' '.join(plan['restart'])}")
    for svc, why in plan["wait"].items():
        print(f"WAIT\t{svc}\t{why}")
    for svc, why in plan["keep"].items():
        print(f"KEEP\t{svc}\t{why}")
    for svc, fs in plan["old_code"].items():
        print(f"OLD\t{svc}\t{' '.join(fs)}")
    for why in plan["refused"]:
        print(f"REFUSED\t{why}")
    for note in backtest_check(every, lambda rel: sources.get(rel, "")):
        print(f"NOTE\t{note}")
    return 3 if plan["refused"] else 0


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
    b = sub.add_parser("backtest", help="T-2269: does base..sha touch the backtest fingerprint (scripts/mm.ps1 deploy)")
    b.add_argument("--repo", required=True)
    b.add_argument("--base", required=True, help="the last good deployed SHA (local-data/deploy-smoke/last-good.txt)")
    b.add_argument("--sha", required=True)
    w = sub.add_parser("session", help="T-3802: the services an in-session deploy restarts (scripts/mm.ps1)")
    w.add_argument("--repo", required=True)
    w.add_argument("--sha", required=True, help="the commit to deploy (or roll back to)")
    w.add_argument("--running", action="append", help="<service>=<the commit it runs now> (desired-stack record)")
    w.add_argument("--service", action="append", help="a service the command named (none = every one it reaches)")
    w.add_argument("--owner-reason", action="store_true", help="T-2208: the owner gave a reason (market-data may restart)")
    w.add_argument("--partial", action="store_true", help="safety review S2: the owner accepts a partial deploy "
                                                          "(mm.ps1 -PartialDeploy, logged with the Windows user)")
    q = sub.add_parser("impact", help="T-2123: the change-impact gate's plan (every area)")
    q.add_argument("--root", required=True, help="the exported tree of the commit")
    q.add_argument("--changed", required=True, help="file with one changed repo-relative path per line")
    q.add_argument("--diff", help="file with the unified diff base..sha")
    q.add_argument("--cache", help="Pipeline 17 Nov 2026: a JSON file of each module's imports by content (read, then "
                                   "rewritten); scripts/impact-gate.sh keeps it in the gate cache. Missing or bad = parse all")
    a = ap.parse_args(argv)
    root = Path(getattr(a, "root", None) or ".")
    if a.cmd == "impact":
        return main_impact(root, a)
    if a.cmd == "backtest":
        return main_backtest(a)
    return main_session(a)


def main_backtest(a) -> int:
    """T-2269: the deploy's note, on the diff last good deploy .. sha and the commit's own gate_store.py. Prints NOTE
    lines; exit 0, 2 git failed. Since T-3802 never a refusal (in session too)."""
    import subprocess
    git = lambda *args: subprocess.run(["git", "-C", a.repo, *args], capture_output=True, text=True,  # noqa: E731
                                       encoding="utf-8", errors="replace")
    diff, store = git("diff", "--name-only", a.base, a.sha), git("show", f"{a.sha}:{GATE_STORE}")
    if diff.returncode or store.returncode:
        print(f"ERROR\tgit: {(diff.stderr or store.stderr).strip()}")
        return 2
    changed = [ln.strip() for ln in diff.stdout.splitlines() if ln.strip()]
    notes = backtest_check(changed, lambda rel: store.stdout if rel == GATE_STORE else "")
    for n in notes or ["no backtest fingerprint file changed since the last good deploy"]:
        print(f"NOTE\t{n}")
    return 0


def _load_cache(path: str | None) -> dict | None:
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(path: str | None, cache: dict | None) -> None:
    """Atomic (a stopped gate never leaves half a file); a failure only costs the next run its reuse."""
    if not path or cache is None:
        return
    try:
        target = Path(path)
        tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        pass


def main_impact(root: Path, a) -> int:
    """Print the impact plan as TAB-separated lines (scripts/impact-gate.sh reads them):
    AREAS / FULL / SKIPPED / ALWAYS lines, PYTEST<TAB><run dir><TAB>files, TIMING<TAB><run dir><TAB>files,
    VITEST<TAB>files | VITEST<TAB>ALL, NODE<TAB>files, PS<TAB>files, PLAYWRIGHT<TAB>the browser set's config | empty,
    TYPECHECK<TAB>the client's tsconfig | empty."""
    changed = [ln.strip() for ln in Path(a.changed).read_text(encoding="utf-8").splitlines() if ln.strip()]
    diff = Path(a.diff).read_text(encoding="utf-8", errors="replace") if a.diff else ""
    read, listdir = _fs(root)
    entries, errors = _source_scan().manifest_entries(root)
    if errors:
        for e in errors:
            print(f"ERROR\t{e}")
        return 2
    cache = _load_cache(a.cache)
    r = impact(changed, read, listdir, diff, tuple(entries), cache)
    _save_cache(a.cache, cache)
    print(f"AREAS\t{' '.join(r['areas']) or 'none'}")
    for why in r["full"]:
        print(f"FULL\t{why}")
    for why in r["skipped"]:
        print(f"SKIPPED\t{why}")
    print("ALWAYS\t" + " ".join(f"{k}:{v}" for k, v in r["always"].items()))
    for key, rows in (("PYTEST", r["pytest"]), ("TIMING", r["timing"])):
        for run_dir, files in sorted(rows.items()):
            print(f"{key}\t{run_dir}\t{' '.join(files)}")
    print(f"VITEST\t{'ALL' if r['vitest_all'] else ' '.join(r['vitest'])}")
    print(f"NODE\t{' '.join(r['node'])}")
    print(f"PS\t{' '.join(r['ps'])}")
    print(f"PLAYWRIGHT\t{r['playwright']}")
    print(f"TYPECHECK\t{r['typecheck']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
