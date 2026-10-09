// T-465 (T-404 MF5): /chat from the LAN shows "AIAD runs on the desk PC only" instead of redirecting to a dead
// <lan-host>:3100; on this PC it still redirects to AIAD's Knowledge tab with ?symbol=.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

let host = '127.0.0.1:3000';
const redirect = vi.fn((url) => { throw Object.assign(new Error('NEXT_REDIRECT'), { url }); });
vi.mock('next/navigation', () => ({ redirect: (u) => redirect(u) }));
vi.mock('next/headers', () => ({ headers: async () => new Headers({ host }) }));
const { default: ChatPage } = await import('../app/chat/page.jsx');
const { AIAD_PC_ONLY, aiadReachableFrom } = await import('../lib/aiad.js');

afterEach(() => redirect.mockClear());

describe('/chat on the LAN vs this PC', () => {
  it('a LAN host renders the desk-PC-only notice and never redirects', async () => {
    host = 'laptop-33v4igm1.local:3000';
    const html = renderToStaticMarkup(await ChatPage({ searchParams: Promise.resolve({ symbol: 'INFY' }) }));
    expect(html).toContain(AIAD_PC_ONLY);
    expect(redirect).not.toHaveBeenCalled();
  });
  it('loopback still redirects to the Knowledge tab with the symbol', async () => {
    host = '127.0.0.1:3000';
    await expect(ChatPage({ searchParams: Promise.resolve({ symbol: 'INFY' }) })).rejects.toThrow('NEXT_REDIRECT');
    expect(redirect).toHaveBeenCalledWith('http://127.0.0.1:3100/?tab=knowledge&symbol=INFY');
  });
  it('helper: loopback names and an explicit AIAD URL are reachable; LAN names are not', () => {
    expect(aiadReachableFrom('localhost:3000', '')).toBe(true);
    expect(aiadReachableFrom('[::1]:3000', '')).toBe(true);
    expect(aiadReachableFrom('192.168.1.14:3000', '')).toBe(false);
    expect(aiadReachableFrom('192.168.1.14:3000', 'http://pc.tail.ts.net:3100')).toBe(true);
  });
});
