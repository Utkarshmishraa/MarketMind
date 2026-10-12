# Windows Docker app

MarketMind has one browser entry point on this PC: `http://localhost:3000`. The Docker client binds only to loopback on that fixed port. Athena, Orchestrator, Tracker, and Insight data keep their required service ports inside Docker's private network; none are published on Windows. There is no LAN address, extra gateway, alternate port, or phone passcode in this setup.

Install and start Docker Desktop for Windows with its WSL 2 backend and Compose v2.17 or later. From PowerShell at the repository root, run:

```powershell
.\deploy\docker\Run-Docker.ps1 up
.\deploy\docker\Run-Docker.ps1 ps
```

Open `http://localhost:3000`. If another app already owns port 3000, stop that app before starting this stack; do not choose a second MarketMind port. The runner archives only committed `mia/` source and builds the isolated Docker images from that revision. It does not copy ignored local databases, environment files, or build output into the image.

## Remote access

For access away from home, use Tailscale Serve. This publishes the same local app through the owner's tailnet over HTTPS; it does not open a LAN address or make MarketMind public to the whole internet. Install and sign in to Tailscale on the Windows PC and each device that should access MarketMind, then run:

```powershell
tailscale serve --bg http://127.0.0.1:3000
tailscale serve status
```

Open the HTTPS URL printed by `tailscale serve status` on a signed-in tailnet device. Keep Tailscale access controls limited to the intended owner devices. Do not use Tailscale Funnel or router port forwarding. To stop remote access while leaving the local app running, run `tailscale serve off`.

## Kite callback and machine role

The Kite callback for this setup is fixed at `http://localhost:3000/kite-callback`. Register that exact address in the Kite developer app. Use `-MachineRole live` only when this Windows PC should own the Kite session; use `-MachineRole dev` on a development PC. With no role selected, Settings reports “Machine role not set” rather than guessing.

Docker has no broker credentials, production data mounts, order container, automatic order capability, or AI model. The Python APIs are available only to containers on the internal network. The client image contains no Python source. The production build omits source maps, while browser-delivered JavaScript, HTML, and CSS remain inspectable by design.

To stop the local stack while preserving its named development volumes:

```powershell
.\deploy\docker\Run-Docker.ps1 down
```

Stopping the Docker stack does not remove the tailnet Serve rule; run `tailscale serve off` if remote access should stop too. Never use `docker compose down -v` for this project. For the runtime check, confirm all five services are healthy with `Run-Docker.ps1 ps`, open the local URL, and verify that the pages render their expected states.
