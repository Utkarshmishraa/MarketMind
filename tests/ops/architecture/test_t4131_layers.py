"""T-4131 (owner 19 Nov 2026): one role per module and service (docs/ARCHITECTURE.md section 13, "Target map").

1. Every FastAPI app in the repository installs the one HTTP chain (shared.observability.http_chain.install_http_chain:
   request lines with the correlation id, route budgets, the error shape, security headers, the body limit) in the
   file that creates it, or is listed in NOT_YET_ON_THE_CHAIN with its ticket and reason until its migration. A listed
   app that now installs the chain (or is gone) must leave the list.
2. core/market_events is layered: each module declares one role (ROLES); controllers hold no SQL, no file I/O, no
   provider HTTP and import only services, DTOs and the configuration read; services hold no SQL and no file I/O;
   only the repository and the adapters touch files; the DTOs touch nothing; no module imports a controller; every
   public function, class and module has a docstring. A new module must declare its role here.

All facts come from the one code index (index.py: apps, chain_installs, sql, io_calls, undocumented, module_doc).
Fails on the old code: no app installed the chain and none was listed; market_events/store.py mixed the shapes, the
files and the merge rules, cli.py held the download and the push, combined_oi.py its command and its job."""
from __future__ import annotations

import pytest

from .index import index, scan_python

# rel path -> (ticket, reason). Remove an entry when that app installs the chain; never add one to pass.
NOT_YET_ON_THE_CHAIN = {
    "core/market_data/api.py": ("T-4131", "migration order 3 (docs/ARCHITECTURE.md section 13): the chain changes every "
                                "market-data answer; in session a market-data deploy needs the owner's reason, so off-market"),
    "core/trades/api.py": ("T-4131", "migration order 4: core/trades is held by the P0 P&L work of 19 Nov 2026"),
    "core/broker/src/app_factory.py": ("T-4131", "migration order 5: the broker's own controllers / services / DTOs "
                                       "move behind the chain in one change"),
    "core/ideas/api.py": ("T-4131", "migration order 6: the largest app (167 routes); the chain first, then one router "
                          "at a time"),
    "ai/src/aiad/api/app.py": ("T-4131", "migration order 7: ai follows ai/AGENTS.md; its image must carry the shared "
                               "chain first"),
    "core/collector/service.py": ("T-4131", "migration order 8: the protected capture changes only off-market through "
                                  "mm deploy collector"),
}

MARKET_EVENTS = "core/market_events/"
ROLES = {
    "__init__.py": "package",
    "cli.py": "controller", "combined_oi.py": "controller",
    "service.py": "service", "mwpl_service.py": "service", "ban_retry.py": "service",
    "repository.py": "repository",
    "dto.py": "dto",
    "sources.py": "adapter", "releases.py": "adapter",
}
CONTROLLER_REPOSITORY_NAMES = {"load_config"}   # the one repository read a controller makes: which configuration runs
STDLIB_OK = {"__future__", "argparse", "datetime", "json", "sys", "typing", "logging"}


def market_events_files():
    return {rel[len(MARKET_EVENTS):]: f for rel, f in index().py.items() if rel.startswith(MARKET_EVENTS)
            and "/" not in rel[len(MARKET_EVENTS):]}


def role_of(module: str) -> str | None:
    """'market_events.service' -> 'service' (None outside market_events)."""
    if not module.startswith("market_events"):
        return None
    name = module.split(".", 1)[1] if "." in module else "__init__"
    return ROLES.get(name.split(".")[0] + ".py")


def test_the_index_sees_apps_chain_installs_sql_io_and_missing_docstrings():
    source = ('"""m."""\nimport json\nfrom fastapi import FastAPI\n'
              'def build():\n    """b."""\n    app = FastAPI()\n    install_http_chain(app, service="x")\n'
              '    open("f").read()\n    json.dump({}, None)\n    return "SELECT a FROM t WHERE b = ?"\n'
              'def bare():\n    return "select the best strike"\n'
              'class Thing:\n    def run(self):\n        pass\n')
    f = scan_python("core/x/api.py", source, "x")
    assert f.apps == [(6, "build")] and f.chain_installs == [7]
    assert [c for _, c in f.io_calls] == ["open", "json.dump"] and f.sql == [10]
    assert [n for _, n in f.undocumented] == ["bare", "Thing", "run"] and f.module_doc


