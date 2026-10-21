import { describe, expect, it } from 'vitest';
import nextConfig from '../next.config.js';

// T-535 Personal trades audit fixes. T-1198: the v1 page (KPI strip, open table, closed-table preference) is retired;
// the bookmark redirect stays.
describe('T-535 Personal trades audit fixes', () => {
  it('redirects the F&O analytics bookmark to the Dashboard', async () => {
    const redirects = await nextConfig.redirects();
    expect(redirects).toContainEqual({ source: '/fno/:path*', destination: '/dashboard', permanent: false });
  });
});
