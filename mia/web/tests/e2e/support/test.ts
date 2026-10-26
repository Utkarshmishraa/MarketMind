// T-618: the `test` every client spec imports. It adds ONE safety net under each spec's own mocks: any browser request
// that leaves the page origin, or asks the page origin for a backend path (/mia-backend/*, /api/*), is answered with a
// 503 "not mocked" unless the spec routes it itself (page.route and later context.route handlers win over this one).
// So a spec can never read live market data or live personal P&L, even when it forgets a mock. The release gate also
// builds and starts the client with dead backend ports (AI_PORT/ORCHESTRATOR_PORT/TRACKER_PORT=9) as a second layer.
// T-1208: the Orchestrator's config/context read (MIA's config, no market data) is answered with the generated fixture
// (support/config-context.ts); a spec overrides it with mockConfigContext.
// T-1953 gate 26 Oct: the machine read (/api/shell/machine) is answered like the live owner's: the real route (loopback
// = owner), and a spec handler that answers it without `access` (a catch-all's generic body, an old `{readOnly}` answer)
// gets `access: 'owner'` added. A spec that sets `access` (e.g. 'tester') or answers an error keeps its own answer.
import {test as base, expect, type Route} from '@playwright/test';
import {BASE_ORIGIN} from './env';
import {SHELL_MACHINE_PATH, configContextFixture, isConfigContext} from './config-context';

// Next API routes that only read this web server's own environment (no backend, no market data).
const LOCAL_API = new Set([SHELL_MACHINE_PATH]);

const isMachineRead = (route: Route) => new URL(route.request().url()).pathname === SHELL_MACHINE_PATH;

/** The spec's own machine answer with the live owner's role filled in when it names none. */
function ownerByDefault(route: Route): Route {
  const fulfill: Route['fulfill'] = async (o = {}) => {
    const status = o.status ?? o.response?.status() ?? 200;
    if (status !== 200) return route.fulfill(o);
    let body: unknown = o.json;
    if (body === undefined && typeof o.body === 'string') { try { body = JSON.parse(o.body); } catch { return route.fulfill(o); } }
    if (!body || typeof body !== 'object' || Array.isArray(body) || 'access' in body) return route.fulfill(o);
    const rest = {...o}; delete rest.json;
    return route.fulfill({...rest, contentType: 'application/json', body: JSON.stringify({access: 'owner', ...body})});
  };
  return new Proxy(route, {get: (target, key) => (key === 'fulfill' ? fulfill
    : typeof (target as any)[key] === 'function' ? (target as any)[key].bind(target) : (target as any)[key])});
}

export const test = base.extend({
  page: async ({page}, use) => {
    const route = page.route.bind(page);
    page.route = ((url, handler, options) => route(url, (r, request) => handler(isMachineRead(r) ? ownerByDefault(r) : r, request),
      options)) as typeof page.route;
    await use(page);
  },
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
