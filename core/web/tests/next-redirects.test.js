import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const nextConfig = require('../next.config.js');

describe('retired system routes', () => {
  it('sends old system and settings URLs to the unified System page', async () => {
    const redirects = await nextConfig.redirects();
    for (const source of ['/settings', '/session', '/batches', '/audit', '/ledger-maintenance']) {
      expect(redirects).toContainEqual({source, destination: '/system', permanent: false});
    }
  });
});
