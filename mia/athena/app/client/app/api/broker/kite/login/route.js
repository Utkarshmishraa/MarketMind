import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';

// T-147: the user navigates here; Athena builds the Kite login URL from the key it saved
// server-side and answers with a redirect. The key is never sent to the browser in a JSON body.
const AI = () => serverBackend('athena');
const KITE_LOGIN_PREFIX = 'https://kite.zerodha.com/connect/login?';

function backToSettings(request, code) {
  // Keep this redirect relative to the browser's origin. In Docker, request.url can
  // describe the container's internal 0.0.0.0:3000 address instead of host:port 3300.
  const query = new URLSearchParams({ kite_error: code });
  return new Response(null, {
    status: 303,
    headers: { Location: `/settings?${query}`, 'Cache-Control': 'no-store' },
  });
}

export async function GET(request) {
  const lan = lanRouteRefusal(request, LAN_REFUSAL.KITE);   // T-397: desk PC only, HTTP and HTTPS alike
  if (lan) return lan;
  let res;
  try {
    res = await fetch(`${AI()}/broker/kite/login`, {
      cache: 'no-store',
      redirect: 'manual',
      signal: AbortSignal.timeout(10000),
    });
  } catch {
    return backToSettings(request, 'unavailable');
  }
  const location = res.headers.get('location') || '';
  if (res.status >= 300 && res.status < 400 && location.startsWith(KITE_LOGIN_PREFIX)) {
    const out = NextResponse.redirect(location, 302);
    out.headers.set('Cache-Control', 'no-store');
    out.headers.set('Referrer-Policy', 'no-referrer');
    return out;
  }
  return backToSettings(request, res.status === 409 ? 'no_saved_key' : 'unavailable');
}
