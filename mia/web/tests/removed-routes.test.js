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
    ]);
  });
});
