#!/usr/bin/env python3
"""T-1705: the ONE entry point for every generated file (architect rec 2: gate e1807335 failed on a hand-edited
ui-tokens.css). Generated files are never edited by hand: change the source, then regenerate.

    python scripts/regen.py --all       run every generator (writes its outputs)
    python scripts/regen.py --check     exit 1 when any generated file differs from a fresh generation (writes nothing)
    python scripts/regen.py --staged    the pre-commit hook (.githooks/pre-commit): for every generator with a staged
                                        source or a staged output, regenerate FROM THE STAGED FILES when stale, stage
                                        its outputs and print what it did; exit 1 when a generator fails
    python scripts/regen.py --list      the generators with their sources and outputs
    python scripts/regen.py --post-commit   the post-commit hook (.githooks/post-commit, T-2601): after a commit by
                                        explicit path (`git commit <paths>`), put the outputs --staged added to that
                                        commit into the real index too, so the commit leaves a clean tree

Generators (each script stays the one owner of its rendering; this file only knows how to call it):
    ui_tokens       scripts/ui_tokens.py              core/config/ui/*.json -> web ui-tokens.css, ui-layout.js
    owners_table    scripts/owners_table.py --write   docs/architecture/owners.yaml -> docs/ARCHITECTURE.md section 2
    batches_table   scripts/batches_table.py --write  core/config/batches.yaml -> docs/BATCHES_AND_CALENDAR.md job table
    architecture    scripts/architecture_diagrams.py  compose/services/config files -> architecture SVGs + JSON
    board           scripts/tasks.py export           the task database / docs/board.json -> docs/BOARD.md
    current_state   scripts/current_state.py --write  board + local-data deploy record -> docs/CURRENT_STATE.md status
                                                      block (T-2589; runs on EVERY commit: its live part is outside git)
Sources and outputs are read from the generators' own constants, never repeated here. A generator whose script is
missing (a partial checkout) is skipped.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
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
    always: bool = False        # T-2589: checked on every commit (a source outside git, e.g. local-data)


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
                             ["scripts/ui_tokens.py", _rel(root, m.CONFIG, folder=True),
                              _rel(root, m.KITE_NAMES), _rel(root, m.INSTRUMENTS)],   # T-3660: the index list
                             [m.WEB_CSS, m.LAYOUT_JS, m.INDEX_JSON]))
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
    if (root / "scripts/current_state.py").is_file():   # T-2589: after `board`, whose BOARD.md it reads
        m = _module(root, "scripts/current_state.py")
        out.append(Generator("current_state", "scripts/current_state.py", ["--write"], ["--check"],
                             list(m.SOURCES), [_rel(root, m.DOC)], always=True))
    return out


EVERY_COMMIT = "(every commit)"   # the trigger of an `always` generator when none of its files is staged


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
        elif g.always and staged:
            hits.append((g, [EVERY_COMMIT]))
    return hits


def _run(root: Path, g: Generator, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / g.script), *args], cwd=root, capture_output=True, text=True,
                          env=strip_git_env())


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


def _git_env() -> dict:
    """git's environment without redirects, except the index a pre-commit hook was given: `git commit -a` or
    `git commit <paths>` hands the hook a temporary index (GIT_INDEX_FILE), and that index is what gets committed."""
    env = strip_git_env()
    index = os.environ.get("GIT_INDEX_FILE")
    if index:
        env["GIT_INDEX_FILE"] = str(Path(index).resolve())
    return env


def _git(root: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=_git_env(), input=stdin)


def _files(base: Path, entries: list[str]) -> set[str]:
    """The files under ``entries`` (files, or folders ending in /) that exist below ``base``, as repository paths."""
    found = set()
    for e in entries:
        target = base / e
        if e.endswith("/"):
            if target.is_dir():
                found |= {_rel(base, f) for f in target.rglob("*") if f.is_file()}
        elif target.is_file():
            found.add(e)
    return found


def _stage_from(root: Path, snap: Path, g: Generator) -> tuple[list[str], str | None]:
    """Stage the outputs ``g`` rendered in the snapshot: a changed or new file goes into the index as a blob, a file
    the generator no longer writes leaves it. Returns (the changed paths, an error or None)."""
    listed = _git(root, "ls-files", "-s", "--", *g.outputs)
    if listed.returncode:
        return [], listed.stderr.strip()
    staged = {}
    for line in listed.stdout.splitlines():
        meta, path = line.split("\t", 1)
        mode, sha, _stage = meta.split()
        staged[path] = (mode, sha)
    rendered = _files(snap, g.outputs)
    new = sorted(rendered - set(staged))
    if new:   # an ignored file the generator happens to write (a cache) is not an output to commit
        rendered -= set(_git(root, "check-ignore", "--no-index", "--stdin", stdin="\n".join(new) + "\n").stdout.split())
    changed = []
    for path in sorted(rendered):
        blob = _git(root, "hash-object", "-w", f"--path={path}", "--", str(snap / path))
        if blob.returncode:
            return changed, blob.stderr.strip()
        mode, sha = staged.get(path, ("100644", ""))
        if sha == blob.stdout.strip():
            continue
        r = _git(root, "update-index", "--add", "--cacheinfo", f"{mode},{blob.stdout.strip()},{path}")
        if r.returncode:
            return changed, r.stderr.strip()
        changed.append(path)
    for path in sorted(set(staged) - rendered):
        r = _git(root, "update-index", "--force-remove", "--", path)
        if r.returncode:
            return changed, r.stderr.strip()
        changed.append(path)
    return changed, None


PARTIAL_RECORD = "regen-partial-commit"   # T-2601: in the checkout's git dir, read by --post-commit


def _git_path(root: Path, name: str) -> Path:
    """A file in this checkout's own git dir (a worktree has its own), never redirected by GIT_INDEX_FILE."""
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--git-path", name], capture_output=True, text=True,
                       env=strip_git_env())
    path = Path(r.stdout.strip())
    return path if path.is_absolute() else root / path


