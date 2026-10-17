# T-841: SQLite on the Windows bind mount under WSL2 load

Date: Saturday 17 Oct 2026, 16:38-16:50 IST (market closed). Machine: utkarsh-1 (live machine, 16 vCPU in the Docker VM).
Author: Claude (experiment on copies only; no live database, compose file or container was changed or restarted).

## Question

T-793 (two Orchestrator hangs, 15 and 16 Oct) had a working hypothesis that the SQLite stores, which live on
`D:\MarketMind\local-data\docker\<service>-state` bind-mounted into Linux containers, stall under WSL2 load because
WAL needs shared memory (`-shm`) and POSIX locks that are unreliable on that mount (sqlite.org/wal.html: WAL does not
work over a network filesystem). T-793 was later closed with a different root cause (a self-deadlock in the lapse
sweep). This ticket tests the storage hypothesis with numbers.

## What was run

- Copy: `orchestrator.sqlite3` (40 MB) copied with the SQLite online backup API from a throwaway container that mounted
  `orchestrator-state` read-only (the same pattern as the nightly snapshot). The live file was only read.
- Targets: (a) `D:\MarketMind\local-data\docker\t841-scratch` (same bind path type: `9p aname=drvfs cache=0x5`);
  (b) Docker named volume `t841-vol` (ext4 inside the Docker VM); (c) the same D: path from the Ubuntu-22.04 distro
  (`/mnt/d`, drvfs 9p); (d) `/dev/shm` in Ubuntu-22.04.
- Load (one run = 20 s): 4 writer processes (`BEGIN IMMEDIATE`, insert a 800-byte row, update one counter row,
  `COMMIT`, 5 ms pause) + 4 reader processes (range read + counter read, 2 ms pause) + 1 checkpointer
  (`wal_checkpoint(PASSIVE)` every 2 s, `TRUNCATE` at the end). Settings as `market_observability/sqlite_pool.py`:
  WAL, `synchronous=NORMAL`, `busy_timeout=30000`, `journal_size_limit=64 MiB`. Image `marketmind-local/python-api:dev`,
  `docker run --rm --network none`.
- "Load" variant: a parallel container with 6 CPU burners and a loop writing 256 MiB with fsync to the D: bind
  (stand-in for a gate/image build sharing the WSL2 VM).
- Correctness checks: lost updates (committed writes vs counter), `PRAGMA integrity_check`, a held write lock probed
  from a second process, a second container, the WSL distro and Windows; raw `fcntl` lock probes; two containers
  writing one file at once; a container and a WSL-distro process writing one file at once.

Harness (not committed; scratchpad): `t841_load.py`, `t841_lock.py`, `t841_docker.sh`, `t841_locks.sh`, `t841_wsl.sh`.

## Numbers

Write and read latency include the busy wait. 0 busy/locked errors, 0 lost updates and integrity `ok` in every row.

| Run | Writes/s | Write p50 / p95 / p99 / max (ms) | Read p50 / p95 / p99 / max (ms) | Passive checkpoint max (ms) |
|---|---|---|---|---|
| Container, D: bind, idle | 174 | 8.2 / 45 / 212 / 1865 | 10.6 / 20.7 / 27.8 / 56 | 6 |
| Container, named volume, idle | 763 | 0.04 / 0.15 / 2.8 / 87 | 0.11 / 0.17 / 0.34 / 1.0 | 116 |
| Container, D: bind, + CPU/IO load | 124 | 12.3 / 88 / 351 / 1579 | 17.1 / 28.7 / 33.5 / 61 | 85 |
| Container, named volume, + CPU/IO load | 751 | 0.06 / 1.0 / 3.6 / 84 | 0.14 / 0.30 / 0.39 / 2.2 | 124 |
| Two containers on one file, D: bind (per container, 2W+2R, 15 s) | ~90 each | 7.5 / 45 / 238 / 1373 | 9.6 / 21 / 42 / 76 | 241 |
| Two containers on one file, named volume | ~360 each | 0.04 / 0.10 / 2.7 / 23 | 0.10 / 0.15 / 0.30 / 0.8 | 16 |
| WSL distro, `/mnt/d` (drvfs) | 205 | 7.6 / 31 / 141 / 1143 | 9.7 / 16.6 / 22.0 / 42 | 4 |
| WSL distro, `/dev/shm` | 781 | 0.04 / 0.07 / 0.19 / 1.4 | 0.12 / 0.20 / 0.36 / 1.3 | 0.7 |

Lock and `-shm` behaviour:

