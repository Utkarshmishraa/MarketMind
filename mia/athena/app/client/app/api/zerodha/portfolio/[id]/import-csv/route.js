import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
import { LAN_REFUSAL, lanRouteRefusal } from '../../../../../../lib/web-access.mjs';
const AI = () => serverBackend('athena');

export async function POST(request, { params }) {
  const lan = lanRouteRefusal(request, LAN_REFUSAL.ACCOUNTS);   // T-397: desk PC only
  if (lan) return lan;
  const { id } = params;
  try {
    const contentType = request.headers.get('content-type') || '';
    let backendRes;

    if (contentType.includes('multipart/form-data')) {
      // Forward multipart form directly
      const formData = await request.formData();
      backendRes = await fetch(`${AI()}/zerodha/portfolio/${encodeURIComponent(id)}/import-csv`, {
        method: 'POST',
        body: formData,
        signal: AbortSignal.timeout(20000),
      });
    } else {
      const body = await request.json();
      backendRes = await fetch(`${AI()}/zerodha/portfolio/${encodeURIComponent(id)}/import-csv`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(20000),
      });
    }

    const data = await backendRes.json().catch(() => ({}));
    return NextResponse.json(data, { status: backendRes.status });
  } catch (err) {
    return NextResponse.json({ detail: err?.message || 'Import failed' }, { status: 500 });
  }
}
