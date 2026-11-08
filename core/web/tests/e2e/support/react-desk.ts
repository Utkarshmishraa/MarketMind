// T-1574 / T-3266: the Desk's spec helpers. The Desk runs inside the app shell and reads ONE prepared view
// (GET /api/ideas/desk/view, built by core/ideas/desk_view.py); every other ideas read of the shell goes through the app's
// proxy (/api/ideas/...) to the SIMULATED backend (tests/e2e/desk-fixture.cjs). The Desk view answer is `fx.view`
// (SIMULATED rows a spec may replace). Fixed clock: the fixture's T0 (11:30 IST).
import path from 'node:path';
import type {Page} from '@playwright/test';
import {type ShellMockOptions, mockShell} from './shell-fixtures';

const DESK_FIXTURE = path.resolve(__dirname, '../../../../../tests/e2e/desk-fixture.cjs');
// eslint-disable-next-line @typescript-eslint/no-require-imports
const fixture = require(DESK_FIXTURE);
export const T0: number = fixture.T0;

export type DeskRow = {key: string; band: 'act' | 'watch' | 'info'; group: string; label: string; status: string;
  numbers: {name: string; value: string}[]; why: string | null; at: string | null; kind: string; href?: string | null};
/** A SIMULATED Desk view body in the server's shape (core/ideas/desk_view.py build). */
export function deskView(rows: DeskRow[] = DESK_ROWS): Record<string, unknown> {
  return {view: 'desk', version: `sim-${rows.length}`, rows, day: {text: 'SIMULATED day: 3 setups, 2 ready.', alert_load: 'green'},
    parts: {ideas: {state: 'ok'}, positions: {state: 'ok'}, alerts: {state: 'ok'}, index: {state: 'ok'}},
    kpis: [{key: 'ready', label: 'Ready', value: String(rows.filter(r => r.status === 'Ready').length)}, {key: 'alerts', label: 'Alerts today', value: '4'},
      {key: 'nifty', label: 'NIFTY day', value: 'up +0.40%'}],
    index: [{key: 'NIFTY', label: 'NIFTY 50', value: '25,100.00 · +100.00 (+0.40%) · up', direction: 'up'}],
    built_at: new Date(T0).toISOString(), build_ms: 0.4};
}
const at = (min: number) => new Date(T0 - min * 60_000).toISOString();
export const DESK_ROWS: DeskRow[] = [
  {key: 'idea:E1', band: 'act', group: 'index_option', label: 'Buy NIFTY NOV 25300 CE (SIMULATED)', status: 'Ready', kind: 'idea', at: at(4),
    numbers: [{name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'T1', value: '140.00'}, {name: 'OI', value: '1,520 lots'},
      {name: 'Spread', value: '0.8%'}], why: 'Proven family · all checks pass'},
  {key: 'position:P1', band: 'act', group: 'position', label: 'NIFTY NOV 25000 PE (SIMULATED)', status: 'At stop', kind: 'position', at: at(40),
    numbers: [{name: 'Now', value: '99.00'}, {name: 'Stop', value: '100.00'}], why: 'Price 99.00 is through the stop 100.00.', href: '/personal-trades'},
  {key: 'idea:E2', band: 'watch', group: 'stock_option', label: 'Buy INFY NOV 1500 CE (SIMULATED)', status: 'Watch', kind: 'idea', at: at(12),
    numbers: [{name: 'Entry', value: '42.00'}, {name: 'Stop', value: '35.00'}], why: 'Waiting for the entry price.'},
  {key: 'idea:E3', band: 'info', group: 'stock', label: 'Buy SBIN (SIMULATED)', status: 'Held', kind: 'idea', at: at(60), numbers: [], why: null},
];

export interface DeskFixture {
  base: string;
  posts: {path: string; note?: string; key?: string}[];
  /** reads or writes of a retired address (the framed old Desk's bare /api/orchestrator paths, /mia-backend) (must stay empty) */
  stray: string[];
  /** the Desk view answer (a spec may replace it) */
  view: Record<string, unknown>;
  close: () => Promise<void>;
}
export async function startDeskFixture(): Promise<DeskFixture> {
  const f = fixture.createServer();
  await new Promise<void>(r => f.server.listen(0, '127.0.0.1', () => r()));
  const base = `http://127.0.0.1:${f.server.address().port}`;
  return {base, posts: f.posts, stray: [], view: deskView(), close: () => new Promise<void>(r => f.server.close(() => r()))};
}
/** the app's orchestrator proxy prefix (lib/front-door-routes.json proxies) */
export const PROXY = '/api/ideas';
type Override = (u: URL) => unknown | undefined | Promise<unknown | undefined>;

/** The Desk inside the app shell. `override(url)` may answer a read itself (a JSON body), else the Desk view answer or the fixture does. */
export async function openNew(page: Page, fx: DeskFixture, {query = '', override, fixedTime, shell}: {query?: string; override?: Override; fixedTime?: Date; shell?: ShellMockOptions} = {}) {
  await mockShell(page, shell);
  const toFixture = async (route: import('@playwright/test').Route) => {
    const u = new URL(route.request().url());
    const own = override ? await override(u) : undefined;
    if (own !== undefined) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(own)});
    if (u.pathname.endsWith('/api/ideas/desk/view')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(fx.view)});
    return route.fulfill({response: await route.fetch({url: `${fx.base}${u.pathname}${u.search}`})});
  };
  const fixtureOrigin = new URL(fx.base).origin;
  await page.route(u => u.origin !== fixtureOrigin && /^\/(?:api\/orchestrator|mia-backend)\//.test(u.pathname), route => {
    fx.stray.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    return route.fulfill({status: 404, contentType: 'application/json', body: '{"detail":"framed Desk path"}'});
  });
  await page.route(u => u.origin !== fixtureOrigin && u.pathname.startsWith(`${PROXY}/`), toFixture);
  await page.clock.setFixedTime(fixedTime ?? new Date(T0));
  await page.goto(`/orchestrator${query}`);
}
/** After each Desk test, no read or write went to a retired address. */
export function noFramedDeskPaths(fx: DeskFixture) {
  const seen = fx.stray.splice(0);
  if (seen.length) throw new Error(`the Desk used a retired path: ${[...new Set(seen)].join(', ')}`);
}
export async function readyNew(page: Page) {
  await page.waitForSelector('[data-testid="desk-view"] [data-testid="desk-row"]', {timeout: 30_000});
}
/** Open every folded section of the Desk's list. */
export async function unfoldAll(page: Page) {
  const folded = page.locator('[data-testid="desk-list"] [data-folded] button[aria-expanded="false"]');
  for (let i = 0; i < 10 && await folded.count(); i++) await folded.first().click();
}
