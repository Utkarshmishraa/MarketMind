// T-290 / S1: phone (gateway) sessions are read-only until TLS exists; login stays possible.
import { describe, expect, it } from 'vitest';
import { SESSION_COOKIE, gateRemoteRequest, signSession, webAccessConfig } from '../lib/web-access.mjs';

const SECRET = 'b'.repeat(64);
const LAN = '192.168.1.20';
const env = (extra = {}) => ({ MIA_WEB_ACCESS: 'on', MIA_WEB_ALLOWED_HOSTS: LAN, MIA_WEB_SESSION_SECRET: SECRET, ...extra });
const hdrs = (o) => new Headers({ host: `${LAN}:3000`, ...o });

describe('phone read-only', () => {
  it('refuses a logged-in POST with a clear 403, still allows GET and login', async () => {
    const config = webAccessConfig(env());
    const token = await signSession(SECRET, { seconds: 600 });
    const cookie = `${SESSION_COOKIE}=${token}`;
    const post = await gateRemoteRequest({ pathname: '/api/orchestrator/inbox/x/approve', method: 'POST', headers: hdrs({ cookie }) }, config, null);
    expect(post.action).toBe('deny');
    expect(post.status).toBe(403);
    expect(post.reason).toMatch(/read-only/);
    for (const method of ['PUT', 'DELETE', 'PATCH']) {
      expect((await gateRemoteRequest({ pathname: '/api/x', method, headers: hdrs({ cookie }) }, config, null)).status).toBe(403);
    }
    expect((await gateRemoteRequest({ pathname: '/dashboard', method: 'GET', headers: hdrs({ cookie }) }, config, null)).action).toBe('next');
    expect((await gateRemoteRequest({ pathname: '/api/web-access/login', method: 'POST', headers: hdrs({}) }, config, null)).action).toBe('next');
  });

  it('writes return when HTTPS is reported or the switch is set to allow', async () => {
    const token = await signSession(SECRET, { seconds: 600 });
    const cookie = `${SESSION_COOKIE}=${token}`;
    const req = (h) => ({ pathname: '/api/x', method: 'POST', headers: hdrs({ cookie, ...h }) });
    expect((await gateRemoteRequest(req({ 'x-forwarded-proto': 'https' }), webAccessConfig(env()), null)).action).toBe('next');
    expect((await gateRemoteRequest(req({}), webAccessConfig(env({ MIA_WEB_PHONE_WRITES: 'allow' })), null)).action).toBe('next');
  });
});
