"""T-1540: every *_URL environment variable a container's code reads is set for that container in compose.yaml.

T-1470 was found by hand: the jobs container ran alert_review without TRADE_TRACKER_URL, so the reader fell back to its
loopback default (nothing listens on a container's own 127.0.0.1:8002) and the review saw no trades. Every container has
its own loopback, so a loopback default is never a working address in Docker: an unset URL variable is a silent outage.

How a service's code is found:
- Python services: the module in the compose `command` (`uvicorn pkg.mod:app` or `python -m pkg.mod`) and every module
  it imports, transitively (lazy imports inside functions count), resolved under /opt/mia and /opt/mia/server
  (the image's PYTHONPATH). The jobs container also runs every `module:` of config/batches.yaml as `python -m`.
- web: its tracked source (front-door route table included), not tests or Playwright configs.
A module "reads" a variable when it holds the variable's name as a string literal (``os.getenv("X_URL")``, a
``ENV = "X_URL"`` constant passed to a reader, a route table's ``url_env``); docstrings do not count.
"""
from __future__ import annotations

import ast
import copy
import re
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
MIA = ROOT / "mia"
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
BATCHES = MIA / "config" / "batches.yaml"
PY_ROOTS = (MIA, MIA / "server")                 # PYTHONPATH=/opt/mia:/opt/mia/server in every Python image
URL_NAME = re.compile(r"[A-Z][A-Z0-9_]*_URL")
# Variables whose built-in default is the right address in every container: the public Kite API host (not a service).
PUBLIC_DEFAULTS = {"ZERODHA_API_BASE_URL": "public Kite Connect API host; the same in every container",
                   "KITE_API_BASE_URL": "public Kite Connect API host; the same in every container"}
NOT_SCANNED = {"ai": "AIAD is a separate application with its own env contract (aiad/)"}


def load_compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def service_env(service: dict) -> set[str]:
    env = service.get("environment") or {}
    if isinstance(env, list):
        return {item.split("=", 1)[0] for item in env}
    return set(env)


def entry_modules(name: str, service: dict) -> list[str]:
    command = service.get("command") or []
    if isinstance(command, str):
        command = command.split()
    mods = []
    if command[:2] == ["python", "-m"]:
        mods.append(command[2])
    elif command and command[0] == "uvicorn":
        mods.append(command[1].split(":", 1)[0])
    if name == "jobs":
        mods.extend(job["module"] for job in _batch_jobs() if job.get("module"))
    return mods


def _batch_jobs() -> list[dict]:
    data = yaml.safe_load(BATCHES.read_text(encoding="utf-8")) or {}
    jobs = data.get("jobs") or []
    return list(jobs.values()) if isinstance(jobs, dict) else list(jobs)


def module_file(module: str) -> Path | None:
    parts = module.split(".")
    for root in PY_ROOTS:
        for candidate in (root.joinpath(*parts).with_suffix(".py"), root.joinpath(*parts, "__init__.py"),
                          root.joinpath(*parts, "__main__.py")):
            if candidate.is_file():
                return candidate
    return None


def _module_name(path: Path) -> str:
    for root in sorted(PY_ROOTS, key=lambda r: len(r.parts), reverse=True):
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        parts = list(rel.with_suffix("").parts)
        if parts[-1] in ("__init__", "__main__"):
            parts = parts[:-1]
        return ".".join(parts)
    raise ValueError(path)


@lru_cache(maxsize=None)
def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _imports(path: Path) -> set[str]:
    name = _module_name(path)       # a package's __init__ / __main__ resolve relative imports inside the package
    package = name if path.name in ("__init__.py", "__main__.py") else name.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                anchor = package.split(".") if package else []
                anchor = anchor[:len(anchor) - (node.level - 1)] if node.level > 1 else anchor
                base = ".".join([*anchor, base] if base else anchor)
            out.add(base)
            out.update(f"{base}.{alias.name}" for alias in node.names)
    return out


def reachable_files(entries: list[str]) -> set[Path]:
    seen: set[Path] = set()
    todo = list(entries)
    for entry in entries:            # `python -m pkg` runs pkg/__main__.py
        main = module_file(entry)
        if main is not None and main.name == "__init__.py" and (main := main.with_name("__main__.py")).is_file():
            seen.add(main)
            todo.extend(_imports(main))
    while todo:
        module = todo.pop()
        parts = module.split(".")
        # importing pkg.sub runs pkg/__init__.py too
        for i in range(1, len(parts) + 1):
            path = module_file(".".join(parts[:i]))
            if path is None or path in seen:
                continue
            seen.add(path)
            todo.extend(_imports(path))
    return seen


