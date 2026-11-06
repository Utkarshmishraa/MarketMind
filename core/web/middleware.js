import { NextResponse } from 'next/server';
import { allowedOrigins, crossSiteRefusal } from './lib/cross-site';
import { accessRole, trustedWriter, hostRefusal, LOOPBACK_WRITE_HEADER } from './lib/host-guard';
import { testerPageAllowed } from './components/shell/nav';
import { serviceWritePath, viewOnlyRefused } from './lib/service-write-routes';
// T-1575: the proxied paths come from the one route table (lib/front-door-routes.json)
import { isProxiedPath } from './lib/front-door.cjs';
import { OWNER_READ_HEADER, PRIVATE_LINE, canonicalPath, privateReadRefused, privateStripPath, seesOwnerTrades } from './lib/owner-private.mjs';

const LOOPBACK_ORIGIN = 'http://127.0.0.1:3000';

function refuse(status, detail) {
  return NextResponse.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });
}

// T-1917: what a tester may not read besides other pages: the Development board and the Kite login / credential handlers
const TESTER_REFUSED_API = /^\/api\/(?:development|kite\/(?:credentials|login))(?:\/|$)/;
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);
const NOT_AVAILABLE = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
  + '<title>Not available · MarketMind</title></head><body style="font-family:system-ui,sans-serif;margin:2rem">'
  + '<h1>Not available on this screen</h1><p>This page is not part of the test view.</p><p><a href="/dashboard">Go to the Dashboard</a></p></body></html>';

/** A tester's refused request (every write; a page outside the seven; the refused APIs), else null. Assets and the
 *  read APIs the seven pages use pass. */
function testerRefusal(method, pathname, search) {
  if (!SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return refuse(403, 'View only from this device');
  if (TESTER_REFUSED_API.test(canonicalPath(pathname) ?? '/api/development')) return refuse(403, 'Not available on this screen');
  const page = !pathname.startsWith('/api/') && !pathname.startsWith('/_next/') && !isProxiedPath(pathname)
    && !/\.[a-z0-9]+$/i.test(pathname);
  if (!page || testerPageAllowed(pathname, search)) return null;
  return new NextResponse(NOT_AVAILABLE, { status: 403, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

export async function middleware(request) {
  const { pathname } = request.nextUrl;
  const hostProblem = hostRefusal(request.headers.get('host'));
  if (hostProblem) return refuse(403, `Refused: ${hostProblem}`);

  const crossSite = crossSiteRefusal({
    method: request.method,
    origin: request.headers.get('origin'),
    secFetchSite: request.headers.get('sec-fetch-site'),
    host: request.headers.get('host'),
  }, allowedOrigins());
  // T-367: the proxied backend paths too, BEFORE the Origin rewrite below; otherwise a foreign Origin would be
  // replaced by the loopback one and the backend's own Origin check could no longer see it.
  if ((pathname.startsWith('/api/') || isProxiedPath(pathname)) && crossSite) return refuse(403, `Refused: ${crossSite}`);
  // T-1917: a tester (a Tailscale login that is not the owner's) sees seven pages and writes nothing
  if (accessRole(request.headers) === 'tester') {
    const testerProblem = testerRefusal(request.method, pathname, request.nextUrl.search);
    if (testerProblem) return testerProblem;
  }
  // T-1981 (owner 26 Oct): the owner's trades and P&L only for the owner (an unknown role is not the owner: fail closed);
  // a personal read is refused, a mixed decisions read is served stripped (lib/owner-private.mjs)
  if (!seesOwnerTrades(accessRole(request.headers)) && SAFE_METHODS.has(String(request.method || 'GET').toUpperCase())) {
    if (privateReadRefused(pathname)) {
      return NextResponse.json({ detail: PRIVATE_LINE, private: true }, { status: 403, headers: { 'Cache-Control': 'no-store' } });
    }
    const stripPath = privateStripPath(pathname);
    if (stripPath) {
      const target = request.nextUrl.clone();
      target.pathname = stripPath;
      const headers = new Headers(request.headers);
      headers.delete(LOOPBACK_WRITE_HEADER);
      headers.delete('x-marketmind-service-token');
      headers.delete(OWNER_READ_HEADER);
      return NextResponse.rewrite(target, { request: { headers } });
    }
  }
  // T-1768: only the owner writes; any other screen is view only (the Desk's read-only rule, server-side)
  if (viewOnlyRefused(request.method, pathname) && !trustedWriter(request.headers)) {
    return refuse(403, 'View only from this device');
  }

  // Backends only accept loopback origins. The browser request has already passed the same-origin check;
  // rewrite the origin on same-origin service proxies while retaining the backend's existing protections.
  const headers = new Headers(request.headers);
  // T-1768: only the web server's write proxy sets the loopback marker; a browser copy never gets past here
  // T-3045: the owner-read mark likewise; set below only for the owner on a proxied read
  const forged = headers.has(LOOPBACK_WRITE_HEADER) || headers.has(OWNER_READ_HEADER);
  headers.delete(LOOPBACK_WRITE_HEADER);
  headers.delete(OWNER_READ_HEADER);
  if (isProxiedPath(pathname)) {
    if (headers.get('origin')) headers.set('origin', LOOPBACK_ORIGIN);
    headers.delete('x-marketmind-service-token');   // T-1190: only the Next.js server sets it, never the browser
    if (seesOwnerTrades(accessRole(request.headers))) headers.set(OWNER_READ_HEADER, '1');
    // T-1190: a write goes to the Node route that attaches the service token server-side (lib/service-write-routes.js)
    const writePath = serviceWritePath(request.method, pathname);
    if (writePath) {
      const target = request.nextUrl.clone();
      target.pathname = writePath;
      return NextResponse.rewrite(target, { request: { headers } });
    }
    return NextResponse.next({ request: { headers } });
  }
  return forged ? NextResponse.next({ request: { headers } }) : NextResponse.next();
}

export const config = { matcher: ['/((?!_next/static|_next/image).*)'] };
