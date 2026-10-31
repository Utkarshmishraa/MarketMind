// T-1208: the ONE mock of the Orchestrator's config/context read (GET /api/orchestrator/config-context: schedule,
// calendar, rules, stale limit, facts, Insight context) for every spec. The body is tests/fixtures/config-context.json,
// generated from MIA's real config by `python -m orchestrator.config_context write` (guarded by
// core/orchestrator/tests/test_t1208_config_context.py), so specs see what the old web config routes served.
//   - the safety net (support/test.ts) answers the browser read with it by default;
//   - a spec's own catch-all passes it on with `if (isConfigContext(url)) return route.fallback();`;
//   - mockConfigContext(page, over) answers it with the fixture merged with `over` (or a status code / handler);
//   - server-rendered pages read it from the e2e Orchestrator stub (support/orchestrator-stub.cjs), started by the
//     e2e runners (scripts/client-e2e.sh, scripts/collaboration-targeted-playwright.sh).
// The machine role (/api/shell/machine) is this web server's own environment and is served by the real route.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import type {BrowserContext, Page, Route} from '@playwright/test';

export const CONFIG_CONTEXT_PATH = '/api/orchestrator/config-context';
export const SHELL_MACHINE_PATH = '/api/shell/machine';
export const CONFIG_CONTEXT_FIXTURE = path.resolve(__dirname, '../../fixtures/config-context.json');

/** A fresh copy of the generated payload. */
export const configContextFixture = (): Record<string, any> => JSON.parse(readFileSync(CONFIG_CONTEXT_FIXTURE, 'utf8'));

export const isConfigContext = (url: string | URL) => new URL(String(url)).pathname.endsWith(CONFIG_CONTEXT_PATH);

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

/** Answers the config/context read: the fixture merged with `over` (top-level keys), a raw `body`, or a handler. */
export async function mockConfigContext(page: Page | BrowserContext, o: {over?: Record<string, unknown>; body?: unknown;
  handle?: (route: Route) => unknown} = {}) {
  const base = configContextFixture();
  await page.route(`**${CONFIG_CONTEXT_PATH}*`, route => (o.handle ? o.handle(route)
    : route.fulfill(json(o.body !== undefined ? o.body : {...base, ...(o.over || {})}))));
}

// The body a page's shell mock already serves (support/shell-fixtures mockShell), so an Insight override keeps it.
const SHELL_BODY = new WeakMap<object, Record<string, unknown>>();
export const rememberShellConfig = (page: Page, body: Record<string, unknown>) => { SHELL_BODY.set(page, body); };

/** The Market insight page's context (e.g. F.CONTEXT_CONFIG) as the `insight` block of a body that gives the shell
 *  what it had before T-1208: the page's mockShell body when it has one, else no shell config (the spec's catch-all
 *  answered the old /api/shell/context with a 503), or the generated fixture with `shell: 'fixture'` (the old route was
 *  left to the real handler). `handle` may delay or fail the read. */
export const mockInsightContext = (page: Page, insight: unknown,
  o: {shell?: 'fixture'; handle?: (route: Route, body: unknown) => unknown} = {}) => {
  const shell = o.shell === 'fixture' ? configContextFixture() : SHELL_BODY.get(page) || {};
  const body = {...shell, insight};
  return mockConfigContext(page, o.handle ? {handle: route => o.handle!(route, body)} : {body});
};