def _index_entry(root: Path, path: str, env: dict) -> str:
    """`<mode> <blob>` of ``path`` in the index ``env`` names, '-' when that index has no such entry."""
    r = subprocess.run(["git", "-C", str(root), "ls-files", "-s", "--", path], capture_output=True, text=True, env=env)
    lines = r.stdout.strip().splitlines()
    return " ".join(lines[0].split("\t", 1)[0].split()[:2]) if lines else "-"


def _record_partial(root: Path, paths: list[str]) -> None:
    """T-2601 (1 Nov: two merges blocked by `MM docs/CURRENT_STATE.md`): `git commit <paths>` commits a temporary index
    (GIT_INDEX_FILE = .git/next-index-*.lock) and writes the real index from HEAD + the named paths only, before this
    hook runs. An output this hook staged lands in the commit but not in the real index, so the tree reads MM after the
    commit. Record each such output with what the commit holds and what the real index holds now; --post-commit (after
    git wrote the real index) moves the entry, only when neither changed in between. An output the user staged by hand
    (real index != HEAD) is not recorded: it stays staged as they left it."""
    index = os.environ.get("GIT_INDEX_FILE")
    if not index or not paths or Path(index).resolve() == _git_path(root, "index").resolve():
        return
    real_env = strip_git_env()
    rows = []
    for p in paths:
        before = _index_entry(root, p, real_env)
        if before == _head_entry(root, p, real_env):
            rows.append(f"{p}\t{_index_entry(root, p, _git_env())}\t{before}")
    if rows:
        _git_path(root, PARTIAL_RECORD).write_text("\n".join(rows) + "\n", encoding="utf-8")


def _head_entry(root: Path, path: str, env: dict) -> str:
    """`<mode> <blob>` of ``path`` in HEAD, '-' when HEAD has no such file."""
    tree = subprocess.run(["git", "-C", str(root), "ls-tree", "HEAD", "--", path], capture_output=True, text=True,
                          env=env).stdout.strip()
    meta = tree.split("\t", 1)[0].split() if tree else []
    return f"{meta[0]} {meta[2]}" if meta else "-"


