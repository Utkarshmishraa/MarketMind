import { serverBackend } from '@/lib/server-backends.js';
const AI_BASE = serverBackend('athena');

export async function POST(req) {
  const body = await req.json();
  const res = await fetch(`${AI_BASE}/zerodha/holdings/import`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}
