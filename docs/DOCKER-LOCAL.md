# Windows Docker app

The Windows Docker build (main) is available at `http://127.0.0.1:4000`; the WSL/systemd runtime is retired and deleted. Docker publishes only the web app on loopback (every screen, the AI tab included, is in it; T-1225 retired the 3100 AI page). Every service has one role name, used for the compose service, its image `marketmind/<role>:<tag>`, its container `marketmind-prod-<role>` and its address on Docker's private network (T-1201): `web`, `server` (:8000), `decisions` (:8001), `trades` (:8002), `market-data` (:8004), `live-signals` (:8005), `jobs` and `ai` (:8766). Tailscale Serve is the only remote entry point and the tailnet identity and access policy control who can reach the app. Data ownership, migration inventory and the collector cutover plan are documented in [the Windows data and market streaming plan](architecture/windows-market-data.md).

Install and start Docker Desktop for Windows with its WSL 2 backend and Compose v2.17 or later. From PowerShell at the repository root, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\docker\Run-Docker.ps1 -Action up -MachineRole live
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\docker\Run-Docker.ps1 -Action ps
```

Open `http://127.0.0.1:4000`. The runner archives only committed `mia/` source and builds the isolated Docker images from that revision. It does not copy ignored local databases, environment files, or build output into the image. Persistent Docker state is bind-mounted from `C:\DONOTDELETE\MarketMind\local-data\docker`; the folder is Git-ignored, so container recreation does not erase it and it is not part of the image.

## Remote access

For access away from home, use Tailscale Serve. This publishes the same local app through the owner's tailnet over HTTPS; it does not open a LAN address or make MarketMind public to the whole internet. Install and sign in to Tailscale on the Windows PC and each device that should access MarketMind, then run:

```powershell
tailscale serve --bg http://127.0.0.1:4000
tailscale serve status
```

Open the HTTPS URL printed by `tailscale serve status` on a signed-in tailnet device. Tailscale authenticates the private remote connection; once connected, the owner receives the same full app view as on localhost. The app has no phone passcode or Wi-Fi read-only gateway. Keep Tailscale access controls limited to intended devices. Do not use Tailscale Funnel or router port forwarding. To stop remote access while leaving the local app running, run `tailscale serve off`.

## Kite callback and machine role

The Kite callback is set per host and kept outside Git (T-760): it is this machine's tailnet HTTPS name followed by `/kite-callback`, as printed by `tailscale serve status`. Save it once with `Run-Docker.ps1 -Action up -KiteRedirectUrl https://<tailnet name>/kite-callback` (Windows) or `run-docker.sh kite-redirect https://<tailnet name>/kite-callback` (Linux); later runs reuse it. Register the exact same address in the Kite developer app. A localhost callback sends remote browsers to their own device, so use it only for logins on the host itself. When no callback is saved, Settings shows NOT CONFIGURED. Use `-MachineRole live` only when this Windows PC should own the Kite session; use `-MachineRole dev` on a development PC. With no role selected, Settings reports “Machine role not set” rather than guessing.

The owner-managed Kite key/session is kept server-side in the ignored local data folder; it is never injected into the client bundle. The stack has no order container or automatic order capability, and the AI service (`ai`) starts only on demand (`scripts/mm.ps1 ai on`). The Python APIs and the Kite WebSocket service (`live-signals`) are available only to containers on the internal network. It persists its tick spool under the host-mounted replay data directory, and its port is not published. The web image contains no Python source. The production build omits source maps, while browser-delivered JavaScript, HTML, and CSS remain inspectable by design.

To stop the local stack while preserving its host data:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\docker\Run-Docker.ps1 -Action down
```

Stopping the Docker stack does not remove the tailnet Serve rule; run `tailscale serve off` if remote access should stop too. The old named volumes are not used by the Windows stack after this storage change. Do not delete them until their contents have been migrated and verified. For the runtime check, confirm all seven default services are healthy with `Run-Docker.ps1 ps`, open the local URL, and verify that the pages render their expected states.

## Linux host (cloud VM, T-759)

On a Linux host (the planned Oracle Ampere A1 VM, arm64) use `deploy/docker/run-docker.sh` instead of `Run-Docker.ps1`.
State lives under `MARKETMIND_HOME` (default `/srv/marketmind`): `data/` (the bind mounts), `contexts/<sha>/`
(committed source used for each build) and `deploy/current` + `deploy/previous` (deployed commits).

```bash
sudo deploy/docker/run-docker.sh prepare
deploy/docker/run-docker.sh kite-redirect https://<vm tailnet name>/kite-callback
deploy/docker/run-docker.sh up --role live
deploy/docker/run-docker.sh rollback
```

`prepare` creates each data directory owned by the container user (10001 for the Python services, 1000 for the
web app) with mode 0750; without it Docker would create root-owned directories that the services cannot write.
`up` refuses to start while a directory is missing or has the wrong owner. Images are tagged with the commit, so
`rollback` restarts the previous deployment's images without rebuilding (T-1201: not across the service rename, whose
images had other names; the first `up` after the rename removes the containers with the old service names, data stays). Nothing deletes volumes or images; prune old
image tags by hand when disk space needs it. Remote access stays Tailscale Serve to `http://127.0.0.1:4000`.

## Backup to an external disk (T-769)

The machine already makes verified copies: the 04:30 nightly snapshot (`local-data\snapshots`, checked by a restore
drill) and the 16:10 after-close copy of the data volumes (`local-data\volume-backup`). Attach the external disk, then
double-click `Backup-MarketMind-Data.cmd` (or run `Backup-MarketMind-Data.cmd F:\MarketMind-Backups`; default
`E:\MarketMind-Backups`). It runs `deploy\docker\Copy-BackupToDrive.ps1`, which copies the newest of those to
`<target>\<PC>-<kind>-<name>\`, checks every file's SHA-256 against its manifest there and keeps the newest 2 copies
it wrote (`-Keep`). Nothing is stopped, so it may run any time. The Kite key, secret and session are never in a
snapshot: enter them again in Settings after a restore. To re-check a copy later:
`powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Verify E:\MarketMind-Backups\<folder>`.

To restore, use the external copy exactly like the copy on D:: `docs/COMMANDS.md`, Data volumes, "Restore one volume
from a copy" (point the `-v` path at the copy's `<key>\data` or `data\<folder>`), then enter the Kite key and secret in
Settings.

