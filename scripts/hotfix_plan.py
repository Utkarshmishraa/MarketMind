#!/usr/bin/env python3
"""T-1253 market-hours hotfix lane: which change may be hotfixed, and the changed-area checks it gets.

Owner, 22 Oct 2026: "keep one light weight hotfix pipeline in place always for market hour fix". The lane deploys ONE
service from a commit after a reduced gate (scripts/hotfix-check.sh, run by `scripts/mm.ps1 hotfix <sha> <service>`).
This module is the rule book, pure functions over the changed paths and the exported tree's text:

* refusals(): the change must touch at most one deployable service, and that one must be the named, hotfixable service;
  no compose / Docker / deploy file, no dependency lock, no schema migration (file or CREATE/ALTER/DROP TABLE in the
  diff), no shared config (core/config: risk limits, calendars, settings), no shared core code (it is in every Python
  image), and every changed source file must be covered by at least one selected test. Those changes wait for the freeze end
  and the full gate.
* plan(): the checks. Python service: its test files that import or name a changed module, the changed test files, the
  service's contract tests (the timing-marked files, T-1709, run one per process afterwards). Web: the vitest
  files that reach a changed file through the import graph (all of them when none does; T-2123: no Playwright in the
  release path). Always: the lane's own ops tests (OPS_ALWAYS) and the changed tests/ops files; T-2313: every other
  tests/ops guard only when it tests a changed file (names it or imports it).
* backtest_check() (T-2269): a change to a backtest fingerprint file (gate_store.py's own lists) is refused inside the
  change freeze (every Desk verdict would be a version mismatch until the night rebuild); off-market it is a note.
* impact() (T-2123): the same selection for every area, the default of every release (scripts/impact-gate.sh).
* session_refusals() (T-3376, board review 12 Nov F1: 9 hotfixes, 6 in the freeze, one cosmetic, one of 3 commits):
  inside the change freeze a hotfix is ONE commit since the last good deploy, that commit names a P0 or P1 ticket
  (docs/board.json title prefix), and it touches the one named service. The T-2208 owner reason does not lift it.

  python3 scripts/hotfix_plan.py plan --root <exported tree> --service <svc> --changed <file> [--diff <file>]
      [--off-market] [--owner-approved] [--log <file>] [--board <board.json>]  prints the plan as TAB-separated lines (KEY<TAB>item item ...); exit 0, or 3 with REFUSED lines.
  python3 scripts/hotfix_plan.py backtest --repo <repo> --base <last good sha> --sha <sha> [--off-market]
      T-2269 (scripts/mm.ps1 deploy): REFUSED / NOTE lines for a backtest fingerprint change; exit 0, 3 refused.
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

# T-1495: from the one service list. Hotfixable = tier 1 and not capture; capture services record market data and are
# never rebuilt in market hours (T-1130).
_SERVICES = json.loads((Path(__file__).resolve().parents[1] / "deploy" / "docker" / "services.json")
                       .read_text(encoding="utf-8"))["services"]
HOTFIXABLE = tuple(s["name"] for s in _SERVICES if s["tier"] == 1 and not s["capture"])
CAPTURE = tuple(s["name"] for s in _SERVICES if s["capture"])
# T-2208 (owner 30 Oct 17:20): the capture services with an owner-approved in-session emergency path (`scripts/mm.ps1
# hotfix <sha> <service> -OwnerReason '<why>'`, passed here as --owner-approved): market-data only. Never the collector
# (its own compose project) and never jobs; every other rule of the lane still applies.
EMERGENCY = tuple(s["name"] for s in _SERVICES
                  if s.get("emergency_hotfix") and s["capture"] and s.get("project") != "feed")
# T-1532: the per-service hotfix facts live in the services.json rows too (never a second per-service table here):
#   owns         repository path prefixes whose files enter only that service's image
#   py_suite     a Python service's (directory pytest runs in, its tests directory relative to that directory)
OWNED = {s["name"]: tuple(s["owns"]) for s in _SERVICES}
PY_SUITE = {s["name"]: tuple(s["py_suite"]) for s in _SERVICES if "py_suite" in s}
DESK_LOGIC = "core/web/lib/desk-logic/"   # T-1745: the Desk's shared logic modules (web image; node tests in core/tests)
REFUSE_PREFIX = {
    "deploy/": "deploy / compose / Docker files",
    "core/deploy/": "deploy files",
    "core/requirements/": "Python dependency locks (rebuilds every image's dependency layer)",
    "ai/requirements/": "the ai dependency lock (rebuilds the ai image's dependency layer)",
    "core/config/": "shared config (risk limits, calendars, settings) read by every service",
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
    if path.startswith("core/tests/") and path.endswith(".js"):
        # T-2884: core/tests' node tests test the Desk's shared web logic (core/web/lib/desk-logic, T-1745) and run in
        # the web image; services.json lists core/tests/ under ideas for its Python files, which made a web-only fix
        # with its node test a two-service change (5 Nov 15:30: the hotfix of bcafcd0f4 was refused)
        return {"web"}
    hit: set[str] = set()
    for svc, prefixes in OWNED.items():
        if path.startswith(prefixes):
            hit.add(svc)
            break
    if not hit and path.startswith("core/"):
        return {"*shared"}
    if not hit and path.startswith("ai/"):
        return {"ai"}
    return hit or {"*unknown"}


def refusals(service: str, changed: list[str], diff: str = "", owner_approved: bool = False) -> list[str]:
    """Why this change may not be hotfixed now (empty = allowed). Order: service, scope, then each file.
    ``owner_approved`` (T-2208): the owner's typed reason was given; it lifts only the capture refusal of an EMERGENCY
    service (market-data), never any other rule."""
    out: list[str] = []
    if service in CAPTURE:
        if not (owner_approved and service in EMERGENCY):   # T-2208: else the rules below still apply
            out.append(f"{service} captures market data; it is not rebuilt in market hours (T-1130)")
            if service in EMERGENCY:
                out.append(f"only when its trading data is wrong, with the owner's approval: scripts\\mm.ps1 hotfix "
                           f"<sha> {service} -OwnerReason '<why, in the owner words>' (T-2208)")
            elif owner_approved:
                out.append(f"-OwnerReason is for {', '.join(EMERGENCY)} only (T-2208); {service} has no in-session path")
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
            out.append(f"{f}: shared core code (in every Python image)")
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


# T-3376: in-session discipline. ``commits`` = [(sha, full message)] of last good..sha (git log, newest first);
# ``tickets`` = {ticket id: title} from docs/board.json. Off-market none of this applies.
TICKET_REF = re.compile(r"\bT-\d+\b")
URGENT = re.compile(r"^P[01]\b")
LOG_SEP, FIELD_SEP = "\x1e", "\x1f"   # git log --format='%H%x1f%B%x1e'


def parse_log(text: str) -> list[tuple[str, str]]:
    """[(sha, message)] from ``git log --format='%H%x1f%B%x1e' base..sha``."""
    out = []
    for rec in text.split(LOG_SEP):
        sha, _, msg = rec.strip("\r\n").partition(FIELD_SEP)
        if sha.strip():
            out.append((sha.strip(), msg))
    return out


def board_titles(text: str) -> dict[str, str]:
    """{ticket id: title} of docs/board.json (empty when unreadable: then no ticket is P0/P1, fail closed)."""
    try:
        body = json.loads(text)
    except ValueError:
        return {}
    elements = body.get("elements") if isinstance(body, dict) else None
    return {str(e["item"].get("id")): str(e["item"].get("title", "")) for e in elements or []
            if isinstance(e, dict) and isinstance(e.get("item"), dict)}


def session_refusals(service: str, changed: list[str], commits: list[tuple[str, str]],
                     tickets: dict[str, str]) -> list[str]:
    """Why an IN-SESSION hotfix is refused (empty = allowed): exactly one commit since the last good deploy, naming a
    P0 or P1 ticket, touching the named service. The rest of the lane's rules (refusals()) apply on top."""
    out: list[str] = []
    if len(commits) != 1:
        out.append(f"in session a hotfix is one commit since the last good deploy; this is {len(commits)} "
                   "(batch the rest into the release after the freeze)")
    for sha, msg in commits[:1] if len(commits) == 1 else []:
        named = list(dict.fromkeys(TICKET_REF.findall(msg)))
        urgent = [t for t in named if URGENT.match(tickets.get(t, ""))]
        if not named:
            out.append(f"commit {sha[:8]} names no ticket; in session only a P0 or P1 ticket is hotfixed")
        elif not urgent:
            out.append(f"commit {sha[:8]} names {', '.join(named)}, none P0 or P1 on the board; "
                       "it waits for the release after the freeze")
    if not any(service in services_of(f) for f in changed):
        out.append(f"the change touches no {service} file; in session a hotfix fixes one service")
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
    file of the suite (relative to its run dir, e.g. 'ideas/tests/test_x.py') to its text."""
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


def select_web(changed: list[str], sources: dict[str, str]) -> tuple[list[str], list[str]]:
    """(vitest files, uncovered changed files), relative to core/web / repo-relative. ``sources`` = every non-e2e file of
    core/web (unit tests included). T-2123: Playwright specs are not selected (the nightly full suite runs them)."""
    rev = importers(sources)
    unit = {f for f in sources if f.startswith("tests/") and ".test." in f}
    vitest: set[str] = set()
    uncovered: list[str] = []
    for full in changed:
        if not full.startswith("core/web/") or full.startswith("core/web/tests/e2e/"):
            continue
        f = full[len("core/web/"):]
        if f in unit:
            vitest.add(f)
            continue
        if not f.endswith(SRC_EXT):
            continue
        v = _reach(f, rev) & unit
        vitest |= v
        if not v:
            uncovered.append(full)
    return sorted(vitest), uncovered


# T-2313 (T-2308 review: 12-15 s of every web / server hotfix went to ops tests picked by 'guard' / 'hotfix' in their
# name, e.g. the memory guard of the test runner): the ops tests of the lane itself run on every hotfix; every other
# tests/ops guard runs when the change touches what it tests.
OPS_ALWAYS = (
    "tests/ops/test_t1253_hotfix_lane.py",          # this lane's selection and refusals
    "tests/ops/test_t1704_guard_manifest.py",       # the guard manifest the lane's gates rely on
    "tests/ops/test_t929_gate_selection_guard.py",  # the shard plan and its fail-closed count
)


def _tests_file(text: str, path: str) -> bool:
    """An ops test tests a changed file: it names it (_mentions) or imports it (a Python module by its name)."""
    if _mentions(text, path):
        return True
    p = PurePosixPath(path)
    return p.suffix == ".py" and _imports(text, "", p.stem)


def ops_guards(changed: list[str], ops_files: list[str], read=None) -> list[str]:
    """tests/ops files a hotfix runs: OPS_ALWAYS, the changed tests/ops files, and (T-2313) each other *guard* /
    *hotfix* ops test whose text names or imports a changed file. `read` (path -> text) reads the candidates; without
    it every candidate runs (fail safe: more tests, never fewer)."""
    keep = {f for f in ops_files if f in OPS_ALWAYS}
    keep |= {f for f in changed if f.startswith("tests/ops/") and f.endswith(".py") and f in ops_files}
    for f in ops_files:
        name = PurePosixPath(f).name
        if f in keep or not ("guard" in name or "hotfix" in name):
            continue
        text = read(f) if read else None
        if text is None or not text or any(_tests_file(text, c) for c in changed):
            keep.add(f)
    return sorted(keep)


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


REBUILD_NOTE = ("the deploy queues the same-day rebuild when ideas or jobs restarts (python -m "
                "backtest.core.stale_check --request in the jobs service, deploy/docker/Run-Docker.ps1; the jobs "
                "scheduler then runs stale_check --rebuild as backtest_stale_rebuild); otherwise the after-close "
                "chain's backtest_stale_rebuild rebuilds it")


def backtest_check(changed: list[str], read, held: bool) -> tuple[list[str], list[str]]:
    """T-2269 (29 Oct: in-session hotfixes changed fingerprinted files, so 112/112 Desk verdicts were a version mismatch
    until the night rebuild): (refusals, notes) for a change that touches a backtest fingerprint file. ``held`` = inside
    the change freeze on a trading day (scripts/market_hours_guard.py): refused, naming the files. Off-market: a note
    that the backtest is rebuilt. No override (none exists in the lane)."""
    hit = sorted(set(changed) & backtest_inputs(read))
    if not hit:
        return [], []
    files = ", ".join(hit)
    if held:
        return [f"{files}: in the backtest fingerprint (core/backtest/core/gate_store.py); changing it in session "
                "makes every backtest result stale (every Desk verdict a version mismatch, no backtest figure) until the "
                "night rebuild"], []
    return [], [f"changes the backtest fingerprint ({files}): {REBUILD_NOTE}"]


def plan(service: str, changed: list[str], read, listdir, diff: str = "", held: bool = True,
         owner_approved: bool = False, commits: list[tuple[str, str]] | None = None,
         tickets: dict[str, str] | None = None) -> dict:
    """The whole decision. ``read(path)`` -> text of a repo-relative file (or ''); ``listdir(prefix, suffixes)`` ->
    repo-relative files under prefix; ``held`` = inside the change freeze (default: held, fail closed);
    ``owner_approved`` = T-2208 (see refusals()). ``commits`` / ``tickets`` = T-3376 (session_refusals(), applied when
    held; main() always passes them). Returns {'refused': [...]} or the checks."""
    bt_refused, bt_notes = backtest_check(changed, read, held)
    refused = refusals(service, changed, diff, owner_approved) + bt_refused
    if held and commits is not None:
        refused += session_refusals(service, changed, commits, tickets or {})
    if refused:
        return {"refused": refused}
    out: dict = {"service": service, "pytest": [], "pytest_timing": [], "run_dir": "", "node": [], "jscheck": [],
                 "vitest": [], "vitest_all": False}
    uncovered: list[str] = []
    if service in PY_SUITE:
        run_dir, tdir = PY_SUITE[service]
        tests = {f[len(run_dir) + 1:]: read(f) for f in listdir(f"{run_dir}/{tdir}/", (".py",))
                 if PurePosixPath(f).name.startswith("test_")}
        chosen, unc = select_python(service, changed, tests)
        uncovered += unc
        timing = timing_files(tests)
        out["run_dir"] = run_dir
        out["pytest"] = [t for t in chosen if t not in timing]
        out["pytest_timing"] = [t for t in chosen if t in timing]
    if service in ("ideas", "web"):
        # core/tests (ideas) holds the node tests of the Desk's shared logic, which the web image runs (T-1745)
        node_tests = {f: read(f) for f in listdir("core/tests/", (".js",))}
        chosen, unc = select_node(changed, node_tests)
        out["node"] = chosen
        out["jscheck"] = [f for f in changed if f.startswith(DESK_LOGIC) and f.endswith(".js")]
        uncovered += unc
    if service == "web":
        files = listdir("core/web/", SRC_EXT)
        sources = {f[len("core/web/"):]: read(f) for f in files
                   if not f.startswith(("core/web/tests/e2e/", "core/web/node_modules/", "core/web/.next/"))}
        vitest, unc = select_web(changed, sources)
        out["vitest"] = vitest
        out["vitest_all"] = bool(unc)   # no unit test reaches a changed file: every vitest file runs (never fewer)
    if uncovered:
        return {"refused": [f"{u}: no test reaches this file; a hotfix ships with a test that covers it"
                            for u in uncovered]}
    out["ops"] = ops_guards(changed, listdir("tests/ops/", (".py",)), read)
    out["warn"] = bt_notes
    return out


# ================================================================ T-2123: the change-impact gate (every release)
# Owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes; industry standard". The hotfix lane's
# changed-area selection is the default for every change: impact() maps the changed paths to their areas and selects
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


def read_always(text: str) -> dict[str, list[str]]:
    """tests/impact-always.txt: '<kind> <repo path>' lines (kinds safety, integrity, collector; '#' comments)."""
    out: dict[str, list[str]] = {"safety": [], "integrity": [], "collector": []}
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        kind, _, path = line.partition(" ")
        if kind not in out or not path.strip():
            raise ValueError(f"{ALWAYS_FILE}: bad line {raw!r} (want '<safety|integrity|collector> <path>')")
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
    if web_changed:
        files = listdir("core/web/", SRC_EXT)
        sources = {x[len("core/web/"):]: read(x) for x in files
                   if not x.startswith(("core/web/tests/e2e/", "core/web/node_modules/", "core/web/.next/"))}
        v, unc = select_web(web_changed, sources)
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
                "collector": any(c.startswith(OWNED[s]) for c in changed for s in CAPTURE)}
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
    p.add_argument("--off-market", action="store_true", help="T-2269: outside the change freeze (default: held)")
    p.add_argument("--owner-approved", action="store_true",
                   help="T-2208: the owner gave a reason (mm.ps1 hotfix -OwnerReason): lifts market-data's capture "
                        "refusal only")
    p.add_argument("--log", help="T-3376: git log --format='%%H%%x1f%%B%%x1e' base..sha (in session: none = refused)")
    p.add_argument("--board", help="T-3376: the board (docs/board.json) whose titles carry P0/P1; default <root>'s")
    b = sub.add_parser("backtest", help="T-2269: does base..sha touch the backtest fingerprint (scripts/mm.ps1 deploy)")
    b.add_argument("--repo", required=True)
    b.add_argument("--base", required=True, help="the last good deployed SHA (local-data/deploy-smoke/last-good.txt)")
    b.add_argument("--sha", required=True)
    b.add_argument("--off-market", action="store_true", help="outside the change freeze (default: held)")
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
    changed = [ln.strip() for ln in Path(a.changed).read_text(encoding="utf-8").splitlines() if ln.strip()]
    diff = Path(a.diff).read_text(encoding="utf-8", errors="replace") if a.diff else ""
    read, listdir = _fs(root)
    # T-3376: the CLI always applies the session rule when held; no log = no commit known = refused (fail closed)
    commits = parse_log(Path(a.log).read_text(encoding="utf-8", errors="replace")) if a.log else []
    board = Path(a.board) if a.board else root / "docs" / "board.json"
    try:
        tickets = board_titles(board.read_text(encoding="utf-8"))
    except OSError:
        tickets = {}
    result = plan(a.service, changed, read, listdir, diff, held=not a.off_market, owner_approved=a.owner_approved,
                  commits=commits, tickets=tickets)
    if "refused" in result:
        for r in result["refused"]:
            print(f"REFUSED\t{r}")
        return 3
    for key in ("service", "run_dir"):
        print(f"{key.upper()}\t{result[key]}")
    for w in result.get("warn", []):
        print(f"WARN\t{w}")
    for key in ("pytest", "pytest_timing", "node", "jscheck", "ops"):
        print(f"{key.upper()}\t{' '.join(result[key])}")
    print(f"VITEST\t{'ALL' if result['vitest_all'] else ' '.join(result['vitest'])}")
    return 0


def main_backtest(a) -> int:
    """T-2269: the deploy's question, on the same diff as the hotfix lane (last good deploy .. sha) and the commit's own
    gate_store.py. Prints REFUSED / NOTE lines; exit 3 refused, 0 otherwise, 2 git failed."""
    import subprocess
    git = lambda *args: subprocess.run(["git", "-C", a.repo, *args], capture_output=True, text=True,  # noqa: E731
                                       encoding="utf-8", errors="replace")
    diff, store = git("diff", "--name-only", a.base, a.sha), git("show", f"{a.sha}:{GATE_STORE}")
    if diff.returncode or store.returncode:
        print(f"ERROR\tgit: {(diff.stderr or store.stderr).strip()}")
        return 2
    changed = [ln.strip() for ln in diff.stdout.splitlines() if ln.strip()]
    refused, notes = backtest_check(changed, lambda rel: store.stdout if rel == GATE_STORE else "", not a.off_market)
    for r in refused:
        print(f"REFUSED\t{r}")
    for n in notes:
        print(f"NOTE\t{n}")
    if not refused and not notes:
        print("NOTE\tno backtest fingerprint file changed since the last good deploy")
    return 3 if refused else 0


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
