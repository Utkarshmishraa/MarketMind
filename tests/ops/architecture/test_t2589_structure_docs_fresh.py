"""T-2589 (owner 1 Nov 2026: "I have to keep asking for ... architecture update every now and then"): a commit that
changes the stack's shape (compose services, front-door routes, services.json, owners.yaml) must find every generated
architecture doc up to date, on every develop push (this folder is in the guard manifest, tests/guards.txt).

What already covered it before this file, and stays: the owners table (test_owners_table.py, this folder), the route
ledger counts (tests/ops/test_app_mvc_migration_inventory.py, in the manifest: a new or removed route fails until a
person updates the count and its sentence in docs/ARCHITECTURE.md section 12) and arch_docs_check.py (the branch touches
ARCHITECTURE.md or a generated doc). The missing link was the architecture DIAGRAMS: their freshness test
(tests/ops/test_t1611_architecture_diagrams.py) ran only when the change-impact gate selected it, and the pre-commit hook
regenerates them only where the hook is installed, so a commit made without it (another tool, a WSL git) reached develop
with stale drawings. This guard runs the check of every generator a structure file feeds (found through scripts/regen.py,
never a second list)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("regen_t2589", ROOT / "scripts" / "regen.py")
regen = importlib.util.module_from_spec(_spec)
sys.modules["regen_t2589"] = regen
_spec.loader.exec_module(regen)

# the files that define the stack's shape; each feeds one or more generators of scripts/regen.py
STRUCTURE = ("deploy/docker/compose.yaml", "deploy/docker/compose.feed.yaml", "deploy/docker/services.json",
             "core/web/lib/front-door-routes.json", "docs/architecture/owners.yaml")


def structure_generators(gens):
    """The generators a structure file feeds (the every-commit status block is not one: it has no structure source)."""
    return [g for g, why in regen.triggered(list(STRUCTURE), gens) if why != [regen.EVERY_COMMIT]]


def stale(root: Path, gens) -> list[str]:
    return [g.name for g in gens if regen._run(root, g, g.check).returncode != 0]


def test_every_structure_file_feeds_the_diagrams_and_the_owners_table():
    names = {g.name for g in structure_generators(regen.generators(ROOT))}
    assert {"architecture", "owners_table"} <= names, names
    for path in STRUCTURE:
        assert (ROOT / path).is_file(), path


def test_the_generated_architecture_docs_match_the_committed_structure():
    found = stale(ROOT, structure_generators(regen.generators(ROOT)))
    assert not found, (f"generated architecture docs are stale: {found}; run  python scripts/regen.py --all  and commit "
                       "the result (the pre-commit hook does it when installed: git config core.hooksPath .githooks)")


def test_a_stale_generator_is_reported(tmp_path):
    """The guard reports a generator whose check fails (old code: nothing on the develop push ran the diagrams check)."""
    (tmp_path / "gen.py").write_text("import sys\nsys.exit(1 if '--check' in sys.argv else 0)\n", encoding="utf-8")
    fake = regen.Generator("fake", "gen.py", [], ["--check"], ["deploy/docker/compose.yaml"], ["out/"])
    assert structure_generators([fake]) == [fake]
    assert stale(tmp_path, [fake]) == ["fake"]
