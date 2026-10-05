import { NextResponse } from 'next/server';
import { clearedSessionCookie } from '@/lib/web-access.mjs';

// T-231: removes the session cookie from this browser. (A copied cookie stays valid until it expires; changing
// the passcode with Enable Phone Access rotates the signing key and ends every session.)
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export async function POST(request) {
  const secure = request.headers.get('x-forwarded-proto') === 'https';
  return NextResponse.json({ ok: true }, { headers: { 'Cache-Control': 'no-store', 'Set-Cookie': clearedSessionCookie({ secure }) } });
}
