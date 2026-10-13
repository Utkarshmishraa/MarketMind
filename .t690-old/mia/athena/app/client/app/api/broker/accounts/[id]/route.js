import { serverBackend } from '@/lib/server-backends.js';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';
const AI_BASE = serverBackend('athena');

export async function PUT(_req, { params }) {
  const lan = lanRouteRefusal(_req, LAN_REFUSAL.ACCOUNTS);   // T-397: desk PC only
  if (lan) return lan;
  const { id } = params;
  const res = await fetch(`${AI_BASE}/broker/accounts/${id}/activate`, { method: 'PUT' });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}

export async function PATCH(req, { params }) {
  const lan = lanRouteRefusal(req, LAN_REFUSAL.ACCOUNTS);
  if (lan) return lan;
  const { id } = params;
  const body = await req.json();
  const res = await fetch(`${AI_BASE}/broker/accounts/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}

export async function DELETE(_req, { params }) {
  const lan = lanRouteRefusal(_req, LAN_REFUSAL.ACCOUNTS);
  if (lan) return lan;
  const { id } = params;
  const res = await fetch(`${AI_BASE}/broker/accounts/${id}`, { method: 'DELETE' });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}
