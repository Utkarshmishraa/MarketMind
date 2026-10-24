// T-618: the `test` every client spec imports. It adds ONE safety net under each spec's own mocks: any browser request
// that leaves the page origin, or asks the page origin for a backend path (/mia-backend/*, /api/*), is answered with a
// 503 "not mocked" unless the spec routes it itself (page.route and later context.route handlers win over this one).
// So a spec can never read live market data or live personal P&L, even when it forgets a mock. The release gate also
// builds and starts the client with dead backend ports (AI_PORT/ORCHESTRATOR_PORT/TRACKER_PORT=9) as a second layer.
// T-1208: the Orchestrator's config/context read (MIA's config, no market data) is answered with the generated fixture
// (support/config-context.ts); a spec overrides it with mockConfigContext.
import {test as base, expect} from '@playwright/test';
import {BASE_ORIGIN} from './env';
import {SHELL_MACHINE_PATH, configContextFixture, isConfigContext} from './config-context';

// Next API routes that only read this web server's own environment (no backend, no market data).
const LOCAL_API = new Set([SHELL_MACHINE_PATH]);

export const test = base.extend({
  context: async ({context}, use) => {
    const config = JSON.stringify(configContextFixture());
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      const backend = url.pathname.startsWith('/mia-backend/') || (url.pathname.startsWith('/api/') && !LOCAL_API.has(url.pathname));
      if (url.protocol === 'data:' || url.protocol === 'blob:' || (url.origin === BASE_ORIGIN && !backend)) return route.fallback();
      if (route.request().method() !== 'GET') return route.abort();
      if (url.origin === BASE_ORIGIN && isConfigContext(url)) return route.fulfill({status: 200, contentType: 'application/json', body: config});
      return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'e2e safety net: request not mocked'})});
    });
    await use(context);
  },
});
export {expect};
export type {Page} from '@playwright/test';
