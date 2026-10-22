"""T-1233: docs/architecture/owners.yaml is the ONE ownership file; docs/ARCHITECTURE.md section 2 is generated from it
(python scripts/owners_table.py --write) and this test fails when the two differ, so the doc cannot drift."""
from __future__ import annotations

import importlib.util
import re

import pytest

from .index import ROOT, load_owners

spec = importlib.util.spec_from_file_location("owners_table", ROOT / "scripts" / "owners_table.py")
owners_table = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owners_table)

REQUIRED = ("id", "domain", "owner")


@pytest.fixture(scope="module")
def owners():
    return load_owners()


def test_architecture_section_2_is_the_table_generated_from_owners_yaml(owners):
    doc = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert owners_table.current(doc) == owners_table.block(owners), (
        "docs/ARCHITECTURE.md section 2 differs from docs/architecture/owners.yaml: edit owners.yaml, then run "
        "python scripts/owners_table.py --write")
    section = doc[doc.index("## 2."):doc.index("## 3.")]
    assert section.count("| Domain |") == 1, "a second, hand-written ownership table in section 2"


def test_a_hand_edit_of_the_table_is_caught(owners):
    wanted = owners_table.block(owners)
    doc = f"## 2. x\n\n{wanted}\n\n## 3. y\n"
    assert owners_table.current(doc) == wanted
    rows = wanted.splitlines()
    rows[3] = rows[3].replace(" | ", " | someone else's ", 1)   # a hand edit of one owner cell
    edited = doc.replace(wanted, "\n".join(rows))
    assert owners_table.current(edited) != wanted


def test_every_domain_names_owner_store_writers_readers(owners):
    services = set(owners["services"]) | {"shared", "all"}
    ids = [d["id"] for d in owners["domains"]]
    assert len(ids) == len(set(ids)), "duplicate domain id"
    for domain in owners["domains"]:
        for key in REQUIRED:
            assert domain.get(key), (domain.get("id"), key)
        assert domain["owner"]["service"] in services, domain["id"]
        for path in [*domain["owner"].get("modules", []), *domain.get("writers", [])]:
            assert (ROOT / path.rstrip("/")).exists(), f"{domain['id']}: {path} does not exist"
        if domain.get("table", True):
            for key in ("store", "readers", "gap"):
                assert domain.get(key), (domain["id"], key)


def test_every_exception_has_a_reason_and_a_ticket(owners):
    entries = [e for d in owners["domains"] for c in d.get("checks") or [] for e in c.get("exceptions") or []]
    entries += owners["import_boundaries"]["exceptions"]
    assert entries
    for entry in entries:
        assert entry.get("path") and entry.get("reason"), entry
        assert re.fullmatch(r"T-\d+", str(entry.get("ticket"))), entry


def test_every_code_file_belongs_to_one_service_or_the_shared_set():
    from .index import index
    idx = index()
    unassigned = sorted(rel for rel, f in idx.files().items() if f.service is None)
    assert not unassigned, f"add these to a service or `shared` in docs/architecture/owners.yaml: {unassigned}"
