"""T-1237: each service imports only its own packages and the shared modules (docs/architecture/owners.yaml `services`
and `shared`); a shared module imports no service package. Every cross-service import that exists today is listed in
owners.yaml `import_boundaries.exceptions` as an (importing file, package) pair with its reason; the list only shrinks
(T-1250 moves each one behind an HTTP API or a market_contracts module). Third-party and standard-library imports are
not judged here."""
from __future__ import annotations

import pytest

from .index import index
from .rules import import_crossings, package_owner


@pytest.fixture(scope="module")
def idx():
    return index()


def _listed(owners) -> set[tuple[str, str]]:
    return {(e["path"], e["imports"]) for e in owners["import_boundaries"]["exceptions"]}


def test_no_new_cross_service_import(idx):
    listed = _listed(idx.owners)
    new = sorted({(f.path, f.detail) for f in import_crossings(idx)} - listed)
    assert not new, ("cross-service import(s): call the owner's HTTP API or move the shared part to market_contracts; "
                     "only with a ticket, list the pair under import_boundaries.exceptions in "
                     "docs/architecture/owners.yaml:\n" + "\n".join(f"{p} imports {m}" for p, m in new))


def test_import_exceptions_only_shrink(idx):
    found = {(f.path, f.detail) for f in import_crossings(idx)}
    gone = sorted(_listed(idx.owners) - found)
    assert not gone, "these imports are gone; delete their exceptions: " + "; ".join(f"{p} {m}" for p, m in gone)


def test_shared_modules_import_no_service_package(idx):
    owner_of = package_owner(idx.owners)
    bad = [f"{rel}:{line} imports {module}" for rel, f in idx.py.items() if f.service == "shared"
           for line, module in f.imports if owner_of.get(module.split(".")[0]) not in (None, "shared")]
    assert not bad, bad
    assert not [e for e in idx.owners["import_boundaries"]["exceptions"]
                if idx.service_of(e["path"]) == "shared"], "a shared module may not have an import exception"


def test_every_service_package_exists_and_has_one_owner(idx):
    seen = {}
    for service, spec in idx.owners["services"].items():
        for path in spec["paths"]:
            assert (idx.root / path).is_dir(), f"{service}: {path} is missing"
        for pkg in spec.get("packages") or []:
            assert pkg not in seen, f"{pkg} owned by {seen[pkg]} and {service}"
            seen[pkg] = service
    for item in idx.owners["shared"]:
        assert (idx.root / item["path"].rstrip("/")).exists(), item["path"]
        assert item.get("reason"), item["path"]
