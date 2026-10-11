# Local Windows Docker test

This is an isolated local test stack for Docker Desktop on Windows. It uses only committed source from the current checkout, empty named development volumes, and a Docker-internal network with outbound access disabled. It has no broker credentials, production data mounts, order container, automatic order capability, AI model, or host-published API port. Since there are no replay fixtures wired into these APIs yet, data-dependent panels can show their empty or unavailable state; the first check is that the shell and API processes load safely.

Install and start [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with its WSL 2 backend and Compose v2.17 or later (the inline Dockerfiles require it; see the [Compose build reference](https://docs.docker.com/reference/compose-file/build/)). Then open PowerShell at the repository root and run:

```powershell
.\deploy\docker\Run-Docker.ps1 up
.\deploy\docker\Run-Docker.ps1 ps
```

The test UI is at `http://127.0.0.1:3300`, which avoids colliding with the existing local app on port 3000. Use `-Port 3000` only when that port is free. Only the web client is published, bound to `127.0.0.1`; API ports remain private; APIs remain reachable only by service DNS inside Compose. Compose starts Athena, Orchestrator, Tracker, and Insight data with no token environment or secret-file mounts. Outbound runtime traffic is disabled by the internal network, and Athena/Orchestrator mutating routes require an unset token and therefore fail closed.

The PowerShell wrapper archives only tracked `mia/` source at the current commit. It does not copy ignored working files such as local environment files, databases, or `.next` output into an image. Commit the intended source before running it. Docker image builds need internet access for base images and package registries; the running containers have no external network route.

To stop the test stack while retaining its disposable development volumes:

```powershell
.\deploy\docker\Run-Docker.ps1 down
```

The volumes are separate from the current WSL/live installation. Never use `docker compose down -v` for this project. For the first runtime check, confirm all five services are `healthy` with `Run-Docker.ps1 ps`, open the UI at port 3300, and verify that the main pages render their empty/offline states. Docker Desktop was not available in the Codex session, so those container and browser checks are still pending.
