import { NextResponse } from 'next/server';
import { streamReader } from './probe';

// T-1141 (owner 20 Oct: the top bar shows WS beside Kite): the ONE Kite WebSocket is the signal engine's (the server's
// own tick stream is not in this build: it polls quotes over REST). Its /health says whether the stream is connected,
// how many symbols it carries and how old the last tick is. Read-only GET, nothing secret. T-2523: the probe, its name
// lookup and its kept answer are in ./probe.js.
export const dynamic = 'force-dynamic';

const read = streamReader();

export async function GET() {
  return NextResponse.json(await read(), { headers: { 'Cache-Control': 'no-store' } });
}
