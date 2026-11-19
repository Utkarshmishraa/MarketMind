"""The one code index the architecture guards read (owner 22 Oct 2026: "one engine one rule", "architecture must be
followed"). ONE pass per test run, cached: an AST walk over the Python of core/ (not core/web), ai/src and scripts,
and a regex pass over the browser code (core/web, the Desk's shared logic included: core/web/lib/desk-logic). Every guard in this folder
(and the thin T-1176 / T-1180 / T-1182 wrappers in tests/ops) asks this index instead of walking the tree itself, so a
new kind of fact is collected in one place and a guard can never quietly scan a smaller tree than the others.

Facts per Python file: imports, Kite calls (kiteconnect, KiteConnect / KiteTicker, api.kite.trade URLs, the historical
endpoint), SQLite opens (sqlite3.connect, connect_db, Repository(...)) and the SQLite file names the file names, route
decorators, schedulers (scheduler libraries, `while True` loops that sleep or wait), function definitions, wall-clock
reads (T-1388: datetime.now / date.today / time.time / time.monotonic / asyncio.sleep ..., aliases resolved) and the
modules a file loads (``loads``: absolute names, ``from x import y`` as x and x.y, relative imports resolved) and the
data paths it builds from an old service folder name (T-2519 ``data_paths``: ``"replay_lab" / "data"``, a path string
such as ``"orchestrator/data/x"``; comments, docstrings and prose strings are not paths).
Facts per browser file: function declarations / arrow constants and the /monitor URLs it fetches.
Each file is assigned to the service (or the shared set) of docs/architecture/owners.yaml by longest path prefix.
"""
from __future__ import annotations

import ast
import concurrent.futures
import concurrent.futures.process
import fnmatch
import functools
import multiprocessing
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .source_scan import strip_comments

ROOT = Path(__file__).resolve().parents[3]
SPAWN = multiprocessing.get_context("spawn")   # the index pool's start method (T-2292, build())
OWNERS = Path("docs/architecture/owners.yaml")
PY_ROOTS = ("core", "ai/src", "scripts")
PY_EXCLUDED = ("core/web",)
JS_ROOTS = ("core/web",)
JS_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
SKIP_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".next", "tests", "test", "e2e", "build", "dist",
             "local-data", "out", "coverage", ".docker-context", "site-packages", "public"}
JS_SKIP_FILES = re.compile(r"\.(test|spec)\.|^(playwright|vitest|next)\.[\w.]*config\.|\.d\.ts$")

KITE_HISTORY_LINE = re.compile(r"/instruments/historical|\.historical_data\(|[\"']get_historical_data[\"']")
DB_NAME = re.compile(r"([A-Za-z0-9_.-]+\.(?:sqlite3|sqlite|db))\b")
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "api_route", "websocket", "route", "head", "options"}
SCHEDULER_LIBS = {"schedule", "apscheduler", "crontab", "croniter", "celery", "rq_scheduler"}
# T-1182: an HTTP send whose URL or arguments name a notifier / Telegram target (the Desk never forwards outside the app)
SEND_CALLS = {"post", "put", "patch", "request", "stream", "send", "urlopen", "Request"}
NOTIFIER_TEXT = re.compile(r"telegram|/api/telegram|api\.telegram\.org|notif", re.I)
TELEGRAM_URL = re.compile(r"/api/telegram|api\.telegram\.org")
TELEGRAM_PACKAGES = {"telegram", "telegram_bot", "telebot"}
JS_FUNC = re.compile(r"(?:function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
                     r"(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>))")
# a string literal that IS the /monitor URL: '/monitor?..', `${API}/monitor?..` or '/api/ideas/monitor..'
JS_MONITOR = re.compile(r"[\"'`](?:\$\{[^}]*\}|/api/ideas)?/monitor(?:\?|[\"'`])")
CONFIG_DIR = "core/config"
CONFIG_NOT_SCANNED = {"settings_registry.yaml"}   # documents the other files' defaults; not a schedule of its own
CONFIG_SCHEDULE_KEY = re.compile(r"^(loop|cron|crontab|at_ist)$|_slots_ist$")
# T-2519: the old service folder names that still hold the data (core/shared/data_dirs.py is the one list) and what a
# data path joins them with: the data folders, a database file or the Kite env file
OLD_DATA_FOLDERS = {"server", "orchestrator", "trade_tracker", "replay_lab", "insight_data"}
DATA_PART = re.compile(r"^(data|\.cache|reports|\.env\.local|[\w.-]+\.(sqlite3|sqlite|db))$")
DATA_PATH_TEXT = re.compile(r"(?:^|/)(?:server|orchestrator|trade_tracker|replay_lab|insight_data)/"
                            r"(?:data|\.cache|reports|\.env\.local|[\w.-]+\.(?:sqlite3|sqlite|db))(?:/|$)")
