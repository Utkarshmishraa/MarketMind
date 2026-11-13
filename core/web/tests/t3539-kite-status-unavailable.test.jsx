// T-3539 (review 14 Nov 2026): a failed Kite status read is "status unavailable", never "not connected". Fixture
// responses only; no network.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

import { CALLBACK_TEXT, CallbackView, failedMessage } from '../app/kite-callback/CallbackView.jsx';
import { getKiteStatus } from '../lib/api-client.js';

afterEach(() => vi.unstubAllGlobals());

const answer = (status, body) => vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body),
  { status, headers: { 'content-type': 'application/json' } }));

describe('T-3539 getKiteStatus', () => {
  it('a 503 from the status route is unavailable with connected unknown, not connected:false', async () => {
    vi.stubGlobal('fetch', answer(503, { detail: 'down' }));
    const s = await getKiteStatus();
    expect(s.unavailable).toBe(true);
    expect(s.connected).toBeNull();
    expect(s.connected).not.toBe(false);
    expect(s.httpStatus).toBe(503);
  });
  it('no answer at all and an unreadable body are unavailable too', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fetch failed'); }));
    expect(await getKiteStatus()).toMatchObject({ unavailable: true, connected: null, httpStatus: null });
    vi.stubGlobal('fetch', answer(200, { nothing: 1 }));
    expect(await getKiteStatus()).toMatchObject({ unavailable: true, connected: null });
  });
  it('a real answer passes through: connected and not connected stay what the server said', async () => {
    vi.stubGlobal('fetch', answer(200, { connected: false, hasApiKey: true }));
    const off = await getKiteStatus();
    expect(off.connected).toBe(false);
    expect(off.unavailable).toBeUndefined();
    vi.stubGlobal('fetch', answer(200, { connected: true }));
    expect((await getKiteStatus('second')).connected).toBe(true);
  });
});

describe('T-3539 the callback says "status unavailable" apart from a failed login', () => {
  it('an unavailable status adds the unavailable wording; a read status does not', () => {
    const unavailable = failedMessage('Kite did not accept the token.', { unavailable: true, connected: null });
    expect(unavailable).toContain('Kite status unavailable');
    expect(unavailable).not.toMatch(/not connected/i);
    expect(failedMessage('Kite did not accept the token.', { connected: false })).toBe('Kite did not accept the token.');
    const html = renderToStaticMarkup(<CallbackView phase="failed" message={unavailable} redirectCount={null} />);
    expect(html).toContain(CALLBACK_TEXT.statusUnavailable);
  });
});
