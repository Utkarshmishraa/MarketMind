# T-380 LAN access (phone + other PC at home), read-only, self-verifying (6 Oct 2026)

## Problem
6 Oct morning: Enable Phone Access printed `http://192.168.1.14:3000`, the phone never loaded the passcode page,
and no diagnostics existed. `localhost:3001` answered "host localhost is not an allowed LAN host" (expected: the
gateway accepts only the LAN host), which proves layers a-c worked on that run; the failure was beyond them
(firewall/profile, third-party firewall, VPN, router AP isolation or a DHCP change). Nothing recorded which.

## Path and layers
`device -> <LAN IP>:3000 (netsh portproxy, iphlpsvc) -> firewall rule (Private, TCP 3000, RemoteAddress) ->
<connect>:3001 mia-lan-gateway (WSL) -> 127.0.0.1:3000 Next (login, Host allow-list, T-290 read-only)`

Layers tested after Enable and by Diagnose: (a) unit active, (b) WSL curl 127.0.0.1:3001, (c) Windows -> connect
address :3001, (d) portproxy row + IP Helper, (e) firewall rule enabled, Private profile, adapter Private,
(f) Windows -> `<LAN IP>:3000/login` 200 and `/api/...` 303/401/403. Note: (f) from the PC itself is not filtered
by the inbound firewall, so (e) is checked separately and the verdict names Wi-Fi/AP-isolation/VPN when all pass.

## Decisions
- **Fallback** when (c) fails: connect to the WSL VM address (`hostname -I` first token). The gateway gains an
  optional second listener `MIA_LAN_GATEWAY_BIND` (RFC 1918 only, validated in bash, PowerShell and node), set by
  `web-access.sh enable <lan> --bind <wsl-ip>` in `/etc/mia/lan-gateway.env` (no secrets) via a unit drop-in.
  The address changes on WSL restart. **Lead hook (not done here):** the launcher should re-run `lan-on` silently
  after starting WSL when `/etc/mia/lan-gateway.env` has a non-empty `MIA_LAN_GATEWAY_BIND`.
- **Mirrored networking**: detected from `.wslconfig`; the loopback path is used and the port proxy is kept.
  Skipping the proxy would require the gateway to listen on the LAN address, violating the 127.0.0.1-only rule.
- **Devices**: the gateway cannot see the client IP behind the port proxy, so device control is the firewall
  rule's `RemoteAddress` (LocalSubnet when the list in `%ProgramData%\MarketMind\lan-devices.json` is empty). The
  passcode stays.
- **Read-only**: unchanged T-290 middleware rule; the gateway adds `X-MIA-Access: read-only`. The client chip
  ("Remote: read-only") was **not** added: the header is a response header the browser JS cannot read on the
  navigation itself and AppShell has no cheap hook for it; left for the client owner.
- **Traffic monitor**: per-minute JSON line per path class to stdout (journald = the unit's existing log stream),
  WARNING above `MIA_WEB_RATE_ALERT_PER_MIN` (300), session cap `MIA_WEB_MAX_SESSIONS` (5, counted by truncated
  cookie hash in memory, HTTP 429). No new file logger.
- **Rules**: never 0.0.0.0 / any / public address, never the Public profile; Tailscale proxies untouched
  (listen 100.64.0.0/10 excluded from "own" proxies).

## Tests
`scripts/tests/Test-PhoneAccess.ps1` (candidate selection, device merge, fallback decision, bind rule, verdict),
`tests/ops/test_lan_access.py` (web-access.sh enable/disable/--bind/add/remove in temp dirs via
`MIA_WEB_ACCESS_TEST=1`, static rules, menu, launchers), `core/athena/app/client/tests/lan-gateway.test.js`
(fake-clock counters, threshold, session cap, bind addresses, header).
