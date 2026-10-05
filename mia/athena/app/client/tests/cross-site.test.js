import { describe, expect, it } from 'vitest';
import { crossSiteRefusal } from '../lib/cross-site.js';

const allowed = new Set(['http://localhost:3000', 'http://127.0.0.1:3000']);
describe('T-214 cross-site guard for /api/* route handlers', () => {
  it('lets reads and same-site writes through', () => {
    expect(crossSiteRefusal({ method: 'GET', origin: 'http://evil.example' }, allowed)).toBeNull();
    expect(crossSiteRefusal({ method: 'POST', origin: 'http://localhost:3000', secFetchSite: 'same-origin' }, allowed)).toBeNull();
    expect(crossSiteRefusal({ method: 'POST' }, allowed)).toBeNull(); // curl / server-side: no browser headers
  });
  it('refuses foreign or cross-site browser writes', () => {
    expect(crossSiteRefusal({ method: 'POST', origin: 'http://evil.example' }, allowed)).toMatch(/foreign origin/);
    expect(crossSiteRefusal({ method: 'POST', secFetchSite: 'cross-site' }, allowed)).toMatch(/cross-site/);
    expect(crossSiteRefusal({ method: 'DELETE', origin: 'null' }, allowed)).toMatch(/opaque/);
  });
});
