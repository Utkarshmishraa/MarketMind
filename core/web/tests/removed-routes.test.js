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
      ...['/fno', '/fno/:path*', '/signals', '/analysis'].map(source => ({ source, destination: '/dashboard', permanent: false })),
      ...['/settings', '/session', '/batches', '/audit', '/ledger-maintenance'].map(source => ({ source, destination: '/system', permanent: false })),
      { source: '/ai', destination: '/system?tab=ai', permanent: false },   // T-1403: the AI board is System › AI
      { source: '/ai/news', destination: '/news', permanent: false },   // T-1403: News is /news again
      { source: '/chat', destination: '/news?tab=knowledge', permanent: false },   // T-1225: the AIAD web app is retired
      { source: '/holdings', destination: '/portfolio', permanent: false },   // T-2154: Holdings is the /portfolio page
    ]);
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'news', 'page.jsx'))).toBe(true);   // T-1403: News is a page again (T-1223's /ai/news redirects to it)
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'ai'))).toBe(false);   // T-1403: /ai and /ai/news are redirects, no pages
    expect(fs.existsSync(path.join(__dirname, '..', 'app', 'chat'))).toBe(false);   // T-1225: one redirect, no page
  });
});
