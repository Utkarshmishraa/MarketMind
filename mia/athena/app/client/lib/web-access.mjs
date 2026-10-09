// T-231 / R-075: home Wi-Fi access behind a login screen.
//
// The PC keeps today's behaviour: requests that reach Next directly on 127.0.0.1:3000 are trusted as before.
// The phone reaches MIA only through the LAN gateway (scripts/lan-gateway.mjs, 127.0.0.1:3001), which a Windows
// port proxy forwards from <LAN IP>:3000. The port proxy hides the phone's address (every connection arrives
// from 127.0.0.1), so the gateway marks each request with GATEWAY_HEADER and this module gates every marked
// request: allowed Host, valid session cookie, same-site writes. A LAN client cannot remove the mark: the
// gateway overwrites it and Next is not reachable from the LAN except through the gateway.
//
// Edge-safe: Web Crypto only (the middleware runs in the Edge runtime). Configuration comes from the
// environment of the mia-client unit (EnvironmentFile=-/etc/mia/web-access.env, written by web-access.sh):
//   MIA_WEB_ACCESS=on|off, MIA_WEB_ALLOWED_HOSTS=192.168.1.20[,pc.lan], MIA_WEB_SESSION_SECRET=<hex>,
//   MIA_WEB_SESSION_HOURS=12
export const GATEWAY_HEADER = 'x-mia-lan-gateway';
export const SESSION_COOKIE = 'mia_session';
export const LOOPBACK_ORIGIN = 'http://127.0.0.1:3000';
export const MIRRORED_LAN_PORT = 3010;
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);
const MIN_SECRET_LENGTH = 32;

const truthy = (value) => ['1', 'on', 'true', 'yes'].includes(String(value || '').trim().toLowerCase());
const list = (value) => String(value || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);

export function hostname(hostHeader) {
  const host = String(hostHeader || '').trim().toLowerCase();
  if (host.startsWith('[')) return host.split(']')[0] + ']';
  return host.split(':')[0];
}

export function webAccessConfig(env = process.env) {
  const secret = String(env.MIA_WEB_SESSION_SECRET || '');
  const hours = Number(env.MIA_WEB_SESSION_HOURS || 12);
  const allowedHosts = new Set(list(env.MIA_WEB_ALLOWED_HOSTS).map(hostname));
  return {
    // Access is on only when it is switched on AND fully configured: a missing secret or host list keeps it off.
    enabled: truthy(env.MIA_WEB_ACCESS) && secret.length >= MIN_SECRET_LENGTH && allowedHosts.size > 0,
    allowedHosts,
    secret,
    sessionSeconds: Math.round((Number.isFinite(hours) && hours > 0 ? Math.min(hours, 24 * 30) : 12) * 3600),
    hostGuard: truthy(env.MIA_HOST_GUARD),
    // T-290 / S1: phone sessions are read-only while the Wi-Fi leg is plain HTTP. MIA_WEB_PHONE_WRITES=allow lifts it
    // (also lifted per request when the gateway reports https, i.e. once TLS exists).
    phoneReadOnly: String(env.MIA_WEB_PHONE_WRITES || '').trim().toLowerCase() !== 'allow',
  };
}

/** Origins the T-214 cross-site guard accepts: loopback, MIA_ALLOWED_ORIGINS and, only while access is on, the LAN hosts. */
export function lanOrigins(config) {
  if (!config?.enabled) return [];
  // T-380: :3010 is the gateway's own port under WSL mirrored networking (no Windows port proxy on :3000).
  return [...config.allowedHosts].flatMap(h => [`http://${h}:3000`, `https://${h}:3000`, `http://${h}:${MIRRORED_LAN_PORT}`]);
}

export const isGatewayRequest = (headers) => headers.get(GATEWAY_HEADER) === '1';