def run_post_commit(root: Path) -> int:
    """The post-commit half of T-2601: for each recorded output, when HEAD holds what the hook staged and the real index
    still holds what it held before the commit (nobody staged it since), the real index gets HEAD's entry."""
    record = _git_path(root, PARTIAL_RECORD)
    if not record.is_file():
        return 0
    rows = [r.split("\t") for r in record.read_text(encoding="utf-8").splitlines() if r.strip()]
    record.unlink()
    env = strip_git_env()
    synced = []
    for path, committed, before in rows:
        if _head_entry(root, path, env) != committed or _index_entry(root, path, env) != before:
            continue
        if committed == "-":
            args = ["update-index", "--force-remove", "--", path]
        else:
            mode, blob = committed.split()
            args = ["update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}"]
        if subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env).returncode == 0:
            synced.append(path)
    if synced:
        print(f"regen: post-commit: the index now holds the committed {', '.join(synced)} (T-2601)")
    return 0


def run_staged(root: Path, gens: list[Generator]) -> int:
    """Regenerate from what is STAGED, never from the working tree (T-1734): the index is checked out into a throwaway
    snapshot, each triggered generator runs there and its outputs go straight into the index, so an unstaged edit of a
    source never leaks into a committed output. The working tree's copies are refreshed only for a generator whose
    sources and outputs have no unstaged edits; otherwise the tree keeps the user's work and the hook says so."""
    diff = _git(root, "diff", "--cached", "--name-only", "--no-renames")
    if diff.returncode:
        print(f"regen: cannot list the staged files: {diff.stderr.strip()}", file=sys.stderr)
        return 1
    hits = triggered([p.strip() for p in diff.stdout.splitlines() if p.strip()], gens)
    if not hits:
        return 0
    _git_path(root, PARTIAL_RECORD).unlink(missing_ok=True)   # a commit that stopped after its hook left one behind
    snap = Path(tempfile.mkdtemp(prefix="regen-staged-"))
    staged_outputs: list[str] = []
    try:
        # core.longpaths: the snapshot sits under %TEMP% on Windows, where a few repository files pass 260 characters
        out = _git(root, "-c", "core.longpaths=true", "checkout-index", "--all", "--force", f"--prefix={snap.as_posix()}/")
        if out.returncode:
            print(f"regen: cannot check out the staged files: {out.stderr.strip()}", file=sys.stderr)
            return 1
        bad = 0
        for g, why in hits:
            trigger = f"{', '.join(why[:3])}{' ...' if len(why) > 3 else ''} staged"
            if _run(snap, g, g.check).returncode == 0:
                if not (g.always and why == [EVERY_COMMIT]):   # an every-commit check that changed nothing stays quiet
                    print(f"regen: {g.name}: up to date ({trigger})")
                continue
            tree_clean = (_git(root, "diff", "--quiet", "--", *g.sources, *g.outputs).returncode == 0
                          and not _git(root, "ls-files", "--others", "--exclude-standard", "--", *g.outputs).stdout.strip())
            r = _run(snap, g, g.write)
            if r.returncode:
                print(f"regen: {g.name} FAILED, nothing committed: {(r.stdout + r.stderr).strip()[-1500:]}")
                bad += 1
                continue
            changed, error = _stage_from(root, snap, g)
            if error:
                print(f"regen: {g.name}: staging the outputs failed: {error}")
                bad += 1
                continue
            staged_outputs += changed
            note = ""
            if tree_clean:
                for path in changed:
                    src, dst = snap / path, root / path
                    if src.is_file():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(src, dst)
                    elif dst.is_file():
                        dst.unlink()
            elif changed:
                note = (" (unstaged edits to its sources or outputs stay in the working tree, whose copies were left as"
                        " they are: run  python scripts/regen.py --all  after the commit)")
            print(f"regen: {g.name}: {trigger} -> regenerated and staged {', '.join(changed) or '(nothing differed)'}{note}")
        if not bad:
            _record_partial(root, staged_outputs)
        return 1 if bad else 0
    finally:
        shutil.rmtree(snap)


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--post-commit", action="store_true")
    a = ap.parse_args(argv)
    if a.post_commit:
        return run_post_commit(root)
    # T-2589: the checkout's local-data (the live deploy record) for generators that read it, also when the hook renders
    # a staged snapshot in a temporary folder; a worktree or a fresh clone has none, and the generator keeps the last one
    os.environ.setdefault("MM_LOCAL_DATA", str(root / "local-data"))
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
