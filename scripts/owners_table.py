"""Generate docs/ARCHITECTURE.md section 2 (the one-owner-per-domain table) from docs/architecture/owners.yaml.

    python scripts/owners_table.py            print the table
    python scripts/owners_table.py --check    exit 1 when ARCHITECTURE.md differs from owners.yaml
    python scripts/owners_table.py --write    rewrite the table in ARCHITECTURE.md

owners.yaml is the source; the table is never edited by hand (tests/ops/architecture/test_owners_table.py).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OWNERS = ROOT / "docs" / "architecture" / "owners.yaml"
DOC = ROOT / "docs" / "ARCHITECTURE.md"
BEGIN = "<!-- owners-table: generated from docs/architecture/owners.yaml by scripts/owners_table.py; do not edit -->"
END = "<!-- /owners-table -->"
HEADER = ("| Domain | Owner (container) | Store | Readers | GAP / ticket |", "|---|---|---|---|---|")


def render(owners: dict) -> str:
    rows = list(HEADER)
    for domain in owners["domains"]:
        if domain.get("table", True) is False:
            continue
        cells = [domain["domain"], domain["owner"]["label"], domain.get("store") or "-", domain.get("readers") or "-",
                 domain.get("gap") or "-"]
        assert not any("|" in c or "\n" in c for c in cells), f"{domain['id']}: a cell holds '|' or a newline"
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def block(owners: dict) -> str:
    return f"{BEGIN}\n{render(owners)}\n{END}"


def current(doc: str) -> str:
    start, stop = doc.find(BEGIN), doc.find(END)
    if start < 0 or stop < start:
        raise SystemExit(f"{DOC.name}: the generated-table markers are missing")
    return doc[start:stop + len(END)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    owners = yaml.safe_load(OWNERS.read_text(encoding="utf-8"))
    wanted = block(owners)
    if not (args.check or args.write):
        print(render(owners))
        return 0
    doc = DOC.read_text(encoding="utf-8")
    if args.check:
        if current(doc) != wanted:
            print(f"{DOC.relative_to(ROOT)} section 2 differs from owners.yaml: run python scripts/owners_table.py --write")
            return 1
        return 0
    DOC.write_text(doc.replace(current(doc), wanted), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
