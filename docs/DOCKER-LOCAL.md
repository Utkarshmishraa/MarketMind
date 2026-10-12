# Windows Docker app

The Windows Docker build (main) is available at `http://localhost:3300`. The WSL development build remains at `http://localhost:3000`; the two builds must use separate host ports so starting Docker cannot silently leave the browser on the older WSL code. Docker publishes only its client on loopback; Athena, Orchestrator, Tracker, and Insight data keep their service ports inside Docker's private network. There is no LAN gateway or phone passcode in this setup. Tailscale identity and tailnet access controls protect remote access; the legacy `/login` passcode page redirects to the app when opened through this Docker setup.

Install and start Docker Desktop for Windows with its WSL 2 backend and Compose v2.17 or later. From PowerShell at the repository root, run:

```powershell
.\deploy\docker\Run-Docker.ps1 up
.\deploy\docker\Run-Docker.ps1 ps
```

Open `http://localhost:3300` for Docker/main and `http://localhost:3000` for WSL/develop. The runner archives only committed `mia/` source and builds the isolated Docker images from that revision. It does not copy ignored local databases, environment files, or build output into the image.

## Remote access

For access away from home, use Tailscale Serve. This publishes the same local app through the owner's tailnet over HTTPS; it does not open a LAN address or make MarketMind public to the whole internet. Install and sign in to Tailscale on the Windows PC and each device that should access MarketMind, then run:

```powershell
tailscale serve --bg http://127.0.0.1:3300
tailscale serve status
```

Open the HTTPS URL printed by `tailscale serve status` on a signed-in tailnet device. The app treats this private Tailscale URL like `localhost`, so Settings, Session and Personal Trades do not fall back to the old phone-only view. Tailscale identity and tailnet policy decide who can reach it; the app does not ask for a second passcode. Keep Tailscale access controls limited to intended devices. Do not use Tailscale Funnel or router port forwarding. To stop remote access while leaving the local app running, run `tailscale serve off`.

## Kite callback and machine role

The Docker Kite callback for this setup is fixed at `http://localhost:3300/kite-callback`. Register that exact address in the Kite developer app when logging in through Docker/main. Use `-MachineRole live` only when this Windows PC should own the Kite session; use `-MachineRole dev` on a development PC. With no role selected, Settings reports “Machine role not set” rather than guessing.

Docker has no broker credentials, production data mounts, order container, automatic order capability, or AI model. The Python APIs are available only to containers on the internal network. The client image contains no Python source. The production build omits source maps, while browser-delivered JavaScript, HTML, and CSS remain inspectable by design.

To stop the local stack while preserving its named development volumes:

```powershell
.\deploy\docker\Run-Docker.ps1 down
```

Stopping the Docker stack does not remove the tailnet Serve rule; run `tailscale serve off` if remote access should stop too. Never use `docker compose down -v` for this project. For the runtime check, confirm all five services are healthy with `Run-Docker.ps1 ps`, open the local URL, and verify that the pages render their expected states.
