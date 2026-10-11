const BACKENDS = Object.freeze({
  athena: {
    env: ['ATHENA_INTERNAL_URL', 'AI_BASE_URL', 'AI_SERVICE_URL', 'NEXT_PUBLIC_AI_BASE_URL'],
    port: 'AI_PORT',
    defaultPort: 8000,
  },
  orchestrator: {
    env: ['ORCHESTRATOR_INTERNAL_URL', 'ORCHESTRATOR_URL'],
    port: 'ORCHESTRATOR_PORT',
    defaultPort: 8001,
  },
  tracker: {
    env: ['TRACKER_INTERNAL_URL', 'TRACKER_URL'],
    port: 'TRACKER_PORT',
    defaultPort: 8002,
  },
  insightData: {
    env: ['INSIGHT_DATA_INTERNAL_URL'],
    port: 'INSIGHT_DATA_PORT',
    defaultPort: 8004,
  },
  collector: {
    env: ['COLLECTOR_INTERNAL_URL', 'COLLECTOR_URL'],
    port: 'COLLECTOR_PORT',
    defaultPort: 8005,
  },
  aiad: {
    env: ['AIAD_INTERNAL_URL', 'AIAD_URL'],
    port: 'AIAD_PORT',
    defaultPort: 8766,
  },
});

/** Resolve an internal service origin for server-side Next.js handlers. */
export function serverBackend(name, env = process.env) {
  const backend = BACKENDS[name];
  if (!backend) throw new Error(`Unknown MarketMind backend: ${name}`);

  const configured = backend.env.map((key) => env[key]).find((value) => String(value || '').trim());
  const raw = configured || `http://127.0.0.1:${env[backend.port] || backend.defaultPort}`;
  let parsed;
  try {
    parsed = new URL(String(raw).trim());
  } catch {
    throw new Error(`Invalid internal URL for ${name}`);
  }
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) {
    throw new Error(`Invalid internal URL for ${name}`);
  }
  return parsed.origin;
}

export function serverBackendUrl(name, path, env = process.env) {
  const suffix = String(path || '');
  return new URL(suffix.startsWith('/') ? suffix : `/${suffix}`, `${serverBackend(name, env)}/`).toString();
}

export function serverBackendRequestOptions(name, path, method = 'GET', headers, env = process.env) {
  const target = new URL(serverBackendUrl(name, path, env));
  return {
    protocol: target.protocol,
    hostname: target.hostname,
    port: Number(target.port || (target.protocol === 'https:' ? 443 : 80)),
    path: `${target.pathname}${target.search}`,
    method,
    ...(headers ? { headers } : {}),
  };
}
