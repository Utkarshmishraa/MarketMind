# Storage budget and recovery targets (T-810, master prompt Parts 5.2, 5.4, 5.5)

Measured on this PC (utkarsh-1, Docker data root `D:\MarketMind\local-data\docker`), 15 Oct 2026. Every number below
is a measurement or is marked as pending; nothing is assumed.

## Storage

| Fact | Value | How it was measured |
|---|---|---|
| Data root size | ~1.15 GB (replay-data 904 MB, orchestrator-state 144 MB, insight-data-state 46 MB, server-state 29 MB, rest < 12 MB each) | `du`, 15 Oct ~17:45 IST |
| Free space on D: | 237 GB | watchdog, 15 Oct 17:25 IST |
| replay-data growth on a live day | 525 MB -> 904 MB (+379 MB) between 09:00 and 17:45 IST on 15 Oct | `du` before and after (includes the nightly minute-history fetch) |
| Daily growth per folder | **pending: measured from 16 Oct** | the watchdog records one size sample per IST day (`watchdog/sizes.jsonl`) |

**Seven-day buffer (5.2).** The budget is `7 days x largest observed daily growth x 1.5`. The watchdog computes it
from its own samples (`storage_budget`) and warns when free space is below it; with fewer than two samples it says
UNKNOWN. On 15 Oct's single-day figure (+379 MB) the buffer would be ~4 GB against 237 GB free, so storage is not the
constraint on this PC; the Oracle Always Free VM (200 GB total, ADR-C2) must be re-measured there.

**Protection (5.4).** Disk guard thresholds `DISK_WARN_GB=20`, `DISK_FAIL_GB=10` (`deploy/ops.conf`), checked every
2 minutes by the Docker watchdog (T-765). Nothing is deleted automatically (owner, 15 Oct: older history is removed by
hand when D: fills). Snapshots and the external-disk copy are copy-only.

## Recovery targets (5.5)

| Measure | Measured | Target | How |
|---|---|---|---|
| Consistent snapshot of the whole data root, services running | 699 s for 604 files / 10 databases / 739 MB | — | `Run-Docker.ps1 -Action snapshot` (T-764) |
| Restore drill (copy back + integrity + row counts + SHA-256) | 52 s | — | same, drill step |
| **RTO** (all services back on the restored data) | restore 52 s + `Run-Docker.ps1 -Action up` (~3-5 min on this PC) | **15 min** | restore the snapshot folder into the data root, then `up` |
| **RPO** (data lost in a disk loss) | last snapshot | **24 h** | nightly task 'MarketMind nightly snapshot' at 22:00 IST (T-814, owner approval 15 Oct): snapshot + restore drill, results in `local-data\snapshots\nightly.jsonl` |
| Live ticks lost while a service is down | not recoverable from history | — | historical candles refill bars (DF-3); missed ticks are not reconstructed (master prompt 5.5) |

## Pending
- Daily growth from the watchdog's samples (from 16 Oct); update this file after one week of samples.
- Nightly snapshots add ~1.5 GB per night on D: (measured 15 Oct: 12,735 files; about 45 GB a month) (the snapshot step only copies; after a verified snapshot (COMPLETE + DRILL_OK) the retention step Snapshot-Retention.ps1 keeps one copy, T-907). They sit outside the data root, so the watchdog's size samples do not count them; its free-space check on D: does.
- Re-measure on the cloud VM before the move.
