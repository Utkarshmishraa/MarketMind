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
// T-381: the gateway reports the connecting socket's address (overwrites anything the client sent).
export const CLIENT_IP_HEADER = 'x-mia-client-ip';
export const SESSION_COOKIE = 'mia_session';
// T-381 device approval: a random device id (set once, kept for a year) and, once the owner approved the
// device on the PC, a signed token bound to the pairing record (HMAC with the session secret).
export const DEVICE_ID_COOKIE = 'mia_device_id';
export const DEVICE_COOKIE = 'mia_device';
export const DEVICE_ID_SECONDS = 365 * 24 * 3600;
export const DEVICE_PAGE = '/device';
// The owner-only device routes (list, approve, revoke): never through the gateway, whatever the session.
const DEVICE_ADMIN_PATH = /^\/api\/web-access\/devices(\/|$)/;
// Reachable with a session but without an approved device: the pending-device page and its status API.
const DEVICE_PATHS = [/^\/device\/?$/, /^\/api\/web-access\/device$/];
export const LOOPBACK_ORIGIN = 'http://127.0.0.1:3000';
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
    // T-381: a remote device must be approved on the PC (pairing code) before it sees anything past the login.
    // MIA_WEB_DEVICE_APPROVAL=off switches the check off (not recommended).
    deviceApproval: String(env.MIA_WEB_DEVICE_APPROVAL || 'on').trim().toLowerCase() !== 'off',
  };
}

