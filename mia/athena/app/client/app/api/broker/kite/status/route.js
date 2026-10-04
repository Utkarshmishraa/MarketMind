import { NextResponse } from 'next/server';

const AI_BASE = process.env.AI_SERVICE_URL || 'http://localhost:8000';

export async function GET() {
  try {
    const res = await fetch(`${AI_BASE}/broker/kite/status`, { cache: 'no-store' });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ connected: false, hasApiKey: false, hasAccessToken: false, apiKeyHint: '' }, { status: 503 });
  }
}
