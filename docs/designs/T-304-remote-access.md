# T-304 Remote access without a public IP (6 Oct 2026)

User request: "run this on a public IP as of now". Decision: not exposed publicly; private Tailscale mesh instead.

- Cleartext: the login gateway speaks plain HTTP, so on a public IP the passcode and session cookie travel unencrypted and can be sniffed or replayed.
- Brute force: an open port invites constant internet scanning and passcode guessing against a login that fronts a live trading session.
- Kite session: the page can reach the logged-in Kite/Athena data and approvals; a leaked session is a leaked broker session.
- Exposure surface: a router port forward or public bind makes every MIA service and the Windows host reachable by anyone, with no device identity.
- Compliance: broker API terms and SEBI rules treat the API key/session as personal and non-shareable; publishing it to the internet exceeds that personal-use boundary and breaks the "no order execution / Orchestrator approval first" safety posture.
- Alternative: Tailscale (WireGuard, end-to-end encrypted, device-authenticated) with port proxy on the tailnet IP only, firewall limited to 100.64.0.0/10, passcode kept, phone read-only until HTTPS (`tailscale serve`, opt-in `-Https`); no `funnel`.

Files: `scripts/Set-RemoteAccess.ps1`, `Enable-/Disable-Remote-Access.cmd`, `core/scripts/web-access.sh` (`add-hosts` / `remove-hosts`), tests `scripts/tests/Test-RemoteAccess.ps1`, `tests/ops/test_remote_access.py`. Needs "Update MarketMind" to deploy the web-access.sh change; unproven on a real tailnet until the user installs Tailscale.
