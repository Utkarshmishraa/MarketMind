// User, 8 Oct 2026: /fno, /signals and /analysis had no page (404); they are removed and redirect to the Dashboard.
import { describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import nextConfig from '../next.config.js';

describe('legacy route redirects', () => {
  it('keeps removed routes reversible and sends each legacy page to its current home', async () => {
    for (const r of ['fno', 'signals', 'analysis']) expect(fs.existsSync(path.join(__dirname, '..', 'app', r))).toBe(false);
    const redirects = await nextConfig.redirects();
    // T-535 (T-529 A1): sub-paths of /fno (e.g. /fno/analytics) redirect too instead of Next's 404 page.
    expect(redirects).toEqual([
      ...['/fno', '/fno/:path*', '/signals', '/analysis'].map(source => ({ source, destination: '/home', permanent: false })),
      ...['/settings', '/session', '/batches', '/audit', '/ledger-maintenance'].map(source => ({ source, destination: '/system', permanent: false })),
      { source: '/ai/news', destination: '/news', permanent: false },   // T-1403: News is /news again
      { source: '/chat', destination: '/ai', permanent: false },   // T-1225: the AIAD web app is retired; T-3409: the AI page
      { source: '/holdings', destination: '/trades?tab=holdings', permanent: false },   // T-2154: Holdings is the /trades?tab=holdings page
    ]);
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'news', 'page.jsx'))).toBe(true);   // T-1403: News is a page again (T-1223's /ai/news redirects to it)
    // T-3409 (owner 12 Nov 2026): /ai is the AI page again (it was System › AI); /ai/news stays a redirect to News
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'ai', 'page.jsx'))).toBe(true);
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'ai', 'news'))).toBe(false);
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'chat'))).toBe(false);   // T-1225: one redirect, no page
  });
});
