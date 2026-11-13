import { isLoopbackHostname, isTailnetHostname } from './backend-transport.js';
import { PEER_HEADER, PEER_LOCAL } from './peer-trust.mjs';

// T-1768: the header the web server's write proxy sets only on a write that came from this PC (loopback Host). A browser
// copy is stripped on ingress (middleware.js) and dropped by the write proxy; decisions' approve/reject require it.
export const LOOPBACK_WRITE_HEADER = 'x-marketmind-loopback-write';

export function hostname(hostHeader) {
  const host = String(hostHeader || '').trim().toLowerCase();
  if (host.startsWith('[')) return `${host.split(']')[0]}]`;
  return host.split(':')[0];
}

const falsy = value => ['0', 'off', 'false', 'no'].includes(String(value || '').trim().toLowerCase());

/**
 * Host-header defense against DNS rebinding (T-490 / T-367: ON by default). A rebinding page's Origin equals its own
 * Host, so the same-origin check alone lets it read and write through this app. Allowed: loopback, Tailscale Serve's
 * private *.ts.net name and MIA_ALLOWED_HOSTS. MIA_HOST_GUARD=off is the only (explicit) opt-out.
 */
export function hostRefusal(hostHeader, env = process.env) {
  if (falsy(env.MIA_HOST_GUARD)) return null;
  if (!hostHeader) return null;   // a rebinding request always carries its Host
  const name = hostname(hostHeader);
  const allowed = new Set(String(env.MIA_ALLOWED_HOSTS || '').split(',').map(value => value.trim().toLowerCase()).filter(Boolean));
  if (isLoopbackHostname(name) || allowed.has(name) || /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(name)) return null;
  return `host ${name || '(none)'} not allowed`;
}

/** T-1917 (owner 25 Oct): the owner's Tailscale logins, from the machine-only env MIA_OWNER_TAILSCALE_LOGINS (comma list,
 *  case-insensitive; never in git: deploy/docker/compose.yaml passes it from the deploying shell). null = unset. */
export function ownerLogins(env = process.env) {
  const logins = String(env.MIA_OWNER_TAILSCALE_LOGINS || '').split(',').map(value => value.trim().toLowerCase()).filter(Boolean);
  return logins.length ? new Set(logins) : null;
}

/** T-1768 / T-1917: who is asking. T-3512: only a request the web server stamped as arriving from this PC
 *  (PEER_HEADER 'local', set by server.mjs from the connection, never from a client header: lib/peer-trust.mjs) can be
 *  the owner or a tester; anything else (another container on the backend network sending `Host: localhost` or a forged
 *  Tailscale login, or a server started without the stamp) is a viewer, whatever its Host says.
 *  owner  = this PC itself (a loopback Host that did not come through Tailscale Serve, which adds Tailscale-User-Login),
 *           or a ts.net Host whose signed-in login is in MIA_OWNER_TAILSCALE_LOGINS. Committee review 13 Nov 2026 (security
 *           P2, action 14): the list unset or empty fails CLOSED - no Tailscale login is the owner (this PC only); before,
 *           every signed-in login was (T-1981 "an unknown role is not the owner"). The live deploy refuses a web release
 *           without the list (deploy/docker/OwnerList.ps1);
 *  tester = a ts.net Host with a signed-in login that is not in the list: seven pages, view only;
 *  viewer = anything else the host guard let in: view only. */
export function accessRole(headers, env = process.env) {
  const host = hostname(headers.get('host'));
  const login = String(headers.get('tailscale-user-login') || '').trim().toLowerCase();
  if (headers.get(PEER_HEADER) !== PEER_LOCAL) return 'viewer';
  if (isLoopbackHostname(host)) return login ? 'viewer' : 'owner';
  if (!isTailnetHostname(host) || !login) return 'viewer';
  const owners = ownerLogins(env);
  return owners && owners.has(login) ? 'owner' : 'tester';
}

/** Only the owner writes (T-1768). */
export const trustedWriter = (headers, env = process.env) => accessRole(headers, env) === 'owner';
