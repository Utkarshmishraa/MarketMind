import { NextResponse } from 'next/server';
import { allowedOrigins, crossSiteRefusal } from './lib/cross-site';
import { trustedWriter, hostRefusal, LOOPBACK_WRITE_HEADER } from './lib/host-guard';
import { serviceWritePath, viewOnlyRefused } from './lib/service-write-routes';
// T-1575: the proxied paths come from the one route table (lib/front-door-routes.json)
import { isProxiedPath } from './lib/front-door.cjs';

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
  if ((pathname.startsWith('/api/') || isProxiedPath(pathname)) && crossSite) return refuse(403, `Refused: ${crossSite}`);
  // T-1768: only the PC itself writes; the phone / tailnet host is view only (the Desk's read-only rule, server-side)
  if (viewOnlyRefused(request.method, pathname) && !trustedWriter(request.headers)) {
    return refuse(403, 'View only from this device');
  }

  // Backends only accept loopback origins. The browser request has already passed the same-origin check;
  // rewrite the origin on same-origin service proxies while retaining the backend's existing protections.
  const headers = new Headers(request.headers);
  // T-1768: only the web server's write proxy sets the loopback marker; a browser copy never gets past here
  const forged = headers.has(LOOPBACK_WRITE_HEADER);
  headers.delete(LOOPBACK_WRITE_HEADER);
  if (isProxiedPath(pathname)) {
    if (headers.get('origin')) headers.set('origin', LOOPBACK_ORIGIN);
    headers.delete('x-marketmind-service-token');   // T-1190: only the Next.js server sets it, never the browser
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
