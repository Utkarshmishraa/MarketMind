# T-381 Remote access: public IP, "password is your IP", monitoring, read-only verification (6 Oct 2026)

Decision paper for the lead and the user. Research only: no code, config, commits or Kite activity. Sources are
cited with URL and the date opened (6 Oct 2026); anything that could not be opened is marked UNVERIFIED.

User request (6 Oct, in substance): make the application reachable on a public IP; monitor and alert when traffic
rises; or better, let a device be added by entering a "password" that is its IP address, approved by the system;
first task tomorrow is access from the 2060 desktop; make it available right away, build security later, read-only
for now, with a switch; the user verifies himself.

Lead's position (confirmed by this paper): never expose plain HTTP + a passcode + a live Kite session on a public
IP. Tonight = LAN read-only with a switch (already built: T-231, another agent extends it). Off-network = Tailscale
(T-304, already built).

What exists today (read, not run): `scripts/Set-PhoneAccess.ps1` (LAN: netsh portproxy `<LAN IP>:3000 ->
127.0.0.1:3001`, firewall rule Private profile + LocalSubnet), `scripts/Set-RemoteAccess.ps1` (Tailscale: proxy on
the 100.64.0.0/10 address, optional `tailscale serve`), `core/scripts/web-access.sh` (passcode hash, hosts, env
file, units), `core/athena/app/client/scripts/lan-gateway.mjs` (loopback gateway, marks requests), `lib/web-access.mjs`
+ `middleware.js` (Host allow-list, signed cookie, same-site writes, read-only over HTTP). Every service unit binds
127.0.0.1 (`deploy/systemd/*.service.in`; `ss -ltnp` confirmed on the dev WSL by audit W3-R-006).

---

## 1. "Public IP" options, ranked by risk (worst first)

| # | Option | Risk | Verdict |
|---|---|---|---|
| 1 | Router port-forward of plain HTTP :3000 to the gateway | CRITICAL | **Refuse** |
| 2 | Port-forward + TLS reverse proxy (Caddy/nginx) with passcode | HIGH | Refuse for now (needs a domain or a self-signed CA on every phone; still an open port scanned 24x7) |
| 3 | Port-forward + TLS + client certificates (mTLS) | MEDIUM | Acceptable in principle; operationally heavy on phones; still an open port |
| 4 | DDNS (any of the above with a name) | same as the option it names | Not a security control; only convenience |
| 5 | VPS jump host (reverse SSH/WireGuard to a rented box, auth on the box) | MEDIUM | Works, but it is Tailscale rebuilt by hand with a monthly bill and a second machine to patch |
| 6 | Tailscale Funnel (public HTTPS through Tailscale) | MEDIUM-HIGH | Not now: it is a public URL; the passcode becomes the only wall; plan limits (see below) |
| 7 | Cloudflare Tunnel + Cloudflare Access | LOW-MEDIUM | **The only acceptable "public" path later**: no inbound port, identity login (email OTP) before any byte reaches MIA |
| 8 | Tailscale (what we have) | LOW | **Recommended off-network path now**: device-authenticated WireGuard, no public listener |

### 1.1 Why a raw port-forward is refused

- Cleartext: the gateway and Next speak plain HTTP (`lan-gateway.mjs` forwards `x-forwarded-proto: http`;
  `OPERATIONS.md` section 11 states "Wi-Fi traffic is plain HTTP"). On the internet the passcode and the
  `mia_session` cookie cross every hop unencrypted and can be replayed for the 12-hour session.
- The login limiter is global, not per client (`createLoginLimiter` in `app/api/web-access/login/route.js`: 5
  failures / 15 min pause "for everyone"). Internet scanners would lock the owner out permanently, and nothing stops
  a slow guess (5 tries per 15 min, forever) against a passcode of minimum 8 characters.
- OWASP: "If MFA is not enabled passwords shorter than 15 characters are considered to be weak"; IP/device signals
  are "risk signals, not ... substitutes for authentication" (OWASP Authentication Cheat Sheet,
  https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html, opened 6 Oct 2026).
