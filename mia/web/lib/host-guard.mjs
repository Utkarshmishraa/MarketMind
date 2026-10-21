const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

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
  if (LOOPBACK_HOSTS.has(name) || allowed.has(name) || /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(name)) return null;
  return `host ${name || '(none)'} not allowed`;
}
