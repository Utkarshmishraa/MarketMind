import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../lib/web-access.mjs';
const AI_BASE = process.env.AI_BASE_URL || 'http://127.0.0.1:8000';

export async function POST(req) {
  const lan = lanRouteRefusal(req, LAN_REFUSAL.ACCOUNTS);   // T-397: desk PC only
  if (lan) return lan;
  const url = new URL(req.url);
  const accountId = url.searchParams.get('account_id');
  const backendUrl = accountId
    ? `${AI_BASE}/zerodha/holdings/sync?account_id=${encodeURIComponent(accountId)}`
    : `${AI_BASE}/zerodha/holdings/sync`;
  const res = await fetch(backendUrl, withLocalApiToken({ method: 'POST' }));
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
import { withLocalApiToken } from '@/lib/server-api-token.js';
