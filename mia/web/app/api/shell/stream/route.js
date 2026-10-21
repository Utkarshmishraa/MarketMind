import { NextResponse } from 'next/server';
import { serverBackend } from '@/lib/server-backends';

// T-1141 (owner 20 Oct: the top bar shows WS beside Kite): the ONE Kite WebSocket is the signal engine's (the server's
// own tick stream is not in this build: it polls quotes over REST). Its /health says whether the stream is connected,
// how many symbols it carries and how old the last tick is. Read-only GET, nothing secret.
export const dynamic = 'force-dynamic';

export async function GET() {
  try {
    const res = await fetch(`${serverBackend('collector')}/health`, { cache: 'no-store', signal: AbortSignal.timeout(3000) });
    const h = res.ok ? await res.json() : null;
    if (!h) return NextResponse.json({ state: 'unreadable', reason: `signal engine HTTP ${res.status}` }, { headers: { 'Cache-Control': 'no-store' } });
    const ws = h.ws || {};
    return NextResponse.json({
      state: ws.state || 'unknown', connected: ws.state === 'connected', connections: ws.connections ?? null,
      subscribed: h.symbols?.subscribed ?? null, ticking: h.symbols?.ticking ?? null,
      lastTickAgeS: Number.isFinite(h.last_tick_age_s) ? Math.round(h.last_tick_age_s) : null, engine: h.status || null,
    }, { headers: { 'Cache-Control': 'no-store' } });
  } catch (error) {
    return NextResponse.json({ state: 'unreadable', reason: error?.name === 'TimeoutError' ? 'signal engine did not answer in 3 s' : 'signal engine unreachable' },
      { headers: { 'Cache-Control': 'no-store' } });
  }
}
