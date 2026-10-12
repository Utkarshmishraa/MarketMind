import { serverBackend } from '@/lib/server-backends.js';
const AI_BASE = serverBackend('athena');

export async function POST(req) {
  const url = new URL(req.url);
  const accountId = url.searchParams.get('account_id');
  const backendUrl = accountId
    ? `${AI_BASE}/zerodha/holdings/sync?account_id=${encodeURIComponent(accountId)}`
    : `${AI_BASE}/zerodha/holdings/sync`;
  const res = await fetch(backendUrl, { method: 'POST' });
  const data = await res.json();
  return Response.json(data, { status: res.status });
}

export async function GET() {
  try {
    const res = await fetch(`${AI_BASE}/zerodha/holdings/sync-status`, { cache: 'no-store' });
    const data = await res.json();
    return Response.json(data);
  } catch {
    return Response.json({ exists: false, synced: 0, symbols: [], syncedAt: null });
  }
}
