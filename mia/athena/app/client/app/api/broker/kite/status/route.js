import { NextResponse } from 'next/server';

const AI_BASE = process.env.AI_SERVICE_URL || 'http://127.0.0.1:8000';   // T-477: loopback, never a name lookup

export async function GET() {
  try {
    const res = await fetch(`${AI_BASE}/broker/kite/status`, { cache: 'no-store' });
    const data = await res.json();
    // T-147: defence in depth — never forward the full API key to the browser.
    if (data && typeof data === 'object') delete data.apiKey;
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ connected: false, hasApiKey: false, hasAccessToken: false, apiKeyHint: '' }, { status: 503 });
  }
}