def _docstring_ids(tree: ast.Module) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def python_reads(path: Path) -> set[str]:
    tree = _parse(path)
    docs = _docstring_ids(tree)
    return {node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
            and URL_NAME.fullmatch(node.value)}


def web_reads() -> dict[str, set[str]]:
    # T-1608: walk the tree, not `git ls-files` (the gate and precheck run on a git-archive copy with no .git)
    skip = {"node_modules", ".next", "test-results", "playwright-report"}
    files = [p.relative_to(ROOT).as_posix() for p in (ROOT / "mia" / "web").rglob("*")
             if p.is_file() and not skip.intersection(p.relative_to(ROOT).parts)]
    out: dict[str, set[str]] = {}
    for rel in files:
        if not re.search(r"\.(js|cjs|mjs|jsx|ts|tsx|json)$", rel) or re.search(
                r"(^|/)(tests?|e2e|__tests__|public)/|\.(test|spec)\.|playwright[^/]*\.config\.|package(-lock)?\.json$", rel):
            continue
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        names = set(re.findall(r"process\.env\.([A-Z][A-Z0-9_]*_URL)\b", text))
        names |= set(re.findall(r"process\.env\[['\"]([A-Z][A-Z0-9_]*_URL)['\"]\]", text))
        names |= set(re.findall(r"['\"]([A-Z][A-Z0-9_]*_URL)['\"]", text))
        if names:
            out[rel] = names
    return out


def service_reads(name: str, service: dict) -> dict[str, set[str]]:
    """variable -> repo-relative files of this service's code that read it."""
    reads: dict[str, set[str]] = {}
    if name == "web":
        for rel, names in web_reads().items():
            for var in names:
                reads.setdefault(var, set()).add(rel)
        return reads
    for path in reachable_files(entry_modules(name, service)):
        for var in python_reads(path):
            reads.setdefault(var, set()).add(path.relative_to(ROOT).as_posix())
    return reads


def missing(compose: dict) -> list[tuple[str, str, list[str]]]:
    out = []
    for name, service in sorted(compose["services"].items()):
        if name in NOT_SCANNED:
            continue
        env = service_env(service)
        for var, files in sorted(service_reads(name, service).items()):
            if var not in env and var not in PUBLIC_DEFAULTS:
                out.append((name, var, sorted(files)))
    return out


@pytest.fixture(scope="module")
def compose() -> dict:
    return load_compose()


def test_every_url_variable_a_service_reads_is_set_for_that_service(compose):
    gaps = missing(compose)
    assert not gaps, "compose.yaml services read *_URL variables they do not set:\n" + "\n".join(
        f"  {svc}: {var} (read in {', '.join(files[:3])}{' ...' if len(files) > 3 else ''})" for svc, var, files in gaps)


def test_the_scan_sees_each_service_entry_point(compose):
    for name, service in compose["services"].items():
        if name in NOT_SCANNED or name == "web":
            continue
        entries = entry_modules(name, service)
        assert entries, f"{name}: no entry module in its command"
        unknown = [m for m in entries if module_file(m) is None]
        assert not unknown, f"{name}: entry modules not found: {unknown}"
        assert len(reachable_files(entries)) > 3, f"{name}: the import walk found almost nothing"
    assert len(entry_modules("jobs", compose["services"]["jobs"])) > 5   # the batch jobs run inside jobs


def test_removing_trade_tracker_url_from_jobs_fails_the_contract(compose):
    """The T-1470 case: alert_review (a jobs batch) reads TRADE_TRACKER_URL."""
    broken = copy.deepcopy(compose)
    broken["services"]["jobs"]["environment"].pop("TRADE_TRACKER_URL", None)
    gaps = {(svc, var) for svc, var, _ in missing(broken)}
    assert ("jobs", "TRADE_TRACKER_URL") in gaps


def test_reads_and_lazy_imports_are_seen(tmp_path):
    source = ('"""Docstring naming DOC_ONLY_URL."""\nimport os\nENV = "CONST_URL"\n'
              'def f():\n    from orchestrator import alert_review\n    return os.getenv("DIRECT_URL")\n')
    probe = tmp_path / "probe.py"
    probe.write_text(source, encoding="utf-8")
    assert python_reads(probe) == {"CONST_URL", "DIRECT_URL"}
    # the ideas store imports aiad_validation only inside a method: it still belongs to every service using the store
    assert MIA / "orchestrator" / "aiad_validation.py" in reachable_files(["orchestrator.ideas.store"])
    # `python -m signal_engine` reaches the engine through __main__.py's relative import
    assert MIA / "signal_engine" / "service.py" in reachable_files(["signal_engine"])
