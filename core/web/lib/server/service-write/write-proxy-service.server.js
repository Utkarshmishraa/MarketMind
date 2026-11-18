// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
import { PROXIES, serverBackend, servicePath } from '@/lib/front-door.cjs';
import { SERVICE_TOKEN_HEADER, serviceTokenHeaders } from '@/lib/server/service-token.server.js';
import { accessRole, trustedWriter, LOOPBACK_WRITE_HEADER } from '@/lib/host-guard.mjs';
import { OWNER_READ_HEADER, seesOwnerTrades } from '@/lib/owner-private.mjs';
import { PEER_HEADER } from '@/lib/peer-trust.mjs';

// T-1190: the browser's writes to decisions, trades and server, forwarded by the Next.js server with the service
// token attached server-side. middleware.js routes every proxied write here; reads keep the plain next.config.js
// rewrites. Nothing here decides anything: method, path, query, body and the reply pass through unchanged.
// T-1575: the services behind the three proxy prefixes of the one route table (lib/front-door-routes.json)
export const WRITE_BACKENDS = Object.freeze(Object.fromEntries(PROXIES.map(({service}) => [service, service])));
const DROP_REQUEST = new Set(['host', 'connection', 'content-length', 'transfer-encoding', 'keep-alive', 'upgrade',
  'expect', SERVICE_TOKEN_HEADER.toLowerCase(), LOOPBACK_WRITE_HEADER, OWNER_READ_HEADER, PEER_HEADER]);   // T-3512: the stamp is this server's
const DROP_RESPONSE = new Set(['content-encoding', 'content-length', 'transfer-encoding', 'connection', 'keep-alive']);

export function createWriteProxyService({
  backendUrl = (name) => serverBackend(name),
  request = (...args) => fetch(...args),
  tokenHeaders = () => serviceTokenHeaders(),
  timeoutMs = () => Number(process.env.MIA_PROXY_TIMEOUT_MS || 120000),
} = {}) {
  return {
    async forward(backend, path, search, method, incomingHeaders, body) {
      const name = WRITE_BACKENDS[backend];
      if (!name) return new Response(JSON.stringify({ detail: 'Not found' }), { status: 404, headers: { 'Content-Type': 'application/json' } });
      const headers = new Headers();
      incomingHeaders.forEach((value, key) => { if (!DROP_REQUEST.has(key.toLowerCase())) headers.set(key, value); });
      for (const [key, value] of Object.entries(tokenHeaders())) headers.set(key, value);
      // T-1768: decisions' approve/reject act only on a write from this PC; only this server sets the marker
      if (trustedWriter(incomingHeaders)) headers.set(LOOPBACK_WRITE_HEADER, '1');
      // T-3045: Ask's facts carry the owner's position only for the owner; only this server sets the mark
      if (seesOwnerTrades(accessRole(incomingHeaders))) headers.set(OWNER_READ_HEADER, '1');
      // T-2681: the service's own path (ideas and trades keep their /api/<service> prefix, the broker's is dropped)
      const upstream = await request(`${backendUrl(name)}${servicePath(name, path)}${search || ''}`, {
        method, headers, body: body && body.byteLength ? body : undefined,
        cache: 'no-store', redirect: 'manual', signal: AbortSignal.timeout(timeoutMs()),
      });
      const replyHeaders = new Headers();
      upstream.headers.forEach((value, key) => { if (!DROP_RESPONSE.has(key.toLowerCase())) replyHeaders.append(key, value); });
      return new Response(upstream.body, { status: upstream.status, headers: replyHeaders });
    },
  };
}

export const writeProxyService = createWriteProxyService();
