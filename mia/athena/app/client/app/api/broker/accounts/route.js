import { serverBackend } from '@/lib/server-backends.js';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../lib/web-access.mjs';
const AI_BASE = serverBackend('athena');

export async function GET() {
  try {
    const res = await fetch(`${AI_BASE}/broker/accounts`, { cache: 'no-store' });
    const data = await res.json();
    return Response.json(data);
  } catch {
    return Response.json([], { status: 200 });
  }
}

export async function POST(req) {
  const lan = lanRouteRefusal(req, LAN_REFUSAL.ACCOUNTS);   // T-397: desk PC only
  if (lan) return lan;
  const body = await req.json();
  const res = await fetch(`${AI_BASE}/broker/accounts`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}