# T-1388: the wall-clock reads the engine path makes only through ideas.clock
WALL_CLOCK_READS = {"datetime.datetime.now", "datetime.datetime.utcnow", "datetime.datetime.today", "datetime.date.today",
                    "time.time", "time.time_ns", "time.monotonic", "time.monotonic_ns", "time.perf_counter",
                    "time.perf_counter_ns", "time.sleep", "asyncio.sleep"}
# T-4131: the text of an SQL statement (a string constant, docstrings excluded) and the direct file reads / writes
SQL_TEXT = re.compile(r"^\s*(SELECT\s.+\sFROM\s|INSERT\s+(OR\s+\w+\s+)?INTO\s|UPDATE\s+\w+\s+SET\s|DELETE\s+FROM\s|"
                      r"CREATE\s+(TABLE|INDEX|UNIQUE|VIEW|TRIGGER)\s|REPLACE\s+INTO\s|ALTER\s+TABLE\s|DROP\s+TABLE\s)",
                      re.S)   # upper-case keywords, as this repository writes SQL (prose stays out)
IO_CALLS = {"open", "read_text", "write_text", "read_bytes", "write_bytes"}
JSON_IO = {"load", "dump"}
# shared helpers that read the wall clock when called with no time argument (a call with one is a conversion)
WALL_CLOCK_HELPERS = {"shared.contracts.session_date.ist_today", "ideas.ban_list.ist_today"}


