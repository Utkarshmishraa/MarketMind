// T-231 / R-075 / T-380: the only way into MIA from the home network (LAN access).
//
//   phone / other PC -> <LAN IP>:3000 (Windows port proxy, Private network, firewall rule) -> this gateway (WSL)
//         -> 127.0.0.1:3000 (Next, unchanged for the PC)
//
// T-380 mirrored mode: MIA_LAN_GATEWAY_BIND=<LAN IP> + MIA_LAN_GATEWAY_BIND_PORT=3010 (no Windows port proxy).
// The gateway always listens on 127.0.0.1:3001. When Windows cannot reach WSL's loopback (localhost forwarding off
// or broken after a WSL restart), Set-PhoneAccess.ps1 falls back to the WSL VM address and web-access.sh sets
// MIA_LAN_GATEWAY_BIND to that address (a private 172.16/12 NAT address that only this PC can reach). The gateway
// refuses to bind 0.0.0.0, a public address or anything that is not RFC 1918.
//
// The Windows port proxy hides the client's address, so Next cannot tell a LAN request from the PC by its source.
// This gateway marks every request it forwards (x-mia-lan-gateway: 1, any value the client sent is overwritten);
// middleware.js then requires the login, an allowed Host and same-site writes for marked requests, and refuses
// writes while the Wi-Fi leg is plain HTTP (T-290 read-only). Responses carry X-MIA-Access: read-only.
// WebSocket upgrades are refused. Server-Sent Events are forwarded uncompressed and unbuffered.
//
// T-380 traffic monitor: one JSON line per minute (requests per path class) on stdout (journald, the existing log
// stream of this unit), a WARNING line when a minute exceeds MIA_WEB_RATE_ALERT_PER_MIN (default 300), and at most
// MIA_WEB_MAX_SESSIONS (default 5) distinct logged-in sessions active in 15 minutes. Logs never contain cookies,
// queries or bodies (sessions are counted by a truncated SHA-256 of the cookie, kept in memory only).
import crypto from 'node:crypto';
import http from 'node:http';
import { pathToFileURL } from 'node:url';
import { GATEWAY_HEADER, SESSION_COOKIE } from '../lib/web-access.mjs';

const HOP_BY_HOP = ['connection', 'keep-alive', 'proxy-connection', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'proxy-authorization', 'proxy-authenticate'];
export const ACCESS_HEADER = 'x-mia-access';

/** Headers for the upstream request: hop-by-hop removed, the gateway mark set, no compression for event streams. */
export function upstreamHeaders(incoming) {
  const headers = { ...incoming };
  for (const name of Object.keys(headers)) {
    const lower = name.toLowerCase();
    if (HOP_BY_HOP.includes(lower) || lower.startsWith('x-mia-') || lower === 'x-forwarded-for' || lower === 'forwarded') delete headers[name];
  }
  headers[GATEWAY_HEADER] = '1';
  headers['x-forwarded-proto'] = 'http';
  // Next compresses responses; gzip would hold Server-Sent Events back until a buffer fills.
  if (String(incoming.accept || '').includes('text/event-stream')) delete headers['accept-encoding'];
  return headers;
}

