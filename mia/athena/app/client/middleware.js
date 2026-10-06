import { NextResponse } from 'next/server';
import { allowedOrigins, crossSiteRefusal } from './lib/cross-site';
import {
  DEVICE_PAGE, GATEWAY_HEADER, LOOPBACK_ORIGIN, gateRemoteRequest, hostRefusal, isGatewayRequest, isProxiedPath, webAccessConfig,
} from './lib/web-access.mjs';

function refuse(status, detail) {
  return NextResponse.json({ detail }, { status, headers: { 'Cache-Control': 'no-store' } });
}

// T-214: cross-site guard for this app's own /api/* route handlers (see lib/cross-site.js).
// T-231: requests from the home Wi-Fi arrive only through the LAN gateway (lib/web-access.mjs) and need a login;
// direct requests on 127.0.0.1:3000 (this PC) keep the behaviour they had before.
export async function middleware(request) {
  const { pathname, search } = request.nextUrl;
  const config = webAccessConfig();
  const crossSite = crossSiteRefusal({
    method: request.method,
    origin: request.headers.get('origin'),
    secFetchSite: request.headers.get('sec-fetch-site'),
    host: request.headers.get('host'),
  }, allowedOrigins());

  if (!isGatewayRequest(request.headers)) {
    const hostProblem = hostRefusal(request.headers.get('host'), { remote: false, config });   // opt-in (MIA_HOST_GUARD)
    if (hostProblem) return refuse(403, `Refused: ${hostProblem}`);
    if (pathname.startsWith('/api/') && crossSite) return refuse(403, `Refused: ${crossSite}`);
    return NextResponse.next();
  }

  const decision = await gateRemoteRequest({ pathname, method: request.method, headers: request.headers }, config, crossSite);
  if (decision.action === 'deny') return refuse(decision.status, decision.reason);
  if (decision.action === 'login' || decision.action === 'device') {
    // Next sees its own address (127.0.0.1/localhost) in request.url, so the redirect is built from the Host the
    // phone used; that Host has just passed the allow-list check in gateRemoteRequest.
    // T-381: 'device' = logged in but not approved on the PC yet -> the pending-device page shows the pairing code.
    const proto = request.headers.get('x-forwarded-proto') === 'https' ? 'https' : 'http';
    const page = decision.action === 'device' ? DEVICE_PAGE : '/login';
    const location = `${proto}://${request.headers.get('host')}${page}?${new URLSearchParams({ next: `${pathname}${search}` })}`;
    return new NextResponse(null, { status: 303, headers: { Location: location, 'Cache-Control': 'no-store' } });
  }
  // The internal services' own cross-site guard (market_observability/web_guard.py) accepts loopback origins
  // only. This request passed the same check here with the LAN host allowed, so the proxied copy carries the
  // loopback origin; the gateway mark is not forwarded to the services.
  if (isProxiedPath(pathname)) {
    const headers = new Headers(request.headers);
    if (headers.get('origin')) headers.set('origin', LOOPBACK_ORIGIN);
    headers.delete(GATEWAY_HEADER);
    return NextResponse.next({ request: { headers } });
  }
  return NextResponse.next();
}

// Every path except Next's immutable build assets; for this PC the handler above is a no-op outside /api/*.
export const config = { matcher: ['/((?!_next/static|_next/image).*)'] };
