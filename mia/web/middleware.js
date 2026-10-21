import { NextResponse } from 'next/server';
import { allowedOrigins, crossSiteRefusal } from './lib/cross-site';
import { hostRefusal } from './lib/host-guard';

const PROXIED_PATHS = /^(?:\/(?:mia-backend|orchestrator-ui|documentation)(?:\/|$)|^\/api\/(?:orchestrator|operations|market|providers)(?:\/|$)|^\/[a-z-]+\.(?:js|css)$)/;
const LOOPBACK_ORIGIN = 'http://127.0.0.1:3000';

function refuse(status, detail) {
  return NextResponse.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });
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
  if ((pathname.startsWith('/api/') || PROXIED_PATHS.test(pathname)) && crossSite) return refuse(403, `Refused: ${crossSite}`);

  // Backends only accept loopback origins. The browser request has already passed the same-origin check;
  // rewrite the origin on same-origin service proxies while retaining the backend's existing protections.
  if (PROXIED_PATHS.test(pathname)) {
    const headers = new Headers(request.headers);
    if (headers.get('origin')) headers.set('origin', LOOPBACK_ORIGIN);
    return NextResponse.next({ request: { headers } });
  }
  return NextResponse.next();
}

export const config = { matcher: ['/((?!_next/static|_next/image).*)'] };
