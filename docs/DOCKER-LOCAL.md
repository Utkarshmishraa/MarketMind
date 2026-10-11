# Local Windows Docker test

This is an isolated local test stack for Docker Desktop on Windows. It uses only committed source from the current checkout and empty named development volumes. The Python APIs use an internal backend network. The client is published on loopback for the PC; when LAN access is requested, a separate gateway is published on the selected Wi-Fi address and marks every phone request for the app's existing passcode and read-only checks. The host-ingress bridge disables IP masquerading, preventing Docker from NATing container traffic out to the internet. The stack has no broker credentials, production data mounts, order container, automatic order capability, or AI model. Since there are no replay fixtures wired into these APIs yet, data-dependent panels can show their empty or unavailable state; the first check is that the shell and API processes load safely.

Install and start [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with its WSL 2 backend and Compose v2.17 or later (the inline Dockerfiles require it; see the [Compose build reference](https://docs.docker.com/reference/compose-file/build/)). Then open PowerShell at the repository root and run:

```powershell
.\deploy\docker\Run-Docker.ps1 up
.\deploy\docker\Run-Docker.ps1 ps
```

By default, the test UI is at `http://127.0.0.1:3300`, which avoids colliding with the existing local app on port 3000. Use `-Port 3000` only when that port is free. To reach the UI from a phone on the same Wi-Fi, bind it to this PC's Wi-Fi IPv4 address (find it with `ipconfig`): `./deploy/docker/Run-Docker.ps1 up -BindAddress 192.168.1.14`. The runner asks for a phone-only passcode without echoing it, stores only its salted scrypt hash in the ignored `.docker-secrets` folder with a user-only ACL, and generates a server-side session-signing key. Then open `http://192.168.1.14:3300` on the phone and sign in. The phone path is read-only; Kite credentials, login, account balances and other protected actions are refused by server-side checks. The desktop client remains on loopback, and only the gateway is published on the selected Wi-Fi address. Python APIs have no host ports, the client image contains no Python source, and no Kite key is placed in browser JavaScript or Compose configuration. The production build omits browser source maps, but browser-delivered JavaScript, HTML, and CSS remain inspectable by design. The runner rejects wildcard binding. Windows Firewall may need to allow this port on a Private network. Do not add router port forwarding or expose the test UI to the public internet. The client ingress bridge has NAT disabled. Because the LAN link is plain HTTP, use only a trusted private Wi-Fi network; HTTP cannot protect the phone passcode or session from another device able to monitor that network. Use loopback when that tradeoff is not acceptable.

### Kite login callback

The callback registered in the Kite developer app must exactly match the callback URL shown in MarketMind Settings. The Windows runner defaults it to `http://localhost:<Port>/kite-callback` (port 3300 gives `http://localhost:3300/kite-callback`) and passes it only to the server-side client container. Register that exact callback in the Kite developer app before logging in. If the existing registration must stay at `http://localhost:3000/kite-callback`, run Docker on port 3000 instead, and only if that port is free:

```powershell
.\deploy\docker\Run-Docker.ps1 up -Port 3000
```

The machine role is explicit too. Use `-MachineRole live` only when this Windows machine is the one that should own the Kite session; Kite permits one active session per API key, so logging in elsewhere can end the intended machine's session. Use `-MachineRole dev` for a development PC, where Kite login is disabled. With no role selected, Settings reports “Machine role not set” rather than guessing.

An explicit callback can be supplied with `-KiteRedirectUrl`, but its host port must still reach this Docker client:

```powershell
.\deploy\docker\Run-Docker.ps1 up -Port 3300 -KiteRedirectUrl 'http://localhost:3300/kite-callback'
```

The PowerShell wrapper archives only tracked `mia/` source at the current commit. It does not copy ignored working files such as local environment files, databases, or `.next` output into an image. Commit the intended source before running it. Docker image builds need internet access for base images and package registries; runtime egress is disabled by the internal API network and disabled client-side NAT.

To stop the test stack while retaining its disposable development volumes:

```powershell
.\deploy\docker\Run-Docker.ps1 down
```

The volumes are separate from the current WSL/live installation. Never use `docker compose down -v` for this project. For the first runtime check, confirm all five services are `healthy` with `Run-Docker.ps1 ps`, open the UI at port 3300, and verify that the main pages render their empty/offline states.
