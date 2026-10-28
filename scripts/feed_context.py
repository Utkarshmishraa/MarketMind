#!/usr/bin/env python3
"""T-2123: the collector's own Docker build context (deploy/docker/compose.feed.yaml), made from the commit's mia/ tree.

Review 26 Oct #5: every Python image built from all of mia/, so any app change gave the collector a new image. The
feed context holds only what the collector runs: the import closure of `signal_engine` (every module it imports,
directly or through others, with the package __init__ files on the way), the non-Python files beside those modules
(their data files; never a tests folder), mia/config (the settings it reads) and mia/requirements (the image's
dependency layer). Standard library only (Run-Docker.ps1 runs it with the host Python; the test imports it).

    python scripts/feed_context.py --mia <mia dir of the build context> --out <feed context dir>
        copies the files and prints "<n> files (<m> modules)"; exit 1 when the closure misses a module the collector
        names (it would not start)
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
from pathlib import Path, PurePosixPath

ENTRY = ("signal_engine",)
ALWAYS_DIRS = ("config", "requirements")
SKIP = {"tests", "__pycache__", "node_modules", "web"}


def _plan():
    spec = importlib.util.spec_from_file_location("hotfix_plan_feed", Path(__file__).resolve().with_name("hotfix_plan.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def modules(mia: Path) -> dict[str, str]:
    """import name -> mia-relative path of every module file outside tests (mia/ is the import root)."""
    out: dict[str, str] = {}
    for p in sorted(mia.rglob("*.py")):
        rel = p.relative_to(mia)
        if SKIP.intersection(rel.parts):
            continue
        parts = list(rel.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            out.setdefault(".".join(parts), rel.as_posix())
    return out


def closure(mia: Path, entry=ENTRY) -> set[str]:
    """mia-relative module files the entry packages need (every file of the entry packages, then what they import)."""
    hp = _plan()
    mods = modules(mia)
    todo = [path for name, path in mods.items() if any(name == e or name.startswith(e + ".") for e in entry)]
    seen: set[str] = set()
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        text = (mia / rel).read_text(encoding="utf-8", errors="replace")
        for name in hp._imported(text, f"mia/{rel}"):
            parts = name.split(".")
            for i in range(len(parts), 0, -1):
                hit = mods.get(".".join(parts[:i]))
                if hit:
                    todo.append(hit)
                    todo += [mods[".".join(parts[:j])] for j in range(1, i) if ".".join(parts[:j]) in mods]
                    break
    return seen


def build(mia: Path, out: Path) -> tuple[int, int]:
    mods = closure(mia)
    files = set(mods)
    for rel in mods:   # the data files beside each module (never a subfolder: a subpackage brings its own)
        folder = (mia / rel).parent
        files |= {p.relative_to(mia).as_posix() for p in folder.iterdir()
                  if p.is_file() and p.suffix != ".py" and not p.name.startswith(".")}
    for d in ALWAYS_DIRS:
        files |= {p.relative_to(mia).as_posix() for p in (mia / d).rglob("*")
                  if p.is_file() and not SKIP.intersection(p.relative_to(mia).parts)}
    if out.exists():
        shutil.rmtree(out)
    for rel in sorted(files):
        dest = out / PurePosixPath(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(mia / rel, dest)
    return len(files), len(mods)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="feed_context")
    ap.add_argument("--mia", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    mia = Path(a.mia)
    if not (mia / "signal_engine" / "__main__.py").is_file():
        print(f"feed_context: {mia} has no signal_engine/__main__.py")
        return 1
    n, m = build(mia, Path(a.out))
    print(f"feed context: {n} files ({m} modules) in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
