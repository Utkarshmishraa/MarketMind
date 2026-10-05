import { NextResponse } from 'next/server';
import { crossSiteRefusal } from './lib/cross-site';

// T-214: cross-site guard for this app's own /api/* route handlers (see lib/cross-site.js).
export function middleware(request) {
  const reason = crossSiteRefusal({
    method: request.method,
    origin: request.headers.get('origin'),
    secFetchSite: request.headers.get('sec-fetch-site'),
    host: request.headers.get('host'),
  });
  if (reason) return NextResponse.json({ detail: `Refused: ${reason}` }, { status: 403 });
  return NextResponse.next();
}

export const config = { matcher: ['/api/:path*'] };
