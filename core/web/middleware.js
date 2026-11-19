import { NextResponse } from 'next/server';
import { allowedOrigins, crossSiteRefusal } from './lib/cross-site';
import { accessRole, trustedWriter, hostRefusal, LOOPBACK_WRITE_HEADER } from './lib/host-guard';
import { testerPageAllowed } from './components/shell/nav';
import { serviceWritePath, viewOnlyRefused } from './lib/service-write-routes';
// T-1575: the proxied paths come from the one route table (lib/front-door-routes.json)
import { isProxiedPath } from './lib/front-door.cjs';
import { INGEST_DROP_HEADERS, isChannelIngest } from './lib/channel-ingest';
import { OWNER_READ_HEADER, PRIVATE_LINE, canonicalPath, privateReadRefused, seesOwnerTrades } from './lib/owner-private.mjs';

const LOOPBACK_ORIGIN = 'http://127.0.0.1:3000';

function refuse(status, detail) {
  return NextResponse.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });
}

// T-1917: what a tester may not read besides the System pages: the Development board and the Kite login / credential
// handlers; owner 16 Nov 2026: System's own reads (every service's logs, the Kite API list) and the GETs that start work
// (an AI explanation generated on read, the company ask and the knowledge search on the local AI), which count as writes.
const TESTER_REFUSED_API = new RegExp('^/api/(?:development|kite/(?:credentials|login)|ideas/operations/logs|ideas/system/kite-api'
  + '|ideas/desk/ai/explain|broker/research/company/[^/]+/ask|broker/knowledge/search)(?:/|$)');
// owner 16 Nov 2026: a read that forces fresh work (a news re-fetch: /api/broker/sources, /api/broker/news/<id>) is a write
const FORCED = /^(?:refresh|force)$/i;
const forcesWork = (search) => [...new URLSearchParams(String(search || '')).entries()]
  .some(([k, v]) => FORCED.test(k) && !/^(?:|0|f|false|n|no|off)$/i.test(v));
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);
const NOT_AVAILABLE = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
  + '<title>Not available · MarketMind</title></head><body style="font-family:system-ui,sans-serif;margin:2rem">'
  + '<h1>Not available on this screen</h1><p>This page is not part of the test view.</p><p><a href="/home">Go to Home</a></p></body></html>';

/** A tester's refused request (every write; a System page; the refused APIs), else null. Assets and every other read
 *  pass (owner 16 Nov 2026). */
function testerRefusal(method, pathname, search) {
  if (!SAFE_METHODS.has(String(method || 'GET').toUpperCase()) || forcesWork(search)) return refuse(403, 'View only from this device');
  if (TESTER_REFUSED_API.test(canonicalPath(pathname) ?? '/api/development')) return refuse(403, 'Not available on this screen');
  const page = !pathname.startsWith('/api/') && !pathname.startsWith('/_next/') && !isProxiedPath(pathname)
    && !/\.[a-z0-9]+$/i.test(pathname);
  // the path the router serves (percent-decoded, slashes folded); an undecodable one is refused (fail closed)
  if (!page || testerPageAllowed(canonicalPath(pathname) ?? '/system')) return null;
  return new NextResponse(NOT_AVAILABLE, { status: 403, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

export async function middleware(request) {
  const { pathname } = request.nextUrl;
  const hostProblem = hostRefusal(request.headers.get('host'));
  if (hostProblem) return refuse(403, `Refused: ${hostProblem}`);

  // T-4238: the channel extension's one write is authenticated by its Bearer token, not by a browser origin (lib/channel-ingest.js)
  const channelIngest = isChannelIngest(request.method, pathname, request.headers.get('authorization'));
  const crossSite = channelIngest ? null : crossSiteRefusal({
    method: request.method,
    origin: request.headers.get('origin'),
    secFetchSite: request.headers.get('sec-fetch-site'),
    host: request.headers.get('host'),
  }, allowedOrigins());
  // T-367: the proxied backend paths too, BEFORE the Origin rewrite below; otherwise a foreign Origin would be
  // replaced by the loopback one and the backend's own Origin check could no longer see it.
  if ((pathname.startsWith('/api/') || isProxiedPath(pathname)) && crossSite) return refuse(403, `Refused: ${crossSite}`);
  // T-1917, owner 16 Nov 2026: a tester (a Tailscale login that is not the owner's) sees every page but System, writes
  // nothing and starts no work
  if (accessRole(request.headers) === 'tester') {
    const testerProblem = testerRefusal(request.method, pathname, request.nextUrl.search);
    if (testerProblem) return testerProblem;
  }
  // T-1981: the owner's trades and P&L only for the owner and (owner 16 Nov 2026) a tester; a viewer or an unknown role
  // is refused a personal read (fail closed; lib/owner-private.mjs)
  const owner = seesOwnerTrades(accessRole(request.headers));
  if (!owner && SAFE_METHODS.has(String(request.method || 'GET').toUpperCase()) && privateReadRefused(pathname)) {
    return NextResponse.json({ detail: PRIVATE_LINE, private: true }, { status: 403, headers: { 'Cache-Control': 'no-store' } });
  }
  // T-1768: only the owner writes; any other screen is view only (the Desk's read-only rule, server-side)
  if (viewOnlyRefused(request.method, pathname) && !trustedWriter(request.headers)) {
    return refuse(403, 'View only from this device');
  }
  // Backends only accept loopback origins. The browser request has already passed the same-origin check;
  // rewrite the origin on same-origin service proxies while retaining the backend's existing protections.
  const headers = new Headers(request.headers);
  if (channelIngest) for (const name of INGEST_DROP_HEADERS) headers.delete(name);
  // T-1768: only the web server's write proxy sets the loopback marker; a browser copy never gets past here
  // T-3045: the owner-read mark likewise; set below only for the owner on a proxied read
  const forged = headers.has(LOOPBACK_WRITE_HEADER) || headers.has(OWNER_READ_HEADER);
  headers.delete(LOOPBACK_WRITE_HEADER);
  headers.delete(OWNER_READ_HEADER);
  if (isProxiedPath(pathname)) {
    if (headers.get('origin')) headers.set('origin', LOOPBACK_ORIGIN);
    headers.delete('x-marketmind-service-token');   // T-1190: only the Next.js server sets it, never the browser
    if (owner) headers.set(OWNER_READ_HEADER, '1');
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
