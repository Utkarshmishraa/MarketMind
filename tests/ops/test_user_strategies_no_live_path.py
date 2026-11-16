"""T-1244 (owner 22 Oct: "automatic research yes, automatic promotion never"): no path from the user's own strategies
to the live system. The user's strategies are RESEARCH / USER only; they may never reach the live Orchestrator idea
pipeline, the alert service, the inbox, the Desk, the signal engine's live loop, the Tracker or an order.

1. Import closure: everything the user-strategy modules import (transitively, function-level imports included) stays
   out of the live packages; the only Orchestrator module in it is the user-strategy router itself.
2. Reverse: no module imports a user-strategy module except ``ideas/api.py`` (which mounts the router).
3. Routes: the router only serves its own prefix, and saving / activating writes only the strategy_lab user store.
4. Storage: only ``strategy_lab/user_store.py`` names the user store; the signal engine's research ledger never does.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core"
USER_MODULES = ("strategy_lab.user_spec", "strategy_lab.user_store", "strategy_lab.user_replay",
                "ideas.user_strategies_router")
MOUNT = "ideas.api"
# The live system: anything here reached from a user strategy would be a path to ideas, alerts, inbox, Desk or orders.
LIVE_PREFIXES = ("ideas", "trades", "telegram_bot", "market_data", "src", "kite_limiter",
                 "collector.service", "collector.gateway", "collector.research",
                 "collector.delivery", "collector.state", "collector.feed", "collector.kite")
ALLOWED_ORCHESTRATOR = {"ideas.user_strategies_router"}


def _module_file(name: str) -> Path | None:
    base = CORE.joinpath(*name.split("."))
    for cand in (base.with_suffix(".py"), base / "__init__.py"):
        if cand.is_file():
            return cand
    return None


def _imports(name: str, path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1])
                mod = f"{base}.{node.module}" if node.module else base
            else:
                mod = node.module or ""
            out.add(mod)
            out.update(f"{mod}.{a.name}" for a in node.names)     # `from pkg import module`
    return out


def _local(name: str) -> str | None:
    """The longest prefix of ``name`` that is a module file under core/ (None for the standard library / packages)."""
    parts = name.split(".")
    for n in range(len(parts), 0, -1):
        cand = ".".join(parts[:n])
        if _module_file(cand) is not None:
            return cand
    return None


def closure(start: tuple[str, ...]) -> set[str]:
    seen: set[str] = set()
    todo = list(start)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        parts = name.split(".")
        todo += [".".join(parts[:n]) for n in range(1, len(parts)) if ".".join(parts[:n]) not in seen]   # packages
        path = _module_file(name)
        if path is None:
            continue
        for imp in _imports(name, path):
            local = _local(imp)
            if local and local not in seen:
                todo.append(local)
    return {m for m in seen if _module_file(m) is not None}


def _is_live(mod: str) -> bool:
    if mod in ALLOWED_ORCHESTRATOR or mod == "ideas":    # the package __init__ is checked separately below
        return False
    return any(mod == p or mod.startswith(p + ".") for p in LIVE_PREFIXES)


def test_user_modules_exist():
    for name in USER_MODULES:
        assert _module_file(name) is not None, name


def test_no_import_path_from_user_strategies_to_the_live_system():
    reached = closure(USER_MODULES)
    live = sorted(m for m in reached if _is_live(m))
    assert not live, f"user strategies reach live modules: {live}"
    init = _module_file("ideas")
    assert init is None or not _imports("ideas", init) - {"__future__", "annotations"}, \
        "ideas/__init__.py must stay import-free (it is part of the router's import path)"


def test_the_guard_catches_a_live_import():
    assert _is_live("ideas.ideas.service") and _is_live("collector.gateway") and _is_live("trades.api")
    assert not _is_live("collector.bars") and not _is_live("ideas.user_strategies_router")


def test_only_the_api_mounts_the_user_strategy_router_and_nothing_imports_user_modules():
    offenders = []
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(CORE)
        if "tests" in rel.parts or "node_modules" in rel.parts or rel.parts[0] in ("web", "docs"):
            continue
        name = ".".join(rel.with_suffix("").parts).removesuffix(".__init__")
        if name in USER_MODULES:
            continue
        try:
            imps = _imports(name, path)
        except (SyntaxError, UnicodeDecodeError):
            continue
        hit = sorted(i for i in imps if any(i == u or i.startswith(u + ".") for u in USER_MODULES))
        research = name in RESEARCH_READERS and all(i.startswith(("strategy_lab.user_spec", "strategy_lab.user_replay"))
                                                    for i in hit)
        if hit and not research and not (name == MOUNT and hit == ["ideas.user_strategies_router",
                                                                   "ideas.user_strategies_router.build_router"]):
            offenders.append(f"{name}: {hit}")
    assert not offenders, "only ideas/api.py may import a user-strategy module:\n" + "\n".join(offenders)


# Exception (reasoned, for the owner's review; the lead tickets it): offline research tools that replay a CLOSED
# user-strategy spec with the one rule replay (strategy_lab.user_replay.evaluate) instead of a second engine. They may
# import only user_spec / user_replay (never the store or the router), and nothing may import them (CLI tools only).
RESEARCH_READERS = {
    "backtest.tools.ema_cross_study": "owner request 4 Nov 2026: EMA 9/20 vs 9/21 crossover study on the user-strategy "
                                      "replay (no new engine); research only, run offline in a throwaway container",
}


def test_research_readers_of_user_modules_are_leaves():
    importers = []
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(CORE)
        if "tests" in rel.parts or "node_modules" in rel.parts or rel.parts[0] in ("web", "docs"):
            continue
        name = ".".join(rel.with_suffix("").parts).removesuffix(".__init__")
        try:
            imps = _imports(name, path)
        except (SyntaxError, UnicodeDecodeError):
            continue
        importers += [f"{name} -> {r}" for r in RESEARCH_READERS if any(i == r or i.startswith(r + ".") for i in imps)]
    assert not importers, "a research reader of the user-strategy modules must stay a CLI leaf:\n" + "\n".join(importers)


def test_only_the_user_store_names_the_user_database():
    names = ("user_strategies.sqlite3", "MIA_USER_STRATEGIES_DB", "user_strategy_versions", "user_strategy_runs")
    found = []
    for path in sorted(CORE.rglob("*.py")):
        rel = path.relative_to(CORE)
        if "tests" in rel.parts or rel.parts[0] in ("web",) or rel.as_posix() == "strategy_lab/user_store.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        found += [f"{rel.as_posix()}: {n}" for n in names if n in text]
    assert not found, found


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(CORE))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ideas.user_strategies_router import PREFIX, build_router
    from strategy_lab.user_store import UserStrategyStore

    store = UserStrategyStore(tmp_path / "u.sqlite3")
    router = build_router(store)
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app), store, router, PREFIX


def test_router_serves_only_its_own_prefix_and_writes_only_the_user_store(client):
    tc, store, router, prefix = client
    paths = {r.path for r in router.routes}
    assert paths and all(p.startswith(prefix) for p in paths)
    writes = {(r.path, m) for r in router.routes for m in r.methods if m not in ("GET", "HEAD")}
    assert writes == {(prefix, "POST"), (prefix + "/{strategy_id}/activate", "POST"),
                      (prefix + "/{strategy_id}/deactivate", "POST")}
    spec = tc.get(prefix + "/catalogue").json()   # a read never writes
    assert spec["max_active"] == 5 and not store.list()


def test_t2122_the_old_user_rules_feature_is_deleted():
    """T-2122 (owner 28 Oct 2026): the owner's own-rules feature (T-643) is deleted, not switched off: no package, no
    yaml, no engine hook and no override variable (the runtime already refused it). Research stays in docs/research."""
    assert not (CORE / "collector" / "user_rules").exists()
    assert not (CORE / "config" / "user_rules.yaml").exists()
    service = (CORE / "collector" / "service.py").read_text(encoding="utf-8")
    assert "bar_hook" not in service and "user_rules" not in service
    for path in (CORE / "collector").rglob("*.py"):
        assert "MIA_USER_RULES_OVERRIDE" not in path.read_text(encoding="utf-8", errors="ignore"), path
