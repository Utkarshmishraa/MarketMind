#!/usr/bin/env python3
"""T-3890: which files the collector shares with the app differ between the commit the collector runs and a new one.

The collector is its own compose project and image (deploy/docker/compose.feed.yaml) and only `mm deploy collector`
changes it, refused in the session hold. An in-session app deploy (PARTIAL in deploy-log.tsv) therefore leaves the
collector on older shared code (core/shared/*, the top-level modules it imports) and config (core/config/*) than the
app services that read what it writes. This lists exactly those files, so the deploy can say them (or refuse); files
only the collector runs (core/collector/*) are not drift: they change nothing the app reads.

The collector's inputs are its build inputs: the import closure of `collector` (scripts/feed_context.py, the same
closure its image is built from), the files beside those modules, core/config and core/requirements.

    python scripts/collector_drift.py --running <sha the collector runs> [--target <sha>]  (default target: HEAD)
        exit 0 and "no drift" when none differ, exit 3 and the file list when some do, exit 2 when git cannot tell.
        --running defaults to local-data/deploy-smoke/last-good-collector.txt. Read-only: git and files only.
Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
RUNNING_RECORD = ROOT / "local-data" / "deploy-smoke" / "last-good-collector.txt"
EXIT_DRIFT = 3


def _feed_context():
    spec = importlib.util.spec_from_file_location("feed_context_drift", Path(__file__).resolve().with_name("feed_context.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def is_collector_input(path: str, closure: set[str]) -> bool:
    """A repo-relative path ('core/...') the collector image is built from (feed_context.build's file set)."""
    p = PurePosixPath(path)
    if p.parts[:1] != ("core",) or len(p.parts) < 2:
        return False
    rel = PurePosixPath(*p.parts[1:])
    fc = _feed_context()
    if fc.SKIP.intersection(rel.parts):
        return False
    if rel.parts[0] in fc.ALWAYS_DIRS or rel.as_posix() in closure:
        return True
    folders = {PurePosixPath(m).parent for m in closure}   # data files beside a closure module (never a subfolder)
    return rel.suffix != ".py" and not rel.name.startswith(".") and rel.parent in folders


def shared_drift(changed: list[str], closure: set[str]) -> list[str]:
    """The changed collector inputs the app also runs or reads: every input outside core/collector/ and core/requirements/."""
    return sorted(c for c in changed if is_collector_input(c, closure)
                  and not c.startswith(("core/collector/", "core/requirements/")))


def drift(repo: Path, running: str, target: str = "HEAD", mia: Path | None = None) -> list[str] | None:
    """Shared drift between ``running`` and ``target`` (None when git cannot tell). The closure is read from ``mia``
    (default: the repo's core/, the tree being deployed)."""
    done = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", running, target, "--", "core"],
                          capture_output=True, text=True)
    if done.returncode != 0:
        return None
    closure = _feed_context().closure(mia or repo / "core")
    return shared_drift([line.strip() for line in done.stdout.splitlines() if line.strip()], closure)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="collector_drift")
    ap.add_argument("--running", help="the commit the collector runs (default: last-good-collector.txt)")
    ap.add_argument("--target", default="HEAD")
    ap.add_argument("--repo", default=str(ROOT))
    a = ap.parse_args(argv)
    running = (a.running or (RUNNING_RECORD.read_text(encoding="utf-8").strip() if RUNNING_RECORD.is_file() else "")).strip()
    if not running:
        print("collector drift: unknown, no record of the commit the collector runs")
        return 2
    files = drift(Path(a.repo), running, a.target)
    if files is None:
        print(f"collector drift: unknown, git could not compare {running[:8]} with {a.target}")
        return 2
    if not files:
        print(f"collector drift: none, the collector ({running[:8]}) shares the same code and config as {a.target}")
        return 0
    print(f"collector drift: {len(files)} file(s) the collector shares with the app differ between the commit it runs "
          f"({running[:8]}) and {a.target}; the app would read them newer than the collector writes:")
    for f in files:
        print(f"  {f}")
    return EXIT_DRIFT


if __name__ == "__main__":
    sys.exit(main())
