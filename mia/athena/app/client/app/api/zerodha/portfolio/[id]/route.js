import { serverBackend } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';
const AI = () => serverBackend('athena');

export async function DELETE(request, { params }) {
  const { id } = params;
  try {
    const res = await fetch(`${AI()}/zerodha/portfolio/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.status });
  } catch (err) {
    return NextResponse.json({ detail: err?.message || 'Delete failed' }, { status: 500 });
  }
}