def snake(name: str) -> str:
    """sessionVwap -> session_vwap, so one pattern matches Python and browser names."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower().lstrip("_")


@dataclass
class PyFile:
    rel: str
    service: str | None
    imports: list[tuple[int, str]] = field(default_factory=list)       # (line, absolute module); relative = own
    kite: list[tuple[int, str]] = field(default_factory=list)          # (line, kiteconnect|KiteConnect|KiteTicker|rest_url)
    kite_history: list[tuple[int, str]] = field(default_factory=list)  # (line, source line) T-1176 pattern, comments too
    sqlite_opens: list[int] = field(default_factory=list)
    db_names: set[str] = field(default_factory=set)
    routes: list[tuple[int, str, str]] = field(default_factory=list)   # (line, method, path)
    schedulers: list[tuple[int, str, str]] = field(default_factory=list)  # (line, kind, enclosing function)
    defs: list[tuple[int, str]] = field(default_factory=list)          # every def, nested ones included
    notifier: list[tuple[int, str]] = field(default_factory=list)      # (line, enclosing function) T-1182 sends
    clock_reads: list[tuple[int, str, str]] = field(default_factory=list)  # (line, read, enclosing function) T-1388
    loads: set[str] = field(default_factory=set)                       # modules imported anywhere (T-1388 closure)
    data_paths: list[tuple[int, str]] = field(default_factory=list)    # (line, path) T-2519 old folder + data folder
    apps: list[tuple[int, str]] = field(default_factory=list)          # (line, enclosing function) T-4131 FastAPI(...)
    chain_installs: list[int] = field(default_factory=list)            # T-4131 install_http_chain(...) calls
    sql: list[int] = field(default_factory=list)                       # T-4131 SQL statement text (not docstrings)
    io_calls: list[tuple[int, str]] = field(default_factory=list)      # T-4131 (line, open|read_text|...|json.dump)
    undocumented: list[tuple[int, str]] = field(default_factory=list)  # T-4131 public def / class without a docstring
    module_doc: bool = True                                            # T-4131 the module has a docstring


@dataclass
class JsFile:
    rel: str
    service: str | None
    defs: list[tuple[int, str]] = field(default_factory=list)
    monitor: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class Index:
    root: Path
    owners: dict
    py: dict[str, PyFile]
    js: dict[str, JsFile]
    config_schedules: list[tuple[str, str]] = field(default_factory=list)   # (core/config file, dotted key)

    def service_of(self, rel: str) -> str | None:
        return service_of(self.owners, rel)

    def files(self) -> dict[str, PyFile | JsFile]:
        return {**self.py, **self.js}


def load_owners(root: Path = ROOT) -> dict:
    return yaml.safe_load((root / OWNERS).read_text(encoding="utf-8"))


def matches(rel: str, pattern: str) -> bool:
    """A path pattern of owners.yaml: a directory prefix ending in '/', a glob, or one exact file."""
    if pattern.endswith("/"):
        return rel.startswith(pattern)
    return fnmatch.fnmatchcase(rel, pattern)


def service_of(owners: dict, rel: str) -> str | None:
    best, name = -1, None
    for service, spec in (owners.get("services") or {}).items():
        for prefix in spec["paths"]:
            if matches(rel, prefix) and len(prefix) > best:
                best, name = len(prefix), service
    for prefix in owners.get("shared") or []:
        if matches(rel, prefix["path"]) and len(prefix["path"]) > best:
            best, name = len(prefix["path"]), "shared"
    return name


def _walk(root: Path, base: str, suffixes: set[str]):
    """os.walk with the skipped folders pruned before descent (node_modules alone is most of core/web), sorted."""
    top = root / base
    if not top.is_dir():
        return
    for folder, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(names):
            if os.path.splitext(name)[1] not in suffixes or name.startswith("test_") or name == "conftest.py":
                continue
            path = Path(folder, name)
            yield path.relative_to(root).as_posix(), path


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _sleeps(loop: ast.While) -> bool:
    for sub in ast.walk(loop):
        if isinstance(sub, ast.Call) and _name(sub.func) in {"sleep", "wait"}:
            return True
    return False


def _mentions_notifier(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        text = (sub.value if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                else sub.attr if isinstance(sub, ast.Attribute) else sub.id if isinstance(sub, ast.Name) else "")
        if text and NOTIFIER_TEXT.search(text):
            return True
    return False


def module_name(rel: str) -> str | None:
    """core/ideas/ideas/service.py -> ideas.ideas.service (a package's __init__ -> the package)."""
    for prefix in ("core/", "ai/src/", ""):
        if rel.startswith(prefix) and rel.endswith(".py"):
            mod = rel[len(prefix):-3].replace("/", ".")
            return mod[:-len(".__init__")] if mod.endswith(".__init__") else mod
    return None


def _loads(tree: ast.AST, rel: str) -> set[str]:
    me = module_name(rel) or ""
    package = me if rel.endswith("__init__.py") else me.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                parts = parts[:len(parts) - node.level + 1]
                base = ".".join([*parts, base] if base else parts)
            if base:
                out.add(base)
                out |= {f"{base}.{a.name}" for a in node.names if a.name != "*"}
    return out


def _clock_reads(tree: ast.AST) -> list[tuple[int, str, str]]:
    """T-1388: every reference to a wall-clock read, with import aliases resolved (``import time as _time``,
    ``from time import monotonic``, ``import datetime as dt``); ``asyncio.sleep(0)`` (a yield, not a wait) is not one."""
    alias: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                alias[(a.asname or a.name).split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            for a in node.names:
                full = f"{node.module}.{a.name}"
                if node.module in {"time", "datetime", "asyncio"} or any(
                        h == full or h.startswith(full + ".") for h in WALL_CLOCK_HELPERS):
                    alias[a.asname or a.name] = full
    parents: dict[int, ast.AST] = {}
    funcs: dict[int, str] = {}

    def walk(node: ast.AST, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else func
            funcs[id(child)] = func if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else name
            walk(child, name)

    walk(tree, "<module>")

    def dotted(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return alias.get(node.id)
        if isinstance(node, ast.Attribute):
            base = dotted(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Name, ast.Attribute)) or isinstance(getattr(node, "ctx", None), ast.Store):
            continue
        if isinstance(node, ast.Name) and isinstance(parents.get(id(node)), ast.Attribute):
            continue   # the head of a chain: the chain itself is checked
        name = dotted(node)
        call = parents.get(id(node))
        if name in WALL_CLOCK_HELPERS:
            if not (isinstance(call, ast.Call) and call.func is node and not call.args and not call.keywords):
                continue
        elif name not in WALL_CLOCK_READS:
            continue
        if (name == "asyncio.sleep" and isinstance(call, ast.Call) and call.func is node and call.args
                and isinstance(call.args[0], ast.Constant) and call.args[0].value == 0):
            continue
        out.append((node.lineno, name, funcs.get(id(node), "<module>")))
    return sorted(out)


def _text(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _adjacent_parts(node: ast.AST) -> list[tuple[str, str]]:
    """T-2519: two string parts joined next to each other in a path: ``a / "x" / "y"`` (each ``/`` once: its right
    operand and the left operand's last part) or two neighbouring arguments of a call (``os.path.join(a, "x", "y")``,
    ``Path("x", "y")``)."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = node.left.right if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.Div) else node.left
        parts = [(_text(left), _text(node.right))]
    elif isinstance(node, ast.Call):
        parts = [(_text(a), _text(b)) for a, b in zip(node.args, node.args[1:])]
    else:
        return []
    return [(a, b) for a, b in parts if a is not None and b is not None]


def scan_python(rel: str, text: str, service: str | None) -> PyFile:
    tree = ast.parse(text, filename=rel)
    out = PyFile(rel, service)
    out.module_doc = ast.get_docstring(tree) is not None
    out.clock_reads = _clock_reads(tree)
    out.loads = _loads(tree, rel)
    docstrings = _docstring_ids(tree)
    for number, line in enumerate(text.splitlines(), 1):
        if KITE_HISTORY_LINE.search(line):
            out.kite_history.append((number, line.strip()))

    def visit(node: ast.AST, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else func
            if (isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and (not child.name.startswith("_") or child.name == "__init__")
                    and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and ast.get_docstring(child) is None):
                out.undocumented.append((child.lineno, child.name))
            for first, second in _adjacent_parts(child):
                if first in OLD_DATA_FOLDERS and DATA_PART.match(second):
                    out.data_paths.append((child.lineno, f"{first}/{second}"))
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.defs.append((child.lineno, child.name))
                for deco in child.decorator_list:
                    if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                            and deco.func.attr in ROUTE_METHODS and deco.args
                            and isinstance(deco.args[0], ast.Constant) and isinstance(deco.args[0].value, str)
                            and deco.args[0].value.startswith("/")):
                        out.routes.append((deco.lineno, deco.func.attr, deco.args[0].value))
            elif isinstance(child, ast.Import):
                for alias in child.names:
                    out.imports.append((child.lineno, alias.name))
            elif isinstance(child, ast.ImportFrom) and child.level == 0 and child.module:
                out.imports.append((child.lineno, child.module))
            elif isinstance(child, ast.Call):
                callee = _name(child.func)
                owner = child.func.value if isinstance(child.func, ast.Attribute) else None
                if callee == "FastAPI":
                    out.apps.append((child.lineno, func))
                elif callee == "install_http_chain":
                    out.chain_installs.append(child.lineno)
                if callee in IO_CALLS or (callee in JSON_IO and _name(owner) == "json"):
                    out.io_calls.append((child.lineno, f"json.{callee}" if callee in JSON_IO else callee))
                if (callee == "connect" and _name(owner) == "sqlite3") or callee == "connect_db":
                    out.sqlite_opens.append(child.lineno)
                elif callee in {"KiteConnect", "KiteTicker"}:
                    out.kite.append((child.lineno, callee))
                if callee in SEND_CALLS and any(_mentions_notifier(a) for a in [*child.args, *child.keywords]):
                    out.notifier.append((child.lineno, func))
            elif isinstance(child, ast.Constant) and isinstance(child.value, str) and id(child) not in docstrings:
                if TELEGRAM_URL.search(child.value):
                    out.notifier.append((child.lineno, func))
                if "api.kite.trade" in child.value:
                    out.kite.append((child.lineno, "rest_url"))
                if SQL_TEXT.match(child.value):
                    out.sql.append(child.lineno)
                for db in DB_NAME.findall(child.value):
                    out.db_names.add(db.rsplit("/", 1)[-1])
                if not any(c.isspace() for c in child.value) and DATA_PATH_TEXT.search(child.value):   # not prose
                    out.data_paths.append((child.lineno, child.value))
            elif isinstance(child, ast.While) and isinstance(child.test, ast.Constant) and child.test.value is True:
                if _sleeps(child):
                    out.schedulers.append((child.lineno, "sleep_loop", func))
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in child.names] if isinstance(child, ast.Import) else [child.module or ""]
                for mod in mods:
                    top = mod.split(".")[0]
                    if top == "kiteconnect":
                        out.kite.append((child.lineno, "kiteconnect"))
                    if top in TELEGRAM_PACKAGES:
                        out.notifier.append((child.lineno, func))
                    if top in SCHEDULER_LIBS:
                        out.schedulers.append((child.lineno, "scheduler_lib", func))
            visit(child, name)

    visit(tree, "<module>")
    return out


def scan_js(rel: str, text: str, service: str | None) -> JsFile:
    out = JsFile(rel, service)
    codes = strip_comments(text, "slash")   # T-1706: the one comment stripper (// and /* */ outside strings)
    for number, line in enumerate(text.splitlines(), 1):
        for match in JS_FUNC.finditer(line):
            out.defs.append((number, match.group(1) or match.group(2)))
        if JS_MONITOR.search(codes[number - 1]):
            out.monitor.append((number, line.strip()))
    return out


def _scan_python_file(job: tuple[str, str, str | None]) -> PyFile:
    rel, path, service = job
    return scan_python(rel, Path(path).read_text(encoding="utf-8", errors="replace"), service)


def scan_python_files(jobs: list[tuple[str, str, str | None]], workers: int, *, pool_factory=None,
                      note=None) -> list[PyFile]:
    """Parse ``jobs`` in a spawned process pool (``workers`` > 1 and more than 50 files), else in this process.

    T-2993 (6 Nov 2026 service audit F17): one `mm guards` run failed 43 tests with BrokenProcessPool although memory
    was fine (8.2 GB free) and the rerun passed: a pool worker died once. Parsing is deterministic and read-only, so a
    broken pool parses the whole list again in this process (the same result, every file still checked) and says so on
    stderr instead of failing every guard that reads the index."""
    if workers > 1 and len(jobs) > 50:
        # T-2292: "spawn", never fork. The guards lane's pool workers were forked from a pytest process holding the
        # whole suite (~50 MB of pages shared copy-on-write) and three of them died of SIGSEGV on this PC (26 Oct,
        # 29 Oct 16:40 and 20:24; WSL cores in %TEMP%\wsl-crashes): each on a plain store to a valid copy-on-write
        # page, with the fault address reported with bit 42 set, so the test failed with BrokenProcessPool. A spawned
        # worker is a fresh interpreter (fork + exec): it writes no page shared with the test process.
        factory = pool_factory or (lambda: concurrent.futures.ProcessPoolExecutor(workers, mp_context=SPAWN))
        try:
            with factory() as pool:
                return list(pool.map(_scan_python_file, jobs, chunksize=16))
        except concurrent.futures.process.BrokenProcessPool as exc:
            import sys
            (note or (lambda text: print(text, file=sys.stderr, flush=True)))(
                f"T-2993: architecture index: a parser worker died ({exc}); parsing the {len(jobs)} files in this "
                "process instead")
    return [_scan_python_file(job) for job in jobs]


def build(root: Path = ROOT, workers: int | None = None) -> Index:
    """Parse every file once. The Python files are parsed in a process pool (parsing is most of the cost: ~7 s on one
    core over the WSL /mnt/d mount, ~2 s on a pool); `workers=1` parses in-process."""
    owners = load_owners(root)
    jobs: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()
    for base in PY_ROOTS:
        for rel, path in _walk(root, base, {".py"}):
            if rel in seen or any(rel.startswith(p + "/") for p in PY_EXCLUDED):
                continue
            seen.add(rel)
            jobs.append((rel, str(path), service_of(owners, rel)))
    py = {item.rel: item for item in scan_python_files(jobs, workers or min(8, os.cpu_count() or 1))}
    js: dict[str, JsFile] = {}
    for base in JS_ROOTS:
        for rel, path in _walk(root, base, JS_SUFFIXES):
            if rel in js or JS_SKIP_FILES.search(path.name):
                continue
            js[rel] = scan_js(rel, path.read_text(encoding="utf-8", errors="replace"), service_of(owners, rel))
    return Index(root, owners, py, js, _config_schedules(root))


def _config_schedules(root: Path) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []

    def walk(rel: str, node, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                dotted = f"{prefix}{key}"
                if CONFIG_SCHEDULE_KEY.search(str(key)):
                    found.append((rel, dotted))
                walk(rel, value, dotted + ".")
        elif isinstance(node, list):
            for item in node:
                walk(rel, item, prefix)

    for path in sorted((root / CONFIG_DIR).glob("*.y*ml")):
        if path.name not in CONFIG_NOT_SCANNED:
            walk(path.relative_to(root).as_posix(), yaml.safe_load(path.read_text(encoding="utf-8")), "")
    return found


@functools.lru_cache(maxsize=4)
def _cached(root: str) -> Index:
    return build(Path(root))


def index(root: Path = ROOT) -> Index:
    """The cached index of `root` (one build per test run and root)."""
    return _cached(str(Path(root).resolve()))
