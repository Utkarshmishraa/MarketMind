# T-380 LAN access under WSL mirrored networking

Status: IN REVIEW (7 Oct 2026). Not verified on the 5070 Ti yet. Built from the user's Diagnose-LanAccess output and
the primary sources below. Supersedes the "port proxy for every mode" part of `T-380-lan-access.md` for mirrored mode
only. NAT mode is unchanged.

## Problem (5070 Ti, 7 Oct)

- `.wslconfig` has `networkingMode=mirrored` (WSL 3.0.2.0). WSL holds 192.168.1.14, the Windows Wi-Fi address.
- netsh portproxy rows `192.168.1.14:3000 -> 127.0.0.1:3001` and `100.96.191.4:3000 -> 127.0.0.1:3001` exist. The
  Windows Firewall rule `MarketMind-PhoneAccess` (Allow, Private, TCP 3000, LocalSubnet) exists.
- Inside WSL, the gateway listens on 127.0.0.1:3001 and Next.js listens on 127.0.0.1:3000.
- Self-test layers a-e pass. `Test-NetConnection` to 192.168.1.14:3000 and to 100.96.191.4:3000 fails from the 2060,
  and also from the 5070 Ti itself. Nothing answers on :3000 on either host address, so the router is not the cause.

## Facts from primary sources

1. Mirrored mode mirrors the Windows network interfaces into Linux. One of its listed benefits is "Connect to WSL
   directly from your local area network (LAN)". To allow inbound connections, Microsoft documents
   `Set-NetFirewallHyperVVMSetting -Name '{40E0AC32-...}' -DefaultInboundAction Allow` or a scoped
   `New-NetFirewallHyperVRule ... -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 80`.
   NAT mode needs `netsh interface portproxy` to the WSL VM address. Source: https://learn.microsoft.com/en-us/windows/wsl/networking
   (ms.date 2024-07-16, updated 2026-06-02).
2. The Hyper-V firewall filters inbound and outbound traffic for WSL from Windows 11 22H2 onwards. Rules apply per
   VMCreatorId, and the WSL id is `{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}`. `LoopbackEnabled` (on by default for WSL)
   lets the host and WSL talk without rules. Rules and settings can be scoped to Public, Private or Domain profiles.
   Settings are read with `Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore`. Source:
   https://learn.microsoft.com/en-us/windows/security/operating-system-security/network-security/windows-firewall/hyper-v-firewall
   (ms.date 2025-04-07).
3. `New-NetFirewallHyperVRule` parameters: `-Name`, `-DisplayName`, `-Direction`, `-Action`, `-VMCreatorId`,
   `-Protocol`, `-LocalAddresses`, `-LocalPorts`, `-RemoteAddresses`, `-Profiles` (Any/Domain/Private/Public).
   `-RemoteAddresses` takes addresses, subnets and ranges, but does not take the `LocalSubnet` keyword. Source:
   https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallhypervrule (updated 2025-05-14).
4. `.wslconfig` details from https://learn.microsoft.com/en-us/windows/wsl/wsl-config (ms.date 2026-04-15, updated
   2026-09-16):
   - `localhostForwarding` "is ignored when networkingMode=mirrored".
   - `firewall=true` (the default) lets Windows Firewall rules and Hyper-V rules filter WSL traffic.
   - `hostAddressLoopback` (default false) controls whether the host can reach the container through a host-assigned
     IP. With the default, this PC opening its own LAN address is not a valid test.
   - `ignoredPorts` describes ports that both Windows and Linux use, so the two share one port space.

## Diagnosis (inference, not yet confirmed by the listener table)

Under mirrored mode, Windows and WSL share one port space. WSL's Next.js holds :3000, so the iphlpsvc port proxy on
`<host IP>:3000` does not get a working listener (or is shadowed). This matches "rows present, nothing answers". The
current layer d only checks that the proxy rows exist, so it passed anyway. The 127.0.0.1-only gateway also cannot be
reached from the LAN. `Diagnose-LanAccess.ps1` now prints `Get-NetTCPConnection` / `netstat -ano` / `ss -ltn` for
3000, 3001 and 3010 so this can be confirmed.

## Topology for mirrored mode

```
phone/2060 -> 192.168.1.14:3010  [Windows Firewall rule: Private, TCP 3010, local 192.168.1.14, LocalSubnet or devices]
                                 [Hyper-V rule MarketMind-PhoneAccess-HyperV: WSL VM, Inbound, TCP 3010,
                                  local 192.168.1.14, remote <LAN subnet> or devices, Private]
           -> mia-lan-gateway inside WSL, listening on 192.168.1.14:3010 (and 127.0.0.1:3001 for this PC)
           -> 127.0.0.1:3000 Next.js (login, host allow-list, read-only phone sessions unchanged)
```

- No port proxy on the LAN address. Enable LAN Access removes the old proxy rows.
- Port 3010 is the gateway's own port. The host's :3000 is never reused on the LAN address. The URL becomes
  `http://<LAN IP>:3010`, and `lib/web-access.mjs` accepts that origin for same-site writes (login).
- Scope: the gateway binds only an RFC 1918 address (never 0.0.0.0), and only on a Private profile. The Hyper-V rule is
  scoped to the device list or else the adapter's subnet (/16 or narrower). The scripts never use
  `Set-NetFirewallHyperVVMSetting -DefaultInboundAction Allow`, because that would open every WSL port.
- Mode detection reads `.wslconfig` networkingMode, `wsl --version`, and whether `hostname -I` inside WSL contains the
  Windows LAN address. "Configured mirrored but not active" is reported as pending (`wsl --shutdown`), and the NAT
  path is kept until then.
- Self-test in mirrored mode: (c) the gateway listens on LAN:3010 inside WSL; (d) the Hyper-V rule exists and there is
  no proxy on the LAN address; (e) the Windows Firewall rule is on port 3010, Private; (f) cannot be judged from this
  PC; (g) prints the exact commands for the other device and the 3 likeliest causes: AP/client isolation, missing
  Hyper-V rule, Public profile.
- Re-apply (`Get-MmWebAccessPlan`) has new actions: `gateway-bind` (LAN:3010), `lan-proxy-remove`, `lan-hyperv`. When
  the PC goes back to NAT it adds `gateway-bind` (back to :3001) and `lan-hyperv-remove`. In mirrored mode IP Helper is
  not required for the LAN.
- Disable LAN Access also removes the Hyper-V rule.

## NAT mode (unchanged)

`<LAN IP>:3000 -> 127.0.0.1:3001` port proxy (or the WSL VM address fallback), IP Helper, Windows Firewall rule TCP 3000.

## Tailscale under mirrored mode (open)

The `100.96.191.4:3000` proxy probably has the same shadowing problem. Until the gateway can bind the tailnet address
directly (needs a tailnet-only bind validator in `lan-gateway.mjs`/`web-access.sh`), Set-RemoteAccess prints a note
and recommends `-Https`: `tailscale serve` runs on Windows and connects to 127.0.0.1:3001, which mirrored loopback
reaches. Follow-up: tailnet listener on :3010 plus a Hyper-V rule scoped to 100.64.0.0/10.

## Verify on the 5070 Ti

Run Update MarketMind (outside market hours), then MarketMind Tools > lan-on (as administrator). The output should
show mirrored mode, proxy removed, gateway on 192.168.1.14:3010, and both rules created. From the 2060, run
`Test-NetConnection 192.168.1.14 -Port 3010` and `curl -I http://192.168.1.14:3010/login`. On the phone, open
`http://192.168.1.14:3010`.
