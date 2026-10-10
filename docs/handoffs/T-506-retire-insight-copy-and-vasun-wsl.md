# T-506 operator runbook: retire the second Insight copy and the vasun WSL copy (D-34)

Decision: D-34 (user, 9 Oct 2026): retire the second Insight copy and its compare timer; retire vasun's WSL copy
**after a backup**. Code part of the Insight retirement: T-594 (`caae16d`, gate follow-up `6c932068`). This runbook
covers what is left. Run outside the 08:15-15:45 IST freeze. Nothing here touches Kite, the databases or the
`Utkarsh Mishra` account's WSL instance.

## State found on the live laptop (read-only checks, Sat 10 Oct 2026)

| Check | Result |
|---|---|
| `systemctl list-units --all 'mia-insight*'` | only `mia-insight`, `mia-insight-data`, `mia-insight-archive` (.service/.timer). No reference/compare unit loaded. |
| `systemctl list-unit-files 'mia-insight*'` | no `mia-insight-reference` / `mia-insight-compare` unit file |
| `ss -ltn` port 4174 | nothing listening |
| `/etc/systemd/system/` | one leftover backup: `mia-insight-reference.service.bak-20261008221054` (inert: `.bak-*` is not a unit name) |
| `/opt/marketmind/evidence/insight-reference/` | 18 MB; ~40 **untracked** `compare-*` runs (5-9 Oct, some root-owned) written by the retired timer; they keep the deployed checkout dirty |
| `/opt/marketmind/mia/insight-reference/` | 1.4 MB, tracked in git (README says retired). Left in place; removing it from the repo is a separate decision. |
| `owner.json` | owner `Utkarsh Mishra` since 7 Oct 23:16 (hand-over from vasun, T-384) |
| Scheduled tasks running as vasun | none MarketMind/WSL related (3 Windows "SoftLanding" tasks only) |
| vasun's WSL disk | **UNKNOWN**: `C:\Users\vasun\AppData\Local` is not readable from the owner account without admin rights |

## Part A: second Insight copy (lead, WSL, any non-freeze time)

1. Units: already removed on this machine. On any other machine, **Update MarketMind** (or `install-suite.sh` /
   `bootstrap-wsl.sh`) removes them idempotently and logs `Retired Insight comparison units removed (D-34): ...` or
   `already absent`. The list of retired units is `deploy/retired-units.txt`; `tests/ops/test_t506_retired_units.py`
   fails if any installer, updater or deploy file installs, enables or starts one again.
2. Archive the leftover evidence (copy -> sha256 manifest -> verify against the originals -> only then clear the
   old place; tracked files are never touched):
   ```bash
   sudo bash /opt/marketmind/scripts/archive-retired-insight.sh           # dry run: lists the items
   sudo bash /opt/marketmind/scripts/archive-retired-insight.sh --apply   # ARCHIVE: OK (N item(s), M file(s) verified by sha256) -> <dir>
   sudo bash /opt/marketmind/scripts/archive-retired-insight.sh --apply   # again: ARCHIVE: NOTHING TO DO
   ```
   Archive: `/var/lib/marketmind/retired/insight-reference/<time>/` (`evidence/`, `systemd/`, `MANIFEST.sha256`,
   `README.txt` with the restore command). It is included in nothing automatic; keep it until the user says
   otherwise.
3. Verify: `cd <archive dir> && sudo sha256sum -c MANIFEST.sha256` (all OK);
   `git -C /opt/marketmind status --short -- evidence/insight-reference` (empty);
   `systemctl list-unit-files 'mia-insight*'` (no reference/compare).

## Part B: vasun account's WSL copy (the user runs the destructive step)

Why: WSL distros are per Windows account (learn.microsoft.com/windows/wsl/setup/environment, checked 6 Oct 2026).
vasun's Ubuntu-22.04 holds the pre-7-Oct databases and, if ever started, could start a second stack and a second
Kite session. The current owner's instance is not affected by anything below.

1. **Check (read-only), from the owner account:**
   `powershell -NoProfile -ExecutionPolicy Bypass -File C:\DONOTDELETE\MarketMind\scripts\Test-VasunWslCopy.ps1`
   Expected today: `VASUN-WSL: UNKNOWN` (profile not readable) with owner.json and scheduled tasks `[OK]`.
2. **Sign in as vasun** (Switch user, do NOT sign the owner out: that stops the live stack). Run the same check there:
   it reads vasun's WSL registry and disk. `NOT CLEAN` lists the distro and its `ext4.vhdx` size.
3. **Backup first** (as vasun, in PowerShell; needs free space about the size of the vhdx shown in step 2):
   ```powershell
   wsl --list --verbose                       # Ubuntu-22.04 should be Stopped; if Running: wsl --terminate Ubuntu-22.04
   New-Item -ItemType Directory -Force D:\Backups\MarketMind | Out-Null
   wsl --export Ubuntu-22.04 D:\Backups\MarketMind\vasun-ubuntu-2204-20261010.tar
   Get-Item D:\Backups\MarketMind\vasun-ubuntu-2204-20261010.tar | Select Length   # non-zero, close to the vhdx size
   Get-FileHash D:\Backups\MarketMind\vasun-ubuntu-2204-20261010.tar -Algorithm SHA256 | Format-List > D:\Backups\MarketMind\vasun-ubuntu-2204-20261010.sha256.txt
   ```
   (`wsl --export` is documented at learn.microsoft.com/windows/wsl/basic-commands.) Keep the tar at least until the
   user confirms nothing in it is needed; it can be re-imported with `wsl --import` under any account.
4. **Remove** (as vasun, only after step 3 succeeded): `wsl --unregister Ubuntu-22.04`. This deletes vasun's copy of
   the distro and its disk; the export tar is the backup. It does not affect the owner account's Ubuntu-22.04.
   Also delete any leftover MarketMind desktop icons in vasun's Desktop (they would fail anyway).
5. **Confirm:** run the check as vasun and from the owner account: both should end `VASUN-WSL: CLEAN`
   (the owner-account run may still say UNKNOWN for the disk; the vasun run is authoritative). Paste both last lines
   into the T-506 board row.

Rollback for Part B: `wsl --import Ubuntu-22.04 <folder> D:\Backups\MarketMind\vasun-ubuntu-2204-20261010.tar` as vasun.
Never start the stack in that instance while the owner account's stack runs (one Kite session per API key).
