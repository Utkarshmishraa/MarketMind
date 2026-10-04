import { NextResponse } from 'next/server';

const AI_BASE = process.env.AI_SERVICE_URL || 'http://localhost:8000';

export async function POST() {
  try {
    const res = await fetch(`${AI_BASE}/broker/kite/disconnect`, { method: 'POST' });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ error: 'Disconnect failed' }, { status: 503 });
  }
}
