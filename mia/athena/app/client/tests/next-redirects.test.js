import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const nextConfig = require('../next.config.js');

describe('retired Athena routes', () => {
  it('sends browser navigations to Settings with a real HTTP redirect', async () => {
    const redirects = await nextConfig.redirects();
    for (const source of ['/audit', '/ledger-maintenance']) {
      expect(redirects).toContainEqual({source, destination: '/settings', permanent: false});
    }
  });
});
