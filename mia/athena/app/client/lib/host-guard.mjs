const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);
const truthy = value => ['1', 'on', 'true', 'yes'].includes(String(value || '').trim().toLowerCase());

export function hostname(hostHeader) {
  const host = String(hostHeader || '').trim().toLowerCase();
  if (host.startsWith('[')) return `${host.split(']')[0]}]`;
  return host.split(':')[0];
}

/** Optional host-header defense. Tailscale Serve's private ts.net name is a trusted app origin. */
export function hostRefusal(hostHeader, env = process.env) {
  if (!truthy(env.MIA_HOST_GUARD) || !hostHeader) return null;
  const name = hostname(hostHeader);
  const allowed = new Set(String(env.MIA_ALLOWED_HOSTS || '').split(',').map(value => value.trim().toLowerCase()).filter(Boolean));
  if (LOOPBACK_HOSTS.has(name) || allowed.has(name) || /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(name)) return null;
  return `host ${name || '(none)'} not allowed`;
}