/** Origins the T-214 cross-site guard accepts: loopback, MIA_ALLOWED_ORIGINS and, only while access is on, the LAN hosts. */
export function lanOrigins(config) {
  if (!config?.enabled) return [];
  return [...config.allowedHosts].flatMap(h => [`http://${h}:3000`, `https://${h}:3000`]);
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

// ---- T-381 device approval token: same format, payload {v:1, t:'device', d:<id_hash>, iat, exp} ----
/** `idHash` is the SHA-256 hex of the device id cookie (the store never holds the cookie value itself). */
export async function signDeviceToken(secret, { idHash, now = Date.now(), expiresAt }) {
  const exp = Math.floor(new Date(expiresAt).getTime() / 1000);
  const payload = b64url(enc.encode(JSON.stringify({ v: 1, t: 'device', d: String(idHash), iat: Math.floor(now / 1000), exp })));
  return `${payload}.${b64url(await hmac(secret, payload))}`;
}

/** Returns the payload of a valid, unexpired device token (and never a session token), otherwise null. */
export async function verifyDeviceToken(token, secret, now = Date.now()) {
  const data = await verifySession(token, secret, now);
  return data && data.t === 'device' && typeof data.d === 'string' && data.d.length >= 16 ? data : null;
}

/** Unsigned payload of a token, for the gateway's revocation check (it has no secret; the signature is checked by Next). */
export function peekTokenPayload(token) {
  try {
    const [payload] = String(token || '').split('.');
    return payload ? JSON.parse(new TextDecoder().decode(fromB64url(payload))) : null;
  } catch {
    return null;
  }
}

export function deviceIdCookie(id, { secure } = {}) {
  return `${DEVICE_ID_COOKIE}=${id}; Path=/; Max-Age=${DEVICE_ID_SECONDS}; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}
export function deviceCookie(token, { seconds, secure }) {
  return `${DEVICE_COOKIE}=${token}; Path=/; Max-Age=${Math.max(0, Math.floor(seconds))}; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}
export function clearedDeviceCookie({ secure } = {}) {
  return `${DEVICE_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}

export const isDeviceAdminPath = (pathname) => DEVICE_ADMIN_PATH.test(pathname);
export const isDevicePath = (pathname) => DEVICE_PATHS.some(re => re.test(pathname));

export function sessionCookie(token, { seconds, secure }) {
  return `${SESSION_COOKIE}=${token}; Path=/; Max-Age=${seconds}; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}
export function clearedSessionCookie({ secure } = {}) {
  return `${SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict${secure ? '; Secure' : ''}`;
}

// ---- request classification for the gate ----
// Paths a LAN client may open without a session: the login page and its API, and Next's static assets.
const PUBLIC_PATHS = [/^\/login\/?$/, /^\/api\/web-access\/(login|logout)$/, /^\/_next\/static\//, /^\/favicon\.ico$/];
// Paths that answer data (401 JSON) rather than a page (redirect to /login).
const DATA_PATHS = /^\/(api|mia-backend|_next\/data|documentation)(\/|$)|\.(js|css|json|map|md)$/;
// Paths Next proxies to an internal service (next.config.js rewrites): their Origin is rewritten for the backend.
const PROXIED_PATHS = /^\/(mia-backend|orchestrator-ui|documentation)(\/|$)|^\/api\/(orchestrator|operations|market|providers)(\/|$)|^\/[a-z-]+\.(js|css)$/;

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
 * Returns {action: 'next'} | {action: 'deny', status, reason} | {action: 'login', reason} |
 * {action: 'device', reason} (T-381: logged in, but this device is not approved yet -> pending-device page).
 * `crossSite` is the T-214 check (lib/cross-site.js) evaluated by the caller with the LAN origins allowed.
 */
export async function gateRemoteRequest({ pathname, method, headers }, config, crossSite, now = Date.now()) {
  if (!config.enabled) return { action: 'deny', status: 403, reason: 'Phone access is switched off on this PC' };
  const hostProblem = hostRefusal(headers.get('host'), { remote: true, config });
  if (hostProblem) return { action: 'deny', status: 403, reason: hostProblem };
  // T-381: a remote device can never list, approve or revoke devices, logged in or not (PC only).
  if (isDeviceAdminPath(pathname)) return { action: 'deny', status: 403, reason: 'Devices are approved on the PC only' };
  // Live sockets (portfolio, scan status) are not offered on the LAN: the gateway refuses them too.
  if (String(headers.get('upgrade') || '').toLowerCase() === 'websocket') {
    return { action: 'deny', status: 403, reason: 'WebSockets are not available over home Wi-Fi' };
  }
  if (!SAFE.has(String(method || 'GET').toUpperCase()) && crossSite) return { action: 'deny', status: 403, reason: crossSite };
  if (isPublicPath(pathname)) return { action: 'next' };
  if (config.phoneReadOnly && !SAFE.has(String(method || 'GET').toUpperCase()) && headers.get('x-forwarded-proto') !== 'https') {
    return { action: 'deny', status: 403, reason: 'Phone access is read-only until HTTPS is set up: approve and change things on the PC' };
  }
  const cookies = headers.get('cookie');
  const session = await verifySession(readCookie(cookies, SESSION_COOKIE), config.secret, now);
  if (!session) return isDataPath(pathname) ? { action: 'deny', status: 401, reason: 'Login required' } : { action: 'login', reason: 'Login required' };
  // T-381: after the passcode, the device itself must have been approved on the PC (signed, expiring token).
  // Read-only (above) stays in force whatever the approval says.
  if (!config.deviceApproval || isDevicePath(pathname)) return { action: 'next' };
  const device = await verifyDeviceToken(readCookie(cookies, DEVICE_COOKIE), config.secret, now);
  if (device) return { action: 'next' };
  return isDataPath(pathname)
    ? { action: 'deny', status: 403, reason: 'This device is not approved yet: approve its pairing code on the PC (MarketMind Tools > lan-approve)' }
    : { action: 'device', reason: 'Device approval required' };
}

/** Safe post-login destination: a local path only (never another site). */
export function safeNextPath(value) {
  const path = String(value || '');
  return /^\/(?![/\\])[^\s]*$/.test(path) && !path.startsWith('/login') && !path.startsWith(DEVICE_PAGE) && !path.startsWith('/api/') ? path : '/dashboard';
}