/** Host allow-list. Gateway (LAN) requests: configured LAN hosts only. Direct requests: unchanged unless MIA_HOST_GUARD is on. */
export function hostRefusal(hostHeader, { remote, config }) {
  const name = hostname(hostHeader);
  if (remote) return name && config.allowedHosts.has(name) ? null : `host ${name || '(none)'} is not an allowed LAN host`;
  if (!config.hostGuard || !hostHeader) return null;
  return LOOPBACK_HOSTS.has(name) || (config.enabled && config.allowedHosts.has(name)) ? null : `host ${name} not allowed`;
}

// ---- signed session token: base64url(JSON payload) + '.' + base64url(HMAC-SHA256(payload)) ----
const enc = new TextEncoder();
function b64url(bytes) {
  let s = '';
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
function fromB64url(text) {
  const s = atob(String(text).replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((String(text).length + 3) % 4));
  return Uint8Array.from(s, c => c.charCodeAt(0));
}
async function hmac(secret, data) {
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', key, enc.encode(data)));
}
function sameBytes(a, b) {
  if (a.length !== b.length) return false;   // callers compare fixed-length HMAC-SHA256 outputs only
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

export async function signSession(secret, { now = Date.now(), seconds }) {
  const nonce = b64url(crypto.getRandomValues(new Uint8Array(12)));
  const payload = b64url(enc.encode(JSON.stringify({ v: 1, iat: Math.floor(now / 1000), exp: Math.floor(now / 1000) + seconds, n: nonce })));
  return `${payload}.${b64url(await hmac(secret, payload))}`;
}

/** Returns the payload of a valid, unexpired token, otherwise null. Never throws. */
export async function verifySession(token, secret, now = Date.now()) {
  try {
    if (!token || !secret) return null;
    const [payload, sig, extra] = String(token).split('.');
    if (!payload || !sig || extra !== undefined) return null;
    if (!sameBytes(fromB64url(sig), await hmac(secret, payload))) return null;
    const data = JSON.parse(new TextDecoder().decode(fromB64url(payload)));
    if (data?.v !== 1 || !Number.isFinite(data.exp) || data.exp * 1000 <= now) return null;
    return data;
  } catch {
    return null;
  }
}

export function sessionCookie(token, { seconds, secure }) {
  return `${SESSION_COOKIE}=${token}; Path=/; Max-Age=${seconds}; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}
export function clearedSessionCookie({ secure } = {}) {
  return `${SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}

// ---- request classification for the gate ----
// Paths a LAN client may open without a session: the login page and its API, and Next's static assets.
// T-480: the home-screen manifest and its icon hold nothing private; the login screen needs them to install.
const PUBLIC_PATHS = [/^\/icon\.svg$/, /^\/manifest\.webmanifest$/, /^\/login\/?$/, /^\/api\/web-access\/(login|logout)$/, /^\/_next\/static\//, /^\/favicon\.ico$/];
// Paths that answer data (401 JSON) rather than a page (redirect to /login).
const DATA_PATHS = /^\/(api|mia-backend|_next\/data|documentation)(\/|$)|\.(js|css|json|map|md)$/;
// Paths Next proxies to an internal service (next.config.js rewrites): their Origin is rewritten for the backend.
const PROXIED_PATHS = /^\/(mia-backend|orchestrator-ui|documentation)(\/|$)|^\/api\/(orchestrator|operations|market|providers)(\/|$)|^\/[a-z-]+\.(js|css)$/;

// T-400.1 / review M6: account balances are for this PC only. Refused for every LAN request, logged in or not,
// because the Wi-Fi leg is plain HTTP. Matched on a normalised path (decoded, case-folded, repeated and trailing
// slashes removed) so an encoded or re-cased spelling cannot slip past and still reach Athena through the rewrite.
//
// T-397 must-fix 1: credentials and account data are refused for EVERY request marked by the LAN gateway, whatever
// the scheme (HTTP or HTTPS) and whatever MIA_WEB_PHONE_WRITES says, logged in or not. A server rule, not a UI
// promise. Each Athena route is reachable under two spellings: the browser's same-origin proxy /mia-backend/athena/...
// (next.config.js rewrite) and this app's own route handlers /api/... (which refuse it themselves as well).
const BALANCES = 'Account balances are available on this PC only';
const KITE = 'Kite credentials, login and connection checks are available on this PC only';
const ACCOUNTS = 'Broker accounts and holdings imports are changed on this PC only';
const COMPUTE = 'Backtests, knowledge sync, ban-list loads and maintenance jobs run on this PC only';
const LAN_DENIED_ROUTES = [
  // [path below the Athena prefix, which methods ('any' | 'write'), reason]
  [/^\/broker\/kite\/margins$/, 'any', BALANCES],
  // Key and secret save, OAuth login redirect, request-token exchange (complete / connect), disconnect, permission
  // diagnostics and the ticker start: the whole Kite connection lives on the desk PC.
  [/^\/broker\/kite\/(credentials|login|complete|connect|disconnect|diagnostics|ws-start)$/, 'any', KITE],
  // MCP broker accounts: add, activate, edit, remove (the read-only list stays, it holds nicknames only).
  [/^\/broker\/(accounts(\/.*)?|active)$/, 'write', ACCOUNTS],
  // Holdings imports: manual import, MCP sync and the CSV import.
  [/^\/zerodha\/holdings\/(import|sync)$/, 'write', ACCOUNTS],
  [/^\/zerodha\/portfolio\/[^/]+\/import-csv$/, 'write', ACCOUNTS],
  // T-464 (T-399 MF6, T-403 MF3): heavy compute and maintenance writes run from the desk PC only.
  [/^\/(wealth\/)?backtest\/.+$/, 'write', COMPUTE],   // run, calibrate, profile activate / restore
  [/^\/knowledge\/sync$/, 'write', COMPUTE],
  [/^\/ledger-maintenance(\/.*)?$/, 'write', COMPUTE],
];
// T-464: the same rule for the Orchestrator's maintenance writes (ban-list load and fetch, the daily performance
// batch, the operations batch probe), under the browser proxy spelling and the direct /api/... spelling.
const ORCH_PREFIX = /^(?:\/mia-backend\/orchestrator)?(\/api\/(?:orchestrator|operations)\/.*)$/;
const LAN_DENIED_ORCH_WRITES = [
  /^\/api\/orchestrator\/ban-list(\/(fetch|attempts))?$/,
  /^\/api\/orchestrator\/batch\/daily$/,
  /^\/api\/operations\/batch$/,
];
const ATHENA_PREFIX = /^\/(?:mia-backend\/athena|api)(\/.*)$/;
// Pages that only make sense on the desk PC: the Kite callback consumes a request token.
const LAN_DENIED_PAGES = [[/^\/kite-callback$/, KITE]];

function normalisedPath(pathname) {
  let path = String(pathname || '');
  for (let i = 0; i < 3 && path.includes('%'); i++) {
    try { path = decodeURIComponent(path); } catch { return null; }
  }
  return path.replace(/\\/g, '/').replace(/\/{2,}/g, '/').replace(/\/+$/, '').toLowerCase();
}

/**
 * The refusal reason when a LAN (phone) request must never reach this path with this method, otherwise null.
 * An undecodable path counts as denied.
 */
export function lanDenialReason(pathname, method = 'GET') {
  const path = normalisedPath(pathname);
  if (path === null) return 'Refused: the address could not be read';
  const write = !SAFE.has(String(method || 'GET').toUpperCase());
  const page = LAN_DENIED_PAGES.find(([re]) => re.test(path));
  if (page) return page[1];
  const orch = ORCH_PREFIX.exec(path)?.[1];
  if (orch && write && LAN_DENIED_ORCH_WRITES.some(re => re.test(orch))) return COMPUTE;
  const inner = ATHENA_PREFIX.exec(path)?.[1];
  if (!inner) return null;
  const hit = LAN_DENIED_ROUTES.find(([re, methods]) => re.test(inner) && (methods === 'any' || write));
  return hit ? hit[2] : null;
}

/** True when a LAN (phone) request must never reach this path (any method). */
export function isLanDeniedPath(pathname, method = 'GET') {
  return lanDenialReason(pathname, method) !== null;
}

/**
 * Defence in depth for this app's own route handlers (the middleware refuses first): a 403 Response when the request
 * came through the LAN gateway, otherwise null. The middleware keeps the gateway mark on /api/* routes it does not
 * proxy, so a handler can see it.
 */
export function lanRouteRefusal(request, reason = KITE) {
  const headers = request?.headers;
  if (!headers || typeof headers.get !== 'function' || !isGatewayRequest(headers)) return null;
  return new Response(JSON.stringify({ detail: reason }), {
    status: 403, headers: { 'content-type': 'application/json', 'cache-control': 'no-store' },
  });
}
export const LAN_REFUSAL = { BALANCES, KITE, ACCOUNTS, COMPUTE };

export const isPublicPath = (pathname) => PUBLIC_PATHS.some(re => re.test(pathname));
export const isDataPath = (pathname) => DATA_PATHS.test(pathname);
export const isProxiedPath = (pathname) => PROXIED_PATHS.test(pathname);

function readCookie(cookieHeader, name) {
  for (const part of String(cookieHeader || '').split(';')) {
    const [key, ...rest] = part.trim().split('=');
    if (key === name) return rest.join('=');
  }
  return '';
}

/**
 * Decision for one request that arrived through the LAN gateway (no I/O; unit-tested).
 * Returns {action: 'next'} | {action: 'deny', status, reason} | {action: 'login', reason}.
 * `crossSite` is the T-214 check (lib/cross-site.js) evaluated by the caller with the LAN origins allowed.
 */
export async function gateRemoteRequest({ pathname, method, headers }, config, crossSite, now = Date.now()) {
  if (!config.enabled) return { action: 'deny', status: 403, reason: 'Phone access is switched off on this PC' };
  const hostProblem = hostRefusal(headers.get('host'), { remote: true, config });
  if (hostProblem) return { action: 'deny', status: 403, reason: hostProblem };
  // Live sockets (portfolio, scan status) are not offered on the LAN: the gateway refuses them too.
  if (String(headers.get('upgrade') || '').toLowerCase() === 'websocket') {
    return { action: 'deny', status: 403, reason: 'WebSockets are not available over home Wi-Fi' };
  }
  // T-400.1 / T-397: before the scheme, read-only and session checks, so HTTPS or a valid login never lifts it.
  const lanDenied = lanDenialReason(pathname, method);
  if (lanDenied) return { action: 'deny', status: 403, reason: lanDenied };
  if (!SAFE.has(String(method || 'GET').toUpperCase()) && crossSite) return { action: 'deny', status: 403, reason: crossSite };
  if (isPublicPath(pathname)) return { action: 'next' };
  if (config.phoneReadOnly && !SAFE.has(String(method || 'GET').toUpperCase()) && headers.get('x-forwarded-proto') !== 'https') {
    return { action: 'deny', status: 403, reason: 'Phone access is read-only until HTTPS is set up: approve and change things on the PC' };
  }
  const session = await verifySession(readCookie(headers.get('cookie'), SESSION_COOKIE), config.secret, now);
  if (session) return { action: 'next' };
  return isDataPath(pathname) ? { action: 'deny', status: 401, reason: 'Login required' } : { action: 'login', reason: 'Login required' };
}

/** Safe post-login destination: a local path only (never another site). */
export function safeNextPath(value) {
  const path = String(value || '');
  return /^\/(?![/\\])[^\s]*$/.test(path) && !path.startsWith('/login') && !path.startsWith('/api/') ? path : '/dashboard';
}
