"""T-482 (UD-9): docs/RUN-AND-DEBUG.md stays short and complete: every systemd unit in mia/deploy/systemd and
deploy/systemd, every port of docs/OPERATIONS.md section 6 and every root .cmd file is listed, and every repository
path the page names exists."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC_PATH = ROOT / "docs" / "RUN-AND-DEBUG.md"
DOC = DOC_PATH.read_text(encoding="utf-8")
UNIT_DIRS = (ROOT / "mia" / "deploy" / "systemd", ROOT / "deploy" / "systemd")
REPO_PREFIXES = ("scripts/", "docs/", "deploy/", "mia/", "aiad/", "tests/", "evidence/")


def test_doc_is_under_200_lines():
    assert len(DOC.splitlines()) < 200


def _units() -> set[str]:
    names = set()
    for d in UNIT_DIRS:
        for p in d.iterdir():
            name = p.name.removesuffix(".in")
            if name.endswith((".service", ".timer", ".target")):
                names.add(name)
    return names


def test_every_systemd_unit_is_listed():
    units = _units()
    assert len(units) > 20
    missing = []
    for unit in sorted(units):
        base, kind = unit.rsplit(".", 1)
        if kind == "target":
            ok = f"`{unit}`" in DOC
        else:
            ok = f"`{base}`" in DOC or f"`{unit}`" in DOC
        if not ok:
            missing.append(unit)
    assert not missing, f"units missing from RUN-AND-DEBUG.md: {missing}"


def _operations_ports() -> set[str]:
    ops = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    section = ops[ops.index("## 6."):]
    section = section[: section.index("\n## ", 5)]
    ports = set()
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"[\d /]+", cells[1]):
            ports.update(re.findall(r"\d{4,5}", cells[1]))
    return ports


def test_every_operations_port_is_listed():
    ports = _operations_ports()
    assert {"8000", "8001", "8002", "3000", "8004", "8766", "3100", "11434"} <= ports
    assert "4174" not in ports and "4174" not in DOC        # T-594 (D-34): the second Insight copy is retired
    assert "4173" not in ports                              # T-1144 (owner 20 Oct): the :4173 Insight UI is retired
    missing = [p for p in sorted(ports) if not re.search(rf"\|\s*{p}\s*\|", DOC)]
    assert not missing, f"ports missing from the RUN-AND-DEBUG.md tables: {missing}"


def test_every_root_cmd_is_listed():
    cmds = sorted(p.name for p in ROOT.glob("*.cmd"))
    assert cmds
    missing = [c for c in cmds if f"`{c}`" not in DOC]
    assert not missing, f"root .cmd files missing: {missing}"


def test_every_named_repository_path_exists():
    named = set()
    for token in re.findall(r"`([^`]+)`", DOC):
        for word in token.split():
            word = word.strip("\"'(),")
            if word.startswith(REPO_PREFIXES) and "<" not in word:
                named.add(word.rstrip("/"))
        if re.fullmatch(r"[\w-]+\.cmd", token):
            named.add(token)
    assert len(named) > 10
    missing = [p for p in sorted(named) if not (ROOT / p).exists()]
    assert not missing, f"paths named in RUN-AND-DEBUG.md that do not exist: {missing}"
