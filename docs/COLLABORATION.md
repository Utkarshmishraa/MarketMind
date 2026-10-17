# Claude Code and Codex collaboration

## Current branch policy — owner decision, 12 Oct 2026

Only two shared Git branches are maintained: `main` and `develop`. A working tree
is the local files in a checkout; it is not a third branch. Codex and Claude work
sequentially in the same clean checkout of `develop`, coordinate before touching
the same files, and commit each verified unit directly to `develop` with explicit
paths. Do not create per-agent, per-ticket, release, backup, or testing branches.

`develop` is the integration and local verification branch. Once its accumulated
changes pass the complete release checks, open one pull request with `develop` as
the head and `main` as the base. Use a merge commit so `develop` can fast-forward
to `main` after the owner merges. The owner reviews and merges; MarketMind Update
fetches and deploys only `origin/main`. After merge, remove only temporary remote
branches whose PR is merged and whose commits are confirmed reachable from
`main` or `develop`; keep `main` and `develop`.

The worktree coordinator (`scripts/collaboration.py`: `init`, `claim`, `start`, `integrate`, `freeze`, `publish`,
`import-board`, `export`) is retired: it created per-task and release branches, and its task store was never used.
Its design is in this file's git history (before T-908). Existing worktrees and refs are preserved until each one's
commits and uncommitted files have been audited and either integrated or explicitly parked.

## How to change the board (T-908, owner 17 Oct 2026: "db should be the single source of truth")

The work record is one task database. `docs/BOARD.md` is a generated, read-only view of it; never edit it by hand.

- **The database:** `.collaboration/tasks.sqlite3` (git-ignored; SQLite, WAL + busy_timeout through
  `market_observability.sqlite_pool`). It holds every ticket (T-), requirement (R-) and decision (D-) row with its
  fields (title, owner, reviewer, status, details), the board's headings, prose lines and their order, and the
  status-block stamp. Schema version 1 (`board_meta.schema_version`).
- **Its committed form:** `docs/board.json`, the canonical, lossless dump of the database, one board element per
  line, so a ticket change is a one-line diff. Every write updates the database, `docs/board.json` and
  `docs/BOARD.md` in one transaction. On any machine (or after `git pull`, checkout or merge) the database rebuilds
  itself from `docs/board.json` when that file differs from what it last wrote. The database and its dump are
  one source in two encodings, never two records: neither is edited by hand.
- **The guard:** `tests/ops/test_t908_board_from_db.py` runs in the release gate. The gate's archive has no
  database, so it checks the committed dump: `docs/BOARD.md` must equal the rendering of `docs/board.json` byte for
  byte, the dump must be canonical and load into SQLite and dump back unchanged, and the status block must be
  generated (counts come from the rows, using the Development page's own state rule). `python scripts/tasks.py
  export --check` runs the same check locally.

Commands (repository root; Windows `py -3` or the WSL venv Python):

```text
python scripts/tasks.py list                     open tickets (--all, --owner Codex, --state "in review", --kind R)
python scripts/tasks.py show T-908
python scripts/tasks.py add --title "Short title" --owner Codex --details "Files, acceptance." --test "pytest -q tests/x.py"
                                                 next free id (board, mentions and docs/board-archive); placed after
                                                 the highest row of its kind, or --after T-123; --kind R|D, --reviewer
python scripts/tasks.py update T-908 --status "IN REVIEW; built 17 Oct" --sha 1a2b3c4d --note "Root cause: ..."
                                                 also --owner, --reviewer, --title, --details (replace)
python scripts/tasks.py export                   regenerate both files from the database (--check: exit 1 if stale)
```

Commit `docs/board.json` and `docs/BOARD.md` together with the change they record. Cells are one line; a `|` is
escaped automatically. A write refuses to run when `docs/BOARD.md` was edited by hand (nothing is lost): adopt the
edit with `python scripts/tasks.py import --force` (a lossless re-import of the Markdown) and then
`export` (regenerates the status block), or regenerate over it
with `export --discard-hand-edits`. A git conflict is resolved in `docs/board.json` (one line per row), then
`python scripts/tasks.py export --discard-hand-edits` regenerates `docs/BOARD.md`. Concurrent writers are
serialized by the database's write lock.