| Probe while a container holds the write lock | D: bind | Named volume |
|---|---|---|
| Second process, same container | LOCKED (correct) | LOCKED |
| Second container | LOCKED (correct) | LOCKED |
| Raw `fcntl` byte lock, other container | DENIED (correct) | DENIED |
| Ubuntu-22.04 distro on `/mnt/d` (SQLite and raw `fcntl`) | **ACQUIRED** (lock not seen) | n/a |
| Windows Python on `D:\` | **ACQUIRED** (lock not seen) | n/a |

`/proc/locks` in the holder shows the normal WAL locks (write lock byte 120, read marks 123/128, the main-file
shared lock). The `-shm` file is created (32 KiB) and stays coherent between processes and containers in the Docker VM:
two containers committed 2,805 writes into one file on the bind with counter = rows = 2,805 and integrity `ok`.

Container + WSL-distro writers on one copy (2 writers each, 12 s, D: path): **the copy was corrupted.** The WSL side got
25 "database disk image is malformed", 11 "file is not a database" and 1 "disk I/O error"; afterwards counter 2,535 vs
2,372 rows and `integrity_check` reports "Rowid out of order" on many tree pages.

## Findings

1. **The hang hypothesis is rejected.** No run on the bind mount produced a busy timeout, a "database is locked", a
   lost update or a lock left held, idle or under CPU/IO load, with one or two containers. The longest write wait was
   1.9 s against a 30 s busy timeout. This agrees with the T-793 root cause (a same-thread self-deadlock in the lapse
   sweep), which needs no storage fault.
2. **The bind mount is 100-200x slower per transaction.** Write p50 8-12 ms vs 0.04-0.06 ms, p99 140-350 ms vs 3 ms,
   and isolated 1.1-1.9 s commits; reads 10-17 ms vs 0.1 ms. Throughput is 4-6x lower. Every commit and every page
   read is a 9p round trip to Windows (fsync included). Load makes it worse (p99 212 -> 351 ms). This does not stall,
   but it stretches every write-lock hold, so with many writers (Orchestrator + scheduler) queues form much sooner,
   and it is a likely contributor to slow cold reads (T-866).
3. **Locks are only correct inside the Docker VM.** Every container sees the others' locks because they share one
   9p mount in one kernel. A process in the WSL distro (`/mnt/d`) or on Windows does **not** see them and can take
   the write lock at the same time; concurrent writing from both sides corrupted a copy within 12 s. Any host-side tool
   that opens a live database under `local-data` while containers run (even a reader: a Windows connection that is the
   "last" one from its own view checkpoints and may delete the `-wal`) is a corruption risk. The existing safeguards
   are right: `Backup-MarketMindData.ps1` stops the containers before robocopy, and the nightly snapshot
   (`Run-Docker.ps1 -Action snapshot`) runs inside the Docker VM. The old systemd-era host scripts
   (`scripts/session_bundle.py`, `session_transfer.py`, `runtime_state.py`, `mode=ro` but without `immutable`) must never
   be pointed at `local-data` while the stack runs.

## Recommendation (for the lead and the owner; not done here)

Move the live SQLite stores from the D: bind to Docker named volumes. Expected gain: 100x lower commit latency, write
locks held for microseconds instead of milliseconds, and no way for a Windows or WSL process to open a live file by
accident. Journal settings alone cannot fix it (`synchronous=OFF` would trade durability for part of the latency and is
not recommended; `locking_mode=EXCLUSIVE` breaks the scheduler sharing the Orchestrator database).

Migration (follow-up ticket, off-hours, owner approval):
- One named volume per `*-state` directory that holds SQLite files (orchestrator, tracker, athena, insight-data,
  signal-engine/scheduler, aiad). Plain files (settings snapshots, tokens, limiter, candle caches) can stay on the bind.
- Move: stop the stack, copy each database with the SQLite backup API (or `data_backup.snapshot`) into its volume,
  `integrity_check` on both sides, start, verify; keep the D: copy read-only as the rollback for a week.
- Ownership: the containers run as 10001:10001; the volume needs that owner (one-off `chown` in the copy step).

Backup implications:
- `Run-Docker.ps1 -Action snapshot` mounts `MARKETMIND_DATA_ROOT` as `/data`; it must also mount the named volumes
  (or `data_backup.snapshot` must take a list of sources) so the nightly snapshot still covers the databases. The
  snapshot output stays on D: (`local-data\snapshots`), which is correct: it is a finished, closed copy.
- `Backup-MarketMindData.ps1` (robocopy of `local-data`) will no longer see the live databases; it then backs up the
  nightly snapshots, which is the consistent copy anyway. Its manifest and the restore drill need that stated.
- `disk_guard` / watchdog disk checks should add the Docker VM disk (`docker system df -v`), since the volumes live in
  the Docker Desktop VHDX on C: by default unless the Docker data root is moved to D:.
- Restore = copy a snapshot into the volume with the stack stopped (a small script; the drill should exercise it).

If the move is declined: keep the bind, but (a) never open a live database from Windows or the WSL distro while the
stack runs (only through `docker exec` or a throwaway container), and (b) keep write transactions short, as they cost
~10 ms each on this mount.
