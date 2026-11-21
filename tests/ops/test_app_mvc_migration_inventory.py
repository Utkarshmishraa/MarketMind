import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "docs/ARCHITECTURE.md"   # T-2529: the ledger is section 12
HTTP_METHODS = r"(?:get|post|put|patch|delete|options|head)"
NEXT_HANDLER_EXPORT = re.compile(
    rf"export\s+(?:async\s+)?(?:function\s+(?:{HTTP_METHODS})\b|"
    rf"const\s+(?:{HTTP_METHODS})\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>)",
    re.IGNORECASE,
)


def files_below(path: Path, name: str) -> list[Path]:
    return list((ROOT / path).rglob(name))


def python_route_declarations(path: str) -> int:
    pattern = re.compile(rf"@(?:app|router)\.{HTTP_METHODS}\s*\(", re.IGNORECASE)
    return sum(len(pattern.findall(source.read_text(encoding="utf-8"))) for source in files_below(Path(path), "*.py"))


def ledger_row(ledger: str, surface: str) -> list[str]:
    """The cells of one row of the route inventory table in docs/ARCHITECTURE.md section 12."""
    for line in ledger.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells and cells[0] == surface:
            return cells
    raise AssertionError(f"docs/ARCHITECTURE.md section 12 has no '{surface}' row in the route inventory")


def first_number(cell: str) -> int:
    return int(re.match(r"\d+", cell).group())


def test_migration_ledger_covers_the_current_application_surface():
    """T-4120: the counts live in ONE place, the ledger table of docs/ARCHITECTURE.md section 12. This test counts the
    declarations in the source and fails until that table says the same, so a new or removed route is noticed and
    recorded by a person (no second set of numbers here, no totals to keep in step)."""
    ledger = LEDGER.read_text(encoding="utf-8")
    next_routes = files_below(Path("core/web/app/api"), "route.js")
    next_methods = sum(len(NEXT_HANDLER_EXPORT.findall(route.read_text(encoding="utf-8"))) for route in next_routes)
    assert ledger_row(ledger, "Web Next.js pages")[1] == str(len(files_below(Path("core/web/app"), "page.jsx")))
    assert ledger_row(ledger, "Web Next.js API")[2] == f"{next_methods} across {len(next_routes)} route modules"
    for service, folder in (("Server FastAPI", "core/broker/src"), ("Orchestrator FastAPI", "core/ideas"),
                            ("Trade Tracker FastAPI", "core/trades"), ("Insight Data FastAPI", "core/market_data")):
        declared = python_route_declarations(folder)
        assert first_number(ledger_row(ledger, service)[2]) == declared,             f"{service}: the source declares {declared} handlers, the ledger in docs/ARCHITECTURE.md says otherwise"
    # T-1225 (owner 22 Oct): the ai web app is retired; ai serves no page (tests/ops/architecture guard)
    assert not (ROOT / "ai" / "apps").exists()
    assert "ai Next.js" not in ledger
    assert "page/view" in ledger
    assert "Complete as part of the broker feature extraction" in ledger
    assert "All 10 route modules delegate to a shared controller and server service" in ledger
    assert "The migration remains incomplete: waves 3–6 are still open" in ledger
