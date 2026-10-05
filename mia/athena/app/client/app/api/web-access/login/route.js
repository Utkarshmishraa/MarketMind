import { NextResponse } from 'next/server';
import { createLoginLimiter, readPasscodeRecord, verifyPasscode } from '@/lib/passcode.mjs';
import { sessionCookie, signSession, webAccessConfig } from '@/lib/web-access.mjs';

// T-231: login for home Wi-Fi access. Checks the passcode against the salted scrypt hash in
// /etc/mia/web-access.json and sets a signed HttpOnly session cookie. The passcode is never logged or echoed.
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const limiter = createLoginLimiter({
  max: Number(process.env.MIA_WEB_LOGIN_MAX_FAILURES || 5),
  windowMs: Number(process.env.MIA_WEB_LOGIN_WINDOW_MINUTES || 15) * 60 * 1000,
});

const reply = (status, body, headers = {}) => NextResponse.json(body, { status, headers: { 'Cache-Control': 'no-store', ...headers } });

export async function POST(request) {
  const config = webAccessConfig();
  if (!config.enabled) return reply(403, { detail: 'Phone access is switched off on this PC.' });
  const wait = limiter.retryAfterSeconds();
  if (wait) return reply(429, { detail: `Too many wrong passcodes. Try again in ${Math.ceil(wait / 60)} min.` }, { 'Retry-After': String(wait) });

  const body = await request.json().catch(() => null);
  const record = await readPasscodeRecord();
  if (!record) return reply(503, { detail: 'No passcode is set. Run Enable Phone Access on the PC.' });
  const ok = await verifyPasscode(typeof body?.passcode === 'string' ? body.passcode : '', record);
  if (!ok) {
    limiter.fail();
    return reply(401, { detail: 'Wrong passcode.' });
  }
  limiter.reset();
  const token = await signSession(config.secret, { seconds: config.sessionSeconds });
  const secure = request.headers.get('x-forwarded-proto') === 'https';
  return reply(200, { ok: true, expires_in: config.sessionSeconds }, { 'Set-Cookie': sessionCookie(token, { seconds: config.sessionSeconds, secure }) });
}
