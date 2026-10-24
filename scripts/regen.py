#!/usr/bin/env python3
"""T-1705: the ONE entry point for every generated file (architect rec 2: gate e1807335 failed on a hand-edited
ui-tokens.css). Generated files are never edited by hand: change the source, then regenerate.

    python scripts/regen.py --all       run every generator (writes its outputs)
    python scripts/regen.py --check     exit 1 when any generated file differs from a fresh generation (writes nothing)
    python scripts/regen.py --staged    the pre-commit hook (.githooks/pre-commit): for every generator with a staged
                                        source or a staged output, regenerate when stale, `git add` its outputs and
                                        print what it did; exit 1 when a generator fails
    python scripts/regen.py --list      the generators with their sources and outputs

Generators (each script stays the one owner of its rendering; this file only knows how to call it):
    ui_tokens       scripts/ui_tokens.py              mia/config/ui/*.json -> web + Desk ui-tokens.css, ui-layout.js
    owners_table    scripts/owners_table.py --write   docs/architecture/owners.yaml -> docs/ARCHITECTURE.md section 2
    batches_table   scripts/batches_table.py --write  mia/config/batches.yaml -> docs/BATCHES_AND_CALENDAR.md job table
    architecture    scripts/architecture_diagrams.py  compose/services/config files -> architecture SVGs + JSON
    board           scripts/tasks.py export           the task database / docs/board.json -> docs/BOARD.md
Sources and outputs are read from the generators' own constants, never repeated here. A generator whose script is
missing (a partial checkout) is skipped.
"""
from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import strip_git_env  # noqa: E402  (T-1628: never inherit GIT_DIR / GIT_WORK_TREE)


@dataclass
class Generator:
    name: str
    script: str                 # relative to the repository root
    write: list[str]            # arguments that write the outputs
    check: list[str]            # arguments that exit 1 when an output is stale
    sources: list[str]          # files or folders (ending in /) whose change needs a regeneration
    outputs: list[str]          # files or folders (ending in /) the generator writes


def _module(root: Path, script: str):
    spec = importlib.util.spec_from_file_location(f"regen_{Path(script).stem}", root / script)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod   # dataclasses and typing look the module up by name
    spec.loader.exec_module(mod)
    return mod


def _rel(root: Path, path: Path, folder: bool = False) -> str:
    rel = Path(path).resolve().relative_to(root.resolve()).as_posix()
    return rel + "/" if folder else rel


def generators(root: Path = ROOT) -> list[Generator]:
    out = []
    if (root / "scripts/ui_tokens.py").is_file():
        m = _module(root, "scripts/ui_tokens.py")
        out.append(Generator("ui_tokens", "scripts/ui_tokens.py", [], ["--check"],
                             ["scripts/ui_tokens.py", _rel(root, m.CONFIG, folder=True)],
                             [m.WEB_CSS, m.DESK_CSS, m.LAYOUT_JS]))
    if (root / "scripts/owners_table.py").is_file():
        m = _module(root, "scripts/owners_table.py")
        out.append(Generator("owners_table", "scripts/owners_table.py", ["--write"], ["--check"],
                             ["scripts/owners_table.py", _rel(root, m.OWNERS)], [_rel(root, m.DOC)]))
    if (root / "scripts/batches_table.py").is_file():   # T-1538
        m = _module(root, "scripts/batches_table.py")
        out.append(Generator("batches_table", "scripts/batches_table.py", ["--write"], ["--check"],
                             ["scripts/batches_table.py", _rel(root, m.SOURCE)], [_rel(root, m.DOC)]))
    if (root / "scripts/architecture_diagrams.py").is_file():
        m = _module(root, "scripts/architecture_diagrams.py")
        out.append(Generator("architecture", "scripts/architecture_diagrams.py", [], ["--check"],
                             ["scripts/architecture_diagrams.py", *m.SOURCES.values()],
                             [_rel(root, d, folder=True) for d in m.OUT_DIRS]))
    if (root / "scripts/tasks.py").is_file():
        m = _module(root, "scripts/tasks.py")
        out.append(Generator("board", "scripts/tasks.py", ["export"], ["export", "--check"],
                             ["scripts/tasks.py", m.JSON_REL.as_posix()], [m.MD_REL.as_posix(), m.JSON_REL.as_posix()]))
    return out