def test_every_fastapi_app_installs_the_one_http_chain_or_is_a_listed_exception():
    idx = index()
    apps = {rel: f for rel, f in idx.py.items() if f.apps}
    assert apps, "the index found no FastAPI app: the scan is broken"
    missing = sorted(rel for rel, f in apps.items() if not f.chain_installs and rel not in NOT_YET_ON_THE_CHAIN)
    assert not missing, ("a FastAPI app without the HTTP chain: call shared.observability.http_chain."
                         f"install_http_chain(app, service=...) where the app is created: {missing}")
    stale = sorted(rel for rel in NOT_YET_ON_THE_CHAIN if rel not in apps or apps[rel].chain_installs)
    assert not stale, f"exceptions whose app now installs the chain or is gone: delete them: {stale}"
    for rel, (ticket, reason) in NOT_YET_ON_THE_CHAIN.items():
        assert ticket.startswith("T-") and len(reason) > 20, rel
    assert any(f.chain_installs for f in apps.values()), "no app installs the chain"


def test_every_market_events_module_declares_one_role():
    files = market_events_files()
    assert set(files) == set(ROLES), ("a market_events module without a role (or a role without a module): add it to "
                                      f"ROLES: {sorted(set(files) ^ set(ROLES))}")


@pytest.mark.parametrize("name", sorted(n for n, r in ROLES.items() if r == "controller"))
def test_market_events_controllers_hold_no_sql_no_io_and_call_only_services(name):
    f = market_events_files()[name]
    assert not f.sql and not f.sqlite_opens, f"{name}: SQL in a controller (lines {f.sql or f.sqlite_opens})"
    assert not f.io_calls, f"{name}: file I/O in a controller: {f.io_calls}"
    bad = []
    for line, module in f.imports:
        top = module.split(".")[0]
        role = role_of(module)
        if role in ("service", "dto"):
            continue
        if role == "repository":
            continue   # the names are checked below
        if top in STDLIB_OK or module.startswith("shared.observability"):
            continue
        bad.append((line, module))
    assert not bad, f"{name}: a controller imports beyond services, DTOs and the config read: {bad}"
    text = (index().root / MARKET_EVENTS / name).read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("from market_events.repository import"):
            names = {n.strip() for n in line.split("import", 1)[1].split("#")[0].split(",")}
            assert names <= CONTROLLER_REPOSITORY_NAMES, f"{name}: a controller reads the store directly: {names}"


@pytest.mark.parametrize("name", sorted(n for n, r in ROLES.items() if r == "service"))
def test_market_events_services_hold_no_sql_and_no_file_io(name):
    f = market_events_files()[name]
    assert not f.sql and not f.sqlite_opens, f"{name}: SQL in a service: move it to the repository"
    assert not f.io_calls, f"{name}: file I/O in a service: move it to market_events.repository: {f.io_calls}"


def test_the_market_events_repository_and_dtos_stay_in_their_role():
    files = market_events_files()
    repo, dto = files["repository.py"], files["dto.py"]
    assert not any(m.split(".")[0] == "httpx" for _, m in repo.imports), "the repository calls no provider"
    assert not [m for _, m in repo.imports if role_of(m) not in (None, "dto")], "the repository imports only DTOs"
    assert not dto.io_calls and not dto.sqlite_opens and not dto.sql, "a DTO module touches no file or database"
    assert not [m for _, m in dto.imports if m.split(".")[0] not in {"__future__", "datetime", "typing", "shared"}]


def test_no_market_events_module_imports_a_controller():
    idx = index()
    found = [(rel, line, m) for rel, f in idx.py.items() for line, m in f.imports
             if role_of(m) == "controller" and not rel.startswith("tests/")]
    assert not found, f"only the command line runs a controller; import the service instead: {found}"


def test_market_events_functions_and_modules_are_documented():
    files = market_events_files()
    missing = [f"{name}:{line} {what}" for name, f in files.items() for line, what in f.undocumented]
    missing += [f"{name}: module" for name, f in files.items() if not f.module_doc]
    assert not missing, f"a public function, class or module without a docstring (what it does, reads, writes, " \
                        f"fails on): {missing}"
