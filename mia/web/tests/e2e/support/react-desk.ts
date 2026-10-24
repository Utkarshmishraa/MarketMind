// T-1574: the React Desk's spec helpers on the old Desk's SIMULATED backend (tests/e2e/desk-fixture.cjs, the fixture the
// old Desk's 21 browser suites use). The fixture server is the Desk's backend for BOTH Desks: the old one is opened
// stand-alone from it, the React one inside the app shell with every read and write through the app's orchestrator
// proxy (/mia-backend/orchestrator/api/...) sent to it (T-1645). Its
// /monitor moves prices on every read (a tick per request), so both Desks get ONE frozen /monitor answer (`snapshot`,
// which a spec may edit). Fixed clock: the fixture's T0 (11:30 IST).
import path from 'node:path';
import type {Page} from '@playwright/test';
import {mockShell} from './shell-fixtures';

const DESK_FIXTURE = path.resolve(__dirname, '../../../../../tests/e2e/desk-fixture.cjs');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const fixture = require(DESK_FIXTURE);
export const T0: number = fixture.T0;

export interface DeskFixture {
  base: string;
  posts: {path: string; note?: string; override_reason?: string; key?: string}[];
  /** T-1645: the React Desk's reads/writes of the framed old Desk's same-origin /api/orchestrator paths (must stay empty) */
  stray: string[];
  snapshot: {queue: {items: Record<string, unknown>[]; held?: Record<string, unknown>[]}; [k: string]: unknown};
  close: () => Promise<void>;
}
export async function startDeskFixture(): Promise<DeskFixture> {
  const f = fixture.createServer();
  await new Promise<void>(r => f.server.listen(0, '127.0.0.1', () => r()));
  const base = `http://127.0.0.1:${f.server.address().port}`;
  const snapshot = await (await fetch(`${base}/api/orchestrator/monitor?mode=live&view=desk`)).json();
  return {base, posts: f.posts, stray: [], snapshot, close: () => new Promise<void>(r => f.server.close(() => r()))};
}
const isDeskMonitor = (u: URL) => u.pathname.endsWith('/api/orchestrator/monitor') && u.searchParams.get('view') === 'desk';
const frozen = (fx: DeskFixture) => ({status: 200, contentType: 'application/json', body: JSON.stringify(fx.snapshot)});
/** the app's orchestrator proxy prefix (lib/front-door-routes.json proxies) */
export const PROXY = '/mia-backend/orchestrator';
const HUB_STREAM = '/api/orchestrator/events';
type Override = (u: URL) => unknown | undefined | Promise<unknown | undefined>;   // T-1607: a Promise answers later (a slow source)

/** The old Desk, stand-alone from the fixture server (the page the shell frames). */
export async function openOld(page: Page, fx: DeskFixture) {
  await page.route(`${fx.base}/**`, r => (isDeskMonitor(new URL(r.request().url())) ? r.fulfill(frozen(fx)) : r.continue()));
  await page.clock.setFixedTime(new Date(T0));
  await page.goto(`${fx.base}/`);
  await page.waitForSelector('.dv-row', {timeout: 30_000});
  await page.waitForSelector('.ui-kpis[data-kpi-ready="true"]', {timeout: 15_000});
}
/** The React Desk inside the app shell. `override(url)` may answer a read itself (a JSON body), else the fixture does. */
export async function openNew(page: Page, fx: DeskFixture, {query = '?desk=new', override}: {query?: string; override?: Override} = {}) {
  await mockShell(page);
  // T-1645: the app reads and writes the Orchestrator only through its proxy prefix (/mia-backend/orchestrator/api/...);
  // the framed old Desk's same-origin paths (/api/orchestrator/...) answer 404 and are recorded in fx.stray. Not the
  // Desk's: the app-wide data hub's one event stream (lib/data-hub.js -> desk-poll.js EVENTS_PATH), which every page opens
  // and which moves to the proxy in its own change (it then leaves this exception)
  const toFixture = async (route: import('@playwright/test').Route) => {
    const u = new URL(route.request().url());
    const own = override ? await override(u) : undefined;
    if (own !== undefined) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(own)});
    if (isDeskMonitor(u)) return route.fulfill(frozen(fx));
    return route.fulfill({response: await route.fetch({url: `${fx.base}${u.pathname.slice(PROXY.length)}${u.search}`})});
  };
  const fixtureOrigin = new URL(fx.base).origin;
  await page.route(u => u.origin !== fixtureOrigin && u.pathname.startsWith('/api/orchestrator/') && u.pathname !== HUB_STREAM, route => {
    fx.stray.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    return route.fulfill({status: 404, contentType: 'application/json', body: '{"detail":"framed Desk path"}'});
  });
  await page.route(u => /^\/mia-backend\/orchestrator\/api\/(orchestrator|operations)\//.test(u.pathname), toFixture);
  await page.clock.setFixedTime(new Date(T0));
  await page.goto(`/orchestrator${query}`);
}
/** T-1645: after each React Desk test, no read or write went to the framed old Desk's same-origin paths. */
export function noFramedDeskPaths(fx: DeskFixture) {
  const seen = fx.stray.splice(0);
  if (seen.length) throw new Error(`the React Desk used the framed Desk's paths: ${[...new Set(seen)].join(', ')}`);
}
export async function readyNew(page: Page) {
  await page.waitForSelector('[data-testid="react-desk"] [data-testid="desk-row"]', {timeout: 30_000});
  await page.waitForSelector('[data-testid="react-desk"] .ui-kpis[data-kpi-ready="true"]', {timeout: 15_000});
}
export async function selectOld(page: Page, key: string) {
  await page.evaluate(k => (window as unknown as {MIA_DESK_V2: {select: (k: string) => void}}).MIA_DESK_V2.select(k), key);
  await page.waitForSelector(`.dv-case[data-case="${key}"][data-pending=""]`, {timeout: 10_000});
}
/** Open every folded footer section of the React Desk's list. */
export async function unfoldAll(page: Page) {
  const folded = page.locator('[data-testid="desk-list"] section[data-folded] > button');
  for (let i = 0; i < 10 && await folded.count(); i++) await folded.first().click();
}
/** Click a row of the React Desk (a row in a folded footer section: the sections are opened first). */
export async function selectNew(page: Page, key: string) {
  const row = page.locator(`[data-testid="react-desk"] [data-testid="desk-row"][data-key="${key}"]`);
  if (!(await row.count())) await unfoldAll(page);
  await row.click();
  await page.waitForSelector(`[data-testid="react-desk"][data-case="${key}"][data-pending=""]`, {timeout: 10_000});
}
/** Open the React case card `id` wherever it is: in the grid, or behind "More (n)" (then read from the drawer). */
export async function caseCard(page: Page, id: string) {
  const inGrid = page.locator(`[data-testid="react-desk"] article.ui-card[data-card="${id}"]`);
  if (await inGrid.count()) return inGrid;
  await page.locator('[data-testid="react-desk"] .ui-card-more').click();
  return page.locator(`.ui-drawer [data-more-item="${id}"]`);
}
