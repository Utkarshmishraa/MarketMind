import { NextResponse } from 'next/server';

const AI_BASE = process.env.AI_SERVICE_URL || 'http://localhost:8000';

export async function POST(req) {
  try {
    const body = await req.json();
    const res = await fetch(`${AI_BASE}/broker/kite/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'Token exchange failed' }, { status: 503 });
  }
}