/** RFC 1918 IPv4 only (never 0.0.0.0, loopback-other-than-127.0.0.1, link-local or public). */
export function isPrivateBindAddress(address) {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(String(address || '').trim());
  if (!m) return false;
  const [a, b, c, d] = m.slice(1).map(Number);
  if ([a, b, c, d].some((o) => o > 255)) return false;
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

/** Addresses to listen on: always 127.0.0.1, plus the optional WSL VM address when it is private. */
export function bindAddresses(extra) {
  const list = ['127.0.0.1'];
  const value = String(extra || '').trim();
  if (value && isPrivateBindAddress(value) && !list.includes(value)) list.push(value);
  return list;
}

/**
 * T-380 mirrored mode: [{address, port}] to listen on. 127.0.0.1 always uses `port`; the optional private extra
 * address uses `extraPort` (3010 under WSL mirrored networking: the phone opens <LAN IP>:3010 directly, no Windows
 * port proxy, never the host's :3000 that WSL's Next.js shares) or `port` when not given. Only 3010/3001 are accepted for the extra port.
 */
export function listenPlan(extra, port = 3001, extraPort = '') {
  const ep = Number(extraPort);
  const second = ep === 3010 || ep === 3001 ? ep : port;
  return bindAddresses(extra).map((address) => ({ address, port: address === '127.0.0.1' ? port : second }));
}

export function pathClass(pathname, accept = '') {
  const p = String(pathname || '/').split('?')[0];
  if (String(accept).includes('text/event-stream') || /\/(events|stream)(\/|$)/.test(p)) return 'events';
  if (p.startsWith('/_next/') || /\.(js|css|png|svg|ico|woff2?|map|webmanifest)$/.test(p)) return 'static';
  if (p === '/login' || p.startsWith('/api/web-access') || p === '/logout') return 'login';
  if (p.startsWith('/api/') || p.startsWith('/orchestrator-api/')) return 'api';
  return 'page';
}

function readCookie(header, name) {
  for (const part of String(header || '').split(';')) {
    const i = part.indexOf('=');
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return '';
}

/** Per-minute counters, rate alert and the concurrent-session cap. Pure apart from the injected clock and log. */
export function createTrafficMonitor({
  now = () => Date.now(), log = () => {}, alertPerMinute = 300, maxSessions = 5, sessionWindowMs = 15 * 60 * 1000,
} = {}) {
  let minute = Math.floor(now() / 60000);
  let counts = {};
  let total = 0;
  let alerted = false;
  const sessions = new Map();   // sha256 prefix -> last seen ms

  function flush(force = false) {
    const current = Math.floor(now() / 60000);
    if (!force && current === minute) return null;
    let line = null;
    if (total > 0) {
      line = { event: 'mia-lan-gateway-traffic', minute: new Date(minute * 60000).toISOString(), total, by_class: counts, sessions: sessions.size };
      log(JSON.stringify(line));
    }
    minute = current; counts = {}; total = 0; alerted = false;
    return line;
  }

  function prune(t) { for (const [k, seen] of sessions) if (t - seen > sessionWindowMs) sessions.delete(k); }

  /** Returns { allow: true } or { allow: false, status, reason }. */
  function record({ pathname, accept, cookie }) {
    flush();
    const cls = pathClass(pathname, accept);
    counts[cls] = (counts[cls] || 0) + 1;
    total += 1;
    if (total > alertPerMinute && !alerted) {
      alerted = true;
      log(JSON.stringify({ level: 'WARNING', event: 'mia-lan-gateway-rate-alert', total, threshold: alertPerMinute, minute: new Date(minute * 60000).toISOString() }));
    }
    const token = readCookie(cookie, SESSION_COOKIE);
    if (!token) return { allow: true };
    const t = now();
    prune(t);
    const key = crypto.createHash('sha256').update(token).digest('hex').slice(0, 16);
    if (!sessions.has(key) && sessions.size >= maxSessions) {
      log(JSON.stringify({ level: 'WARNING', event: 'mia-lan-gateway-session-cap', active: sessions.size, max: maxSessions }));
      return { allow: false, status: 429, reason: `Too many devices logged in (max ${maxSessions}). Log out on another device or wait 15 minutes.` };
    }
    sessions.set(key, t);
    return { allow: true };
  }

  return { record, flush, get sessionCount() { return sessions.size; } };
}

export function createGateway({
  upstreamHost = '127.0.0.1', upstreamPort = 3000, log = () => {}, monitor = createTrafficMonitor({ log }), readOnly = true,
} = {}) {
  const server = http.createServer((req, res) => {
    if (req.method === 'GET' && req.url === '/_mia/health') {
      res.writeHead(204, { [ACCESS_HEADER]: readOnly ? 'read-only' : 'remote', 'cache-control': 'no-store' });
      res.end();
      return;
    }
    const verdict = monitor.record({ pathname: req.url, accept: req.headers.accept, cookie: req.headers.cookie });
    if (!verdict.allow) {
      res.writeHead(verdict.status, { 'content-type': 'text/plain; charset=utf-8', [ACCESS_HEADER]: readOnly ? 'read-only' : 'remote' });
      res.end(verdict.reason);
      req.resume();
      return;
    }
    const upstream = http.request({
      host: upstreamHost, port: upstreamPort, method: req.method, path: req.url, headers: upstreamHeaders(req.headers),
    }, (answer) => {
      const headers = { ...answer.headers };
      for (const name of HOP_BY_HOP) delete headers[name];
      headers[ACCESS_HEADER] = readOnly ? 'read-only' : 'remote';
      res.writeHead(answer.statusCode || 502, headers);
      if (String(answer.headers['content-type'] || '').includes('text/event-stream')) res.flushHeaders();
      answer.pipe(res);
    });
    upstream.on('error', (err) => {
      log(`upstream error for ${req.method} ${String(req.url).split('?')[0]}: ${err.code || err.message}`);
      if (!res.headersSent) res.writeHead(502, { 'content-type': 'text/plain; charset=utf-8' });
      res.end('MIA web client unavailable');
    });
    res.on('close', () => upstream.destroy());
    req.pipe(upstream);
  });
  server.on('upgrade', (req, socket) => {
    socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
  });
  server.on('clientError', (err, socket) => socket.end('HTTP/1.1 400 Bad Request\r\n\r\n'));
  // Long-lived event streams must not be cut by the default 5-minute request timeout.
  server.requestTimeout = 0;
  server.headersTimeout = 30000;
  return server;
}

const positive = (value, fallback) => { const n = Number(value); return Number.isFinite(n) && n > 0 ? Math.floor(n) : fallback; };

if (import.meta.url === pathToFileURL(process.argv[1] || '').href) {
  const port = Number(process.env.MIA_LAN_GATEWAY_PORT || 3001);
  const upstreamPort = Number(process.env.MIA_CLIENT_PORT || 3000);
  const log = (message) => console.log(message.startsWith('{') ? message : `[mia-lan-gateway] ${message}`);
  const monitor = createTrafficMonitor({
    log, alertPerMinute: positive(process.env.MIA_WEB_RATE_ALERT_PER_MIN, 300), maxSessions: positive(process.env.MIA_WEB_MAX_SESSIONS, 5),
  });
  setInterval(() => monitor.flush(), 5000).unref();
  const readOnly = String(process.env.MIA_WEB_PHONE_WRITES || '').trim().toLowerCase() !== 'allow';
  const extra = process.env.MIA_LAN_GATEWAY_BIND || '';
  if (extra && !isPrivateBindAddress(extra)) log(`refusing MIA_LAN_GATEWAY_BIND=${extra}: only a private (RFC 1918) address is allowed`);
  for (const { address, port: p } of listenPlan(extra, port, process.env.MIA_LAN_GATEWAY_BIND_PORT || '')) {
    const server = createGateway({ upstreamHost: process.env.MIA_CLIENT_HOST || '127.0.0.1', upstreamPort, log, monitor, readOnly });
    server.on('error', (err) => log(`cannot listen on ${address}:${p}: ${err.code || err.message}`));
    server.listen(p, address, () => log(`listening on ${address}:${p} -> 127.0.0.1:${upstreamPort} (${readOnly ? 'read-only' : 'writes allowed'})`));
  }
}