def _hit(path: str, entries: list[str]) -> bool:
    return any(path.startswith(e) if e.endswith("/") else path == e for e in entries)


def triggered(staged: list[str], gens: list[Generator]) -> list[tuple[Generator, list[str]]]:
    """The generators a commit touches: a staged source (regenerate its outputs) or a staged output (a hand edit is
    replaced by the generator's own rendering). Returns (generator, the staged paths that triggered it)."""
    hits = []
    for g in gens:
        why = [p for p in staged if _hit(p, g.sources) or _hit(p, g.outputs)]
        if why:
            hits.append((g, why))
    return hits


def _run(root: Path, g: Generator, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / g.script), *args], cwd=root, capture_output=True, text=True,
                          env=strip_git_env())


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=strip_git_env())


def run_all(root: Path, gens: list[Generator]) -> int:
    bad = 0
    for g in gens:
        r = _run(root, g, g.write)
        print(f"regen: {g.name}: {'ok' if r.returncode == 0 else 'FAILED'}{(' - ' + r.stdout.strip()) if r.stdout.strip() else ''}")
        if r.returncode:
            print(r.stderr.strip()[-2000:], file=sys.stderr)
            bad += 1
    return 1 if bad else 0


def run_check(root: Path, gens: list[Generator]) -> int:
    stale = []
    for g in gens:
        r = _run(root, g, g.check)
        if r.returncode:
            stale.append(g.name)
            print(f"regen: {g.name} is STALE: {(r.stdout + r.stderr).strip()[-1500:]}")
    if stale:
        print(f"regen: {len(stale)} generator(s) stale ({', '.join(stale)}): run  python scripts/regen.py --all")
        return 1
    print(f"regen: every generated file is up to date ({', '.join(g.name for g in gens)})")
    return 0


def run_staged(root: Path, gens: list[Generator]) -> int:
    diff = _git(root, "diff", "--cached", "--name-only", "--no-renames")
    if diff.returncode:
        print(f"regen: cannot list the staged files: {diff.stderr.strip()}", file=sys.stderr)
        return 1
    staged = [p.strip() for p in diff.stdout.splitlines() if p.strip()]
    bad = 0
    for g, why in triggered(staged, gens):
        if _run(root, g, g.check).returncode == 0:
            print(f"regen: {g.name}: up to date ({', '.join(why[:3])}{' ...' if len(why) > 3 else ''} staged)")
            continue
        r = _run(root, g, g.write)
        if r.returncode:
            print(f"regen: {g.name} FAILED, nothing committed: {(r.stdout + r.stderr).strip()[-1500:]}")
            bad += 1
            continue
        # the outputs the generator rewrote: they now differ from what was staged (a hand edit or a stale rendering)
        rewritten = [p for p in _git(root, "diff", "--name-only", "--", *g.outputs).stdout.split()]
        rewritten += [p for p in _git(root, "ls-files", "--others", "--exclude-standard", "--", *g.outputs).stdout.split()]
        add = _git(root, "add", "-A", "--", *g.outputs)
        if add.returncode:
            print(f"regen: {g.name}: git add failed: {add.stderr.strip()}")
            bad += 1
            continue
        print(f"regen: {g.name}: {', '.join(why[:3])}{' ...' if len(why) > 3 else ''} staged -> regenerated and staged "
              f"{', '.join(rewritten) or '(nothing differed)'}")
    return 1 if bad else 0


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    gens = generators(root)
    if a.list:
        for g in gens:
            print(f"{g.name}: {g.script} {' '.join(g.write)}\n  sources: {', '.join(g.sources)}\n  outputs: {', '.join(g.outputs)}")
        return 0
    if a.all:
        return run_all(root, gens)
    if a.check:
        return run_check(root, gens)
    return run_staged(root, gens)


if __name__ == "__main__":
    sys.exit(main())
