"""T-1387: the Test-a-day sandbox (mia/replay_lab/sandbox) never imports a Kite client.

A Kite client module is any module the architecture index records a Kite fact for (kiteconnect import, KiteConnect /
KiteTicker construction, an api.kite.trade URL), the ``kiteconnect`` package itself, the Insight gateway client, and
every MIA module whose name says kite (insight_data.kite, kite_limiter, market_contracts.kite_*, replay_lab.kite_session).
Checked on the sandbox's own source: ``import x``, ``from x import y`` (x.y counts), and string arguments of
``importlib.import_module`` / ``__import__``. The runtime guard (replay_lab.sandbox.guard) also refuses ``kiteconnect``."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from .index import index

SANDBOX = "mia/replay_lab/sandbox"
EXTRA_CLIENTS = {"kiteconnect", "market_contracts.market_data_client"}


def _module_of(rel: str) -> str | None:
    for prefix in ("mia/", "aiad/src/"):
        if rel.startswith(prefix) and rel.endswith(".py"):
            mod = rel[len(prefix):-3].replace("/", ".")
            return mod[:-len(".__init__")] if mod.endswith(".__init__") else mod
    return None


@pytest.fixture(scope="module")
def kite_clients() -> set[str]:
    idx = index()
    found = {_module_of(rel) for rel, f in idx.py.items() if f.kite}
    named = {_module_of(rel) for rel in idx.py if "kite" in rel.rsplit("/", 1)[-1].lower()}
    return {m for m in found | named if m} | EXTRA_CLIENTS


def imported_modules(source: str, package: str) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = ".".join([*parts, base] if base else parts)
            out.add(base)
            out |= {f"{base}.{a.name}" for a in node.names}
        elif (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None))
              in {"import_module", "__import__"} and node.args and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)):
            out.add(node.args[0].value)
    return out


def kite_imports(source: str, package: str, clients: set[str]) -> list[str]:
    return sorted(m for m in imported_modules(source, package)
                  if any(m == c or m.startswith(c + ".") for c in clients) or m.split(".")[0] == "kiteconnect")


def test_the_sandbox_package_imports_no_kite_client(kite_clients):
    root = index().root / SANDBOX
    files = sorted(root.rglob("*.py"))
    assert files, f"{SANDBOX} is missing"
    bad = {}
    for path in files:
        if "tests" in path.relative_to(root).parts:
            continue
        found = kite_imports(path.read_text(encoding="utf-8"), "replay_lab.sandbox", kite_clients)
        if found:
            bad[path.relative_to(index().root).as_posix()] = found
    assert not bad, f"the Test-a-day sandbox must never load a Kite client: {bad}"


def test_the_kite_client_list_is_real_and_the_checker_catches_each_form(kite_clients):
    assert {"insight_data.kite", "signal_engine.collector", "kiteconnect"} <= kite_clients
    for source in ("import kiteconnect", "from insight_data import kite", "from insight_data.kite import KiteClient",
                   "import importlib\nimportlib.import_module('signal_engine.collector')",
                   "from ..kite_session import EXIT_KITE_SESSION"):
        assert kite_imports(source, "replay_lab.sandbox", kite_clients), source
    assert not kite_imports("import json, sqlite3\nimport market_schedule\nfrom . import guard",
                            "replay_lab.sandbox", kite_clients)
