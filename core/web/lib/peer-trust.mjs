// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-3512 (P0 security, 13 Nov 2026): who may be the owner is decided from the TCP connection, never from a header alone.
// Before, a loopback Host header with no Tailscale login made a request the owner. The web container listens on
// 0.0.0.0:3000 and is also on the backend network, so any backend container could send `Host: localhost` to web:3000
// and act as the owner (writes through the write proxy, which attaches the service token).
//
// The trust boundary (docs/architecture/routes-and-environments.md "Who is the owner"): the web server (server.mjs) looks
// at the address each connection ARRIVED ON (socket.localAddress) and stamps one header that middleware.js and every route
// read; any copy a client sent is removed first. A connection is "local" only when it arrived on
//   - a loopback address (a process inside the same container or, for a test build, on the same machine), or
//   - an address of the interface that holds the container's default route: in Docker that is the host-ingress network,
//     the only network with a published port (127.0.0.1:4000 -> 3000) and the one Docker's port forward connects on.
// A backend container reaches web over the backend network (internal: no default route), so its connection arrives on
// web's backend address and is "other": it is never the owner, whatever Host or Tailscale header it sends.
// No default route found (not Linux, unreadable /proc/net/route): only loopback is local (fails closed).
// Edge-safe: no node imports here (host-guard.mjs, read by the edge middleware, imports the header name); server.mjs
// passes the node readers in.

export const PEER_HEADER = 'x-marketmind-peer';
export const PEER_LOCAL = 'local';
export const PEER_OTHER = 'other';
const CACHE_MS = 30_000;

/** '::ffff:172.20.0.2' -> '172.20.0.2'; 'fe80::1%eth0' -> 'fe80::1'; lower case. '' for nothing. */
export function normalizeAddress(address) {
  let value = String(address || '').trim().toLowerCase();
  if (value.startsWith('[') && value.endsWith(']')) value = value.slice(1, -1);
  value = value.split('%')[0];
  const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/.exec(value);
  return mapped ? mapped[1] : value;
}

export function isLoopbackAddress(address) {
  const value = normalizeAddress(address);
  return /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(value) || value === '::1';
}

/** The interface names that carry a default route, from the text of /proc/net/route (Destination 00000000). */
export function defaultRouteInterfaces(routeText) {
  const names = new Set();
  for (const line of String(routeText || '').split('\n').slice(1)) {
    const [iface, destination, , , , , , mask] = line.trim().split(/\s+/);
    if (iface && destination === '00000000' && (mask === undefined || mask === '00000000')) names.add(iface);
  }
  return names;
}

/** The local addresses a connection may arrive on to count as "local": the addresses of the default-route interfaces. */
export function ingressAddresses(interfaces, routeText) {
  const addresses = new Set();
  for (const name of defaultRouteInterfaces(routeText)) {
    for (const entry of (interfaces && interfaces[name]) || []) {
      if (entry && entry.address && !entry.internal) addresses.add(normalizeAddress(entry.address));
    }
  }
  return addresses;
}

/** True when a connection that arrived on `localAddress` comes from this PC (see the header comment). */
export function peerIsLocal(localAddress, ingress) {
  const value = normalizeAddress(localAddress);
  if (!value) return false;
  return isLoopbackAddress(value) || Boolean(ingress && ingress.has(value));
}

/**
 * The server's stamp: `stamp(req)` removes every client copy of PEER_HEADER (req.headers and req.rawHeaders) and sets
 * it to 'local' or 'other' from req.socket.localAddress. The ingress addresses are re-read every 30 s (a network
 * attached later counts after that); a read error leaves only loopback local.
 */
export function createPeerStamp({ networkInterfaces, readRoutes, now = () => Date.now() } = {}) {
  let cached = null;
  let readAt = -Infinity;
  const ingress = () => {
    const at = now();
    if (cached && at - readAt < CACHE_MS) return cached;
    let routes = '';
    let interfaces = {};
    try { routes = readRoutes ? readRoutes() : ''; } catch { routes = ''; }   // fails closed: no ingress address
    try { interfaces = networkInterfaces ? networkInterfaces() : {}; } catch { interfaces = {}; }
    cached = ingressAddresses(interfaces, routes);
    readAt = at;
    return cached;
  };
  return function stamp(req) {
    const value = peerIsLocal(req.socket && req.socket.localAddress, ingress()) ? PEER_LOCAL : PEER_OTHER;
    if (req.headers) req.headers[PEER_HEADER] = value;   // replaces any client copy (Node merges duplicates here)
    if (Array.isArray(req.rawHeaders)) {
      const raw = [];
      for (let i = 0; i < req.rawHeaders.length; i += 2) {
        if (String(req.rawHeaders[i]).toLowerCase() !== PEER_HEADER) raw.push(req.rawHeaders[i], req.rawHeaders[i + 1]);
      }
      raw.push(PEER_HEADER, value);
      req.rawHeaders = raw;
    }
    return value;
  };
}