- What is behind the wall: the page reaches a live Kite session (holdings, positions, approvals) and, through
  Next rewrites `/mia-backend/{athena,orchestrator,tracker}`, every backend route. Audit W3-R (R-001, R-002, R-004)
  shows the backends authenticate browsers, not callers; a leaked session cookie is a leaked broker view.
- The netsh portproxy listens on the Windows host as a TCP proxy (Microsoft: "redirect incoming TCP connections",
  https://learn.microsoft.com/en-us/windows-server/networking/technologies/netsh/netsh-interface-portproxy,
  opened 6 Oct 2026); on a public IP that means the Windows host itself, not just WSL, is on the internet.
- Kite terms: "Do not expose the `access_token` you obtain for a session to the public either"
  (https://kite.trade/docs/connect/v3/user/, opened 6 Oct 2026). The token "will expire at 6 AM on the next day
  (regulatory requirement)" (same page). A public web page that renders Kite data under the owner's session is
  one cookie away from exposing that session. Zerodha ToS (https://zerodha.com/tos/) returned HTTP 403 to the
  fetcher: UNVERIFIED this session; T-304 already records the project reading of "personal, non-shareable".
  SEBI circulars on API/algo access were not opened: UNVERIFIED; treat "personal use only" as the working rule.

### 1.2 Notes per option

- **Caddy/nginx TLS**: Caddy gets public certificates only for a public domain that resolves to the server with
  80/443 reachable (or a DNS challenge); for IPs and private names it uses its own local CA, which each client
  must trust or see warnings (https://caddyserver.com/docs/automatic-https, opened 6 Oct 2026). `tls internal`
  and `client_auth { mode require_and_verify ... }` snippets: https://caddyserver.com/docs/caddyfile/directives/tls
  (opened 6 Oct 2026). So "TLS on a port-forward" = buy a domain (public cert) or install a root CA on every phone.
- **Tailscale Serve**: tailnet-only HTTPS with a real certificate; adds `Tailscale-User-Login` /
  `Tailscale-User-Name` headers to proxied requests (https://tailscale.com/kb/1312/serve, opened 6 Oct 2026).
  These headers give the gateway a per-user identity for free once Serve fronts it (see section 5, "later").
- **Tailscale Funnel**: public URL, only ports 443/8443/10000, requires the `funnel` node attribute, HTTPS
  certificates and MagicDNS; bandwidth limits are "non-configurable" (https://tailscale.com/kb/1223/funnel, opened
  6 Oct 2026). The pricing page as read on 6 Oct 2026 lists Funnel under paid tiers and the Personal plan as
  "Up to 6 users" (https://tailscale.com/pricing); whether Funnel is usable on Personal: UNVERIFIED (page text
  was ambiguous). Either way Funnel re-creates the raw-port-forward problem with TLS added: the passcode is the
  only wall.
- **Cloudflare Tunnel + Access**: `cloudflared` makes outbound-only connections, "block all inbound traffic"
  (https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/, opened 6 Oct 2026); Access
  policies gate by email, one-time PIN or an identity provider
  (https://developers.cloudflare.com/cloudflare-one/policies/access/, opened 6 Oct 2026). Needs a domain on
  Cloudflare (a cheap one is enough). Free-plan seat limit (commonly cited as 50 users): UNVERIFIED, the plans
  page did not expose it to the fetcher.
- **VPS jump host**: same trust model as Tailscale but self-run. Not recommended while Tailscale is free.
- **DDNS**: a name for a changing home IP. Only relevant if a port is forwarded; not recommended.

Reality check on the "public IP" wish: the user is behind a home ISP; many Indian broadband/mobile lines sit
behind carrier-grade NAT (CGNAT, 100.64.0.0/10), where a router port-forward does nothing at all. UNVERIFIED for
this specific line; Tailscale and Cloudflare Tunnel both work through CGNAT because they dial out.

---

## 2. "The password is your IP address"

Honest assessment: **do not use the IP as the secret.**

- An IP is not secret. Every device on the Wi-Fi, the router, the ISP and every site the phone visits sees it.
  A "password" that the observer already knows is not a password.
- Phones change IP: DHCP on Wi-Fi, a new address on each mobile cell handover, and on 4G/5G the public address is
  a CGNAT pool shared by thousands of subscribers (100.64.0.0/10). The user would be typing a different "password"
  every hour, and anyone in the same pool would share it.
- Behind `netsh portproxy` the gateway cannot see the client IP at all: every connection arrives from 127.0.0.1
  (`lan-gateway.mjs` header comment; `web-access.mjs` line 5-8). So today the server could not even verify the
  claim.
- OWASP: IP addresses are "risk signals, not ... substitutes for authentication" (cited above).

What the user actually wants is: a new device cannot get in until the owner says yes. The standard pattern is a
**shared-secret passcode plus a per-device approval with expiry** (device allow-list). Proposal:

### 2.1 Device approval flow (pairing code, not IP)

1. A device opens `http://<PC>:3000`. The gateway sets a random `mia_device` cookie (HttpOnly, 1 year) if none.
   Unapproved device -> the login page shows: **"Device not approved. Ask the owner to approve code 7F3K-2Q"**
   (a 6-character code derived from the device id, shown once; the device id itself stays in the cookie).
2. On the PC (not through the gateway: loopback requests only), **Tools > Devices** (or Settings > Phone access)
   lists pending codes with first-seen time and, when known, client IP. Owner clicks **Approve for 30 days** (or
   7 days / until revoked) and may name the device ("Utkarsh phone").
3. The device reloads, now passes the allow-list, and still has to enter the passcode (two factors: something the
   device has, something the owner knows). Session cookie as today (12 h).
4. **Revoke** from the same page; revocation also ends that device's sessions (store the device id in the session
   payload; `verifySession` already parses the payload).
5. Storage: `/etc/mia/web-devices.json` (owner `mia`, 0600) `{id_hash, label, approved_at, expires_at, last_seen,
   last_ip}`; the approve/revoke API is `POST /api/web-access/devices/{id}/approve|revoke` and is **refused for
   gateway-marked requests** (middleware: `isGatewayRequest` -> 403), so a phone can never approve itself.
6. Pending-code list capped (e.g. 20) and rate-limited per device cookie to stop allow-list flooding.

Effort: ~1 day (gateway cookie + middleware check + JSON store + one settings panel + tests).

### 2.2 Making the client IP visible (for the Devices page and for monitoring)

Today: portproxy hides it. Three fixes, in order of preference:

**A. WSL mirrored networking (preferred).** Requirements: Windows 11 22H2 or later; `.wslconfig` key
`networkingMode=mirrored` under `[wsl2]` (Microsoft, https://learn.microsoft.com/en-us/windows/wsl/wsl-config and
https://learn.microsoft.com/en-us/windows/wsl/networking, both opened 6 Oct 2026). In mirrored mode the Windows
interfaces are mirrored into Linux, so a Linux process can bind the LAN address directly and sees the real client
IP; no portproxy is needed. This dev PC reports Windows 11 10.0.26300 (eligible). The audit (W3-R-006) says the
dev WSL already runs `networkingMode=mirrored`; the 5070 Ti's mode is UNVERIFIED (X-risk section 3 says the same).

```ini
# %UserProfile%\.wslconfig
[wsl2]
networkingMode=mirrored
firewall=true
[experimental]
hostAddressLoopback=true
```
Then `wsl --shutdown` and wait ~8 s (Microsoft "8 second rule", wsl-config page). Inbound traffic to WSL is
filtered by the Hyper-V firewall (on by default since 22H2 / WSL 2.0.9); allow only our port, not the default:

```powershell
# WSL VMCreatorId is {40E0AC32-46A5-438A-A0B2-2B479E8F2E90} (Microsoft Hyper-V firewall page, opened 6 Oct 2026)
New-NetFirewallHyperVRule -Name MarketMind-LanGateway -DisplayName "MarketMind LAN gateway (TCP 3000, WSL)" `
  -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 3000 -Profile Private
```
(Do NOT run `Set-NetFirewallHyperVVMSetting ... -DefaultInboundAction Allow`, which Microsoft's page shows as the
blunt alternative: it opens every WSL port.) Gateway change: listen on `<LAN IP>:3000` (or `0.0.0.0:3000` with the
Hyper-V rule + Windows rule scoped to LocalSubnet) instead of `127.0.0.1:3001`, and keep Next on 127.0.0.1:3000 —
in mirrored mode Windows and Linux share the port space, so the gateway must bind the LAN address specifically,
not the wildcard, or it collides with Next. `Set-PhoneAccess.ps1` then skips the portproxy and adds the Hyper-V
rule. `req.socket.remoteAddress` is the phone.

**B. Tiny Windows-side forwarder adding `X-Forwarded-For`** (if mirrored mode is not possible, e.g. an older build
on the 5070 Ti). A 60-line Node/PowerShell HTTP proxy on Windows listening on `<LAN IP>:3000`, forwarding to
`127.0.0.1:3001` with `X-Forwarded-For: <client>` and a shared secret header (`X-MIA-Forwarder: <hmac>`) so the
gateway trusts the header only from that forwarder. Adds a Windows process to supervise (Task Scheduler) and a
second codebase; the gateway must keep stripping `X-Forwarded-For` from anything else (it already deletes it,
`upstreamHeaders`).

**C. Keep NAT, accept no client IP.** Device approval still works (cookie-based), monitoring loses "unique IPs".
Acceptable for tonight.

---

## 3. Monitoring and alerting for the gateway

Where: counters live in `lan-gateway.mjs` (it already sees every remote request) and are exposed on a
loopback-only `GET /stats` (the Orchestrator Operations collector polls it every 30 s, like other services) or
pushed through `market_observability` (rule: no new file loggers). Logs never contain cookies or bodies (today's
rule, keep it).

| Metric | Source | INFO line | WARN incident |
|---|---|---|---|
| requests/min (total, per device, per IP when visible) | gateway counter | always on the alert-budget INFO line ("LAN: 12 req/min, 1 device") | > 300/min for 2 min, or > 5x the 7-day same-hour baseline (OWASP: "establish a baseline of genuine traffic rates", DoS Cheat Sheet, https://cheatsheetseries.owasp.org/cheatsheets/Denial_of_Service_Cheat_Sheet.html, opened 6 Oct 2026) |
| unique devices / IPs in 15 min | device cookie, remoteAddress | count | > 3 devices, or any IP outside the allowed subnet (impossible with the firewall rule: if seen, the rule is gone -> CRITICAL) |
| failed logins (401) and limiter trips (429) | login route | count | >= 3 in 15 min -> WARN; limiter trip -> incident "LAN login paused", shows pending device codes |
| 403 host/gateway refusals | middleware | count | >= 10 in 5 min (someone probing with other Host headers) |
| unapproved-device hits | gateway | count | >= 5 distinct pending codes in 1 h (allow-list flooding) |
| write attempts refused by read-only (403 with that reason) | middleware | count | any -> INFO (expected while read-only); >= 20 in 5 min -> WARN |
| geo | n/a on LAN; only meaningful behind Cloudflare Access (`CF-IPCountry` header) | - | only if Cloudflare is ever used |

Surfacing: Operations page incident card (existing collector), the existing alert-budget INFO line on the dashboard,
and later email/Telegram (deferred: notifier not installed; Telegram switch stays OFF). Retention: per existing
logging policy (journald >= 45 days, Operations 14 days hot then archived; `OPERATIONS.md` "Keeping all logs").
Client IPs are personal data: keep them in the Operations index only (14 days), not in the indefinite archive.

Also recommended: make the login limiter per device cookie + global (today it is global only, so one misbehaving
LAN device locks every phone out, though never the PC).

---

## 4. Read-only enforcement: what blocks writes, and the gaps (T-290)

Mechanism (read from code, not run): every non-loopback request enters only via the gateway, which overwrites
`x-mia-lan-gateway: 1`; `middleware.js` runs for every path except `_next/static|_next/image`, and for marked
requests `gateRemoteRequest` refuses any method outside `GET/HEAD/OPTIONS` with 403 "Phone access is read-only
until HTTPS is set up" unless `x-forwarded-proto` is `https` (`web-access.mjs` lines 148-150). The check comes
before the session check and after the public paths (`/login`, `/api/web-access/login|logout`), so login still
works. Rewrites `/mia-backend/*` go through the same middleware, so the backend write routes below are covered.

Write routes reachable through the page (all blocked by the rule above while HTTP):
- Client `/api/*` (24 handlers): backtest/run, broker/accounts(+id), broker/kite/{connect,complete,disconnect},
  data-sources, finance/{accounts,salary-credit,transactions}, knowledge/sync, research/[...path],
  tickers/{scan/run,universe}, web-access/{login,logout}, zerodha/{candles/sync, holdings/import, holdings/sync,
  live-prices/refresh-snapshot, offline-data/sync, portfolio/[id], portfolio/[id]/import-csv, portfolio/insights}.
- Orchestrator (via `/mia-backend/orchestrator` and `/api/orchestrator` rewrites; 19 POST): alerts/{ack,snooze},
  batch/daily, refresh, replay/{day,kite,ideas}, ideas/scan, inbox/events, inbox/personal-events,
  inbox/{id}/{approve,reject}, levels, links/{id}/{enter,skip,unlink}, risk-budget/size, signals, signals/intraday.
- Tracker (via `/mia-backend/tracker`; 7): equity-ideas, tracker/trades, trades, trades/{id}/observations,
  tracker/manual-trades (POST, PATCH), tracker/personal/sync.
- Athena (via `/mia-backend/athena`; ~45 POST/PUT/PATCH/DELETE): broker/* (incl. `PATCH broker/accounts/{id}`,
  R-004), zerodha/*, finance/*, research/*, session/*, tickers/*, knowledge/*, backtest/*.

Gaps and confirmations:
1. **Direct ports are loopback-only**: Athena 8000, Orchestrator 8001, Tracker 8002, Insight-data 8004 all
   `--host 127.0.0.1` in `deploy/systemd/*.service.in`; Next `-H 127.0.0.1`; gateway `listen(port,'127.0.0.1')`.
   Confirmed by static read and by the audit's `ss -ltnp` on the dev WSL. **UNVERIFIED on the 5070 Ti** and
   **re-check after mirrored mode**: in mirrored mode a Linux bind on 127.0.0.1 stays local, but anything bound
   to 0.0.0.0 becomes LAN-reachable subject to the Hyper-V firewall; run the curl test below after any WSL change.
2. **Notifier (:8003)**: not installed (no `notifier/` directory in `core/`, no unit); no client proxy for it.
   No gap today; when it lands it must bind 127.0.0.1 and get a rewrite only if the page needs it.
3. **GET with side effects**: none found in the route inventory (all mutations are POST/PUT/PATCH/DELETE). Keep it
   that way: a GET that mutates would bypass the read-only rule.
4. **WebSockets**: refused by the gateway (`upgrade` -> 403) and by middleware. SSE is forwarded (read-only).
5. **`-Https` lift cannot work as documented (finding, fails safe)**: `lan-gateway.mjs` line 25 sets
   `headers['x-forwarded-proto'] = 'http'` unconditionally, and `tailscale serve` targets the gateway
   (`Set-RemoteAccess.ps1` line 96). So the "phone sessions may change things only over the https address" message
   (line 249) is wrong: writes stay blocked even over Serve. Good for tonight; must be fixed (trust a
   `Tailscale-*`/forwarder-signed proto only) before read/write is ever lifted. Open as a review flag.
6. **Read scope is wide**: a read-only session still reads holdings, positions, P&L, inbox, personal trades. The
   secure cookie flag is off over HTTP (`sessionCookie(... secure: false)`), as expected. Read-only is not
   "harmless"; it is "cannot approve or change".
7. **MIA_HOST_GUARD off by default** (X-R-003): DNS-rebinding reads from the PC's own browser are unrelated to the
   gateway path but worth turning on when the LAN host list is stable.

### 4.1 Test plan the user can run from the 2060 (replace 192.168.1.20 with the printed address)

```bash
# 0. Reachability and login page (expect 200 on /login, 303 -> /login on /dashboard)
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.1.20:3000/login
curl -s -o /dev/null -w '%{http_code}\n' http://192.168.1.20:3000/dashboard
# 1. Direct ports must NOT answer from the LAN (expect "Connection refused"/timeout for each)
for p in 8000 8001 8002 8004 3001 3100 4173 8766; do curl -m 3 -s -o /dev/null -w "$p %{http_code}\n" http://192.168.1.20:$p/ || echo "$p closed (good)"; done
# 2. Wrong Host header is refused (expect 403)
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: evil.example' http://192.168.1.20:3000/dashboard
# 3. Log in (passcode typed into the shell prompt, not on the command line) and keep the cookie jar
read -s -p 'passcode: ' PC; echo; curl -s -c jar.txt -H 'Content-Type: application/json' -d "{\"passcode\":\"$PC\"}" http://192.168.1.20:3000/api/web-access/login; unset PC
# 4. Reads work with the cookie (expect 200)
curl -s -b jar.txt -o /dev/null -w '%{http_code}\n' http://192.168.1.20:3000/api/orchestrator/status
# 5. Writes are refused even when logged in (expect 403 with the read-only reason, for each)
curl -s -b jar.txt -X POST -H 'Content-Type: application/json' -d '{}' http://192.168.1.20:3000/api/orchestrator/refresh
curl -s -b jar.txt -X POST -H 'Content-Type: application/json' -d '{}' http://192.168.1.20:3000/mia-backend/orchestrator/api/orchestrator/inbox/000/approve
curl -s -b jar.txt -X POST -H 'Content-Type: application/json' -d '{}' http://192.168.1.20:3000/mia-backend/tracker/api/trades
curl -s -b jar.txt -X PATCH -H 'Content-Type: application/json' -d '{}' http://192.168.1.20:3000/mia-backend/athena/broker/accounts/x
curl -s -b jar.txt -X POST http://192.168.1.20:3000/api/zerodha/holdings/sync
# 6. A spoofed proto header must not lift read-only (expect 403: the gateway overwrites it)
curl -s -b jar.txt -X POST -H 'x-forwarded-proto: https' -H 'x-mia-lan-gateway: 0' http://192.168.1.20:3000/api/orchestrator/refresh
# 7. WebSocket upgrade refused (expect 403)
curl -s -o /dev/null -w '%{http_code}\n' -H 'Connection: Upgrade' -H 'Upgrade: websocket' http://192.168.1.20:3000/ws
# 8. Switch OFF on the PC (Disable Phone Access), then step 0 must fail to connect.
rm -f jar.txt
```
On the PC, `netsh interface portproxy show v4tov4` must list only `<LAN IP> 3000 -> 127.0.0.1 3001`, and
`Get-NetFirewallRule -Name MarketMind-PhoneAccess | Get-NetFirewallAddressFilter` must show `RemoteAddress
LocalSubnet`. On Windows the same curl steps work in PowerShell with `curl.exe`.

---

## 5. Recommended plan

**Tonight (0.5 day, mostly already built): LAN read-only + switch.** Run Enable Phone Access on the 5070 Ti
(Private network, passcode >= 12 characters recommended), open from the 2060 on the same LAN, run the section 4.1
tests. No public IP, no Funnel, no port-forward. Device allow-list: minimal version = the existing firewall
LocalSubnet rule plus the passcode; the cookie-based device approval (2.1) if the other agent has it ready,
otherwise this week.

**This week (2-3 days).**
- Device approval flow (2.1): ~1 day.
- Real client IPs: mirrored networking on the 5070 Ti if it is Windows 11 22H2+ (check `winver`; UNVERIFIED), the
  Hyper-V rule above, gateway binds the LAN address, `Set-PhoneAccess.ps1` drops the portproxy: ~0.5 day plus a
  maintenance window (WSL restarts: outside market hours). Fallback: forwarder B, ~0.5 day.
- Monitoring (section 3): gateway counters + Operations incident + INFO line: ~1 day.
- Per-device login limiter; fix finding 5 so `x-forwarded-proto` is trusted only from Serve/forwarder: ~0.5 day.
- Turn `MIA_HOST_GUARD` on after the live check (X-R-003).

**Later.**
- HTTPS on the LAN to lift read-only: either Tailscale Serve on the tailnet (real certificate, identity headers;
  also use `Tailscale-User-Login` as the device identity) or a local CA (`caddy` `tls internal`, root installed on
  each phone). Lift read-only per request only when TLS is proven by a trusted header, and only for routes the
  owner whitelists (approve/reject, ack/snooze); broker-config and Kite routes stay PC-only forever.
- Public access, if still wanted: **only** Cloudflare Tunnel + Access (email OTP, domain required, no inbound
  port) or Tailscale. Never a raw port-forward. Even then, the Kite session and approval routes stay behind the
  owner's identity, and the backends get the caller credential from audit R-001/R-002 first.

Answer to "initially make it available right away and build security around it later": the LAN switch gives
exactly that tonight; the security that cannot be bolted on later is the one between the home router and the
internet, which is why that single step is refused.

---

## Sources (opened 6 Oct 2026 unless marked)

- Microsoft, WSL networking (NAT, portproxy, mirrored mode, Hyper-V firewall note):
  https://learn.microsoft.com/en-us/windows/wsl/networking
- Microsoft, `.wslconfig` keys (`networkingMode`, `firewall`, `hostAddressLoopback`, 22H2 footnote):
  https://learn.microsoft.com/en-us/windows/wsl/wsl-config
- Microsoft, Hyper-V firewall (WSL VMCreatorId, `New-NetFirewallHyperVRule`):
  https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/hyper-v-firewall
- Microsoft, netsh interface portproxy: https://learn.microsoft.com/en-us/windows-server/networking/technologies/netsh/netsh-interface-portproxy
- Tailscale Serve: https://tailscale.com/kb/1312/serve ; Funnel: https://tailscale.com/kb/1223/funnel ;
  pricing: https://tailscale.com/pricing (Funnel-on-Personal UNVERIFIED)
- Cloudflare Tunnel: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/ ;
  Access policies: https://developers.cloudflare.com/cloudflare-one/policies/access/ ; free-plan seats UNVERIFIED
- Caddy automatic HTTPS: https://caddyserver.com/docs/automatic-https ; tls directive:
  https://caddyserver.com/docs/caddyfile/directives/tls
- OWASP Authentication Cheat Sheet; OWASP Denial of Service Cheat Sheet (URLs above)
- Kite Connect v3 user/session docs: https://kite.trade/docs/connect/v3/user/ (token expiry 6 AM; "do not expose
  the access_token ... to the public"). Zerodha ToS https://zerodha.com/tos/ : HTTP 403, UNVERIFIED. SEBI
  circulars: not opened, UNVERIFIED.
- Repo: `docs/designs/T-304-remote-access.md`, `docs/audit/2026-10/W3-R-security.md`, `X-risk-crossexam.md`,
  `docs/OPERATIONS.md` section 11, and the scripts/modules named at the top.
