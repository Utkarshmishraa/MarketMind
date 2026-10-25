import { isLoopbackHostname, isTailnetHostname } from './backend-transport.js';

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

/**
 * T-1768 (lead decision 24 Oct, owner delegated): only the PC itself writes. A request is from this PC when its Host is
 * loopback (live :4000, local :3000) and it did not come through Tailscale Serve (which adds Tailscale-User-Login).
 * The phone / tailnet host is view only.
 */
/** T-1768, owner 25 Oct ("i would be using the same link on this machine ... so i cant approve"): who may write -
 *  this PC itself, or the owner's tailnet through Tailscale Serve (a ts.net Host that carries the signed-in
 *  Tailscale-User-Login header Serve adds). Anything else that reaches the app is view-only. */
export function trustedWriter(headers) {
  const host = hostname(headers.get('host'));
  const login = String(headers.get('tailscale-user-login') || '').trim();
  if (isLoopbackHostname(host)) return !login;
  return isTailnetHostname(host) && Boolean(login);
}
