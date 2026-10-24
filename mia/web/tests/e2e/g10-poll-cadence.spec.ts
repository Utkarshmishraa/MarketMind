// Time-awareness audit G10 (#1, #10; owner 24 Oct "every process is time-aware"): every poll of the web follows the ONE
// session phase the decisions service serves (GET /api/orchestrator/session/mode, read by the shell; lib/poll-cadence).
// Old code: Trades read prices every 1 s and positions every 5 s whenever a position was open, at any hour, and no poll
// (shell, Desk, Market insight) looked at the phase. Request counts on a fixed, installed clock: night = the slow cadence,
// session = the normal one, a phase change and a tab coming back re-read at once. SIMULATED backends only.
import type {Request} from '@playwright/test';
import {test, expect, type Page} from './support/test';
import {mockTrades} from './support/trades-fixtures';

const pathOf = (url: string) => new URL(url).pathname.replace(/^\/mia-backend\/(orchestrator|server|tracker)/, '');
const NIGHT = {mode: 'CLOSED', label: 'Closed', session: 'POST_MARKET', trading_day: true, calendar_verified: true, opens_in_seconds: null, closes_in_seconds: null};
const LIVE = {mode: 'LIVE', label: 'In session', session: 'ACTIVE', trading_day: true, calendar_verified: true, opens_in_seconds: null, closes_in_seconds: 11_000};
const PRICES = '/api/tracker/personal/prices', POSITIONS = '/api/tracker/personal/positions', KITE_POS = '/broker/kite/positions';
const SESSION = '/api/orchestrator/session/mode';

/** Counts backend GETs (the proxies and the web's own API routes) by path; `reset()` starts a new window. */
function counter() {
  let seen: string[] = [];
  return {
    on: (r: Request) => {
      const p = new URL(r.url()).pathname;
      if (r.method() === 'GET' && (p.startsWith('/mia-backend/') || p.startsWith('/api/'))) seen.push(pathOf(r.url()));
    },
    n: (p: string) => seen.filter(s => s === p).length,
    total: () => seen.length,
    byPath: () => seen.reduce((acc: Record<string, number>, p) => ({...acc, [p]: (acc[p] || 0) + 1}), {}),
    reset: () => { seen = []; },
  };
}
/** Records the measured rate on the test and in the run log (the before/after numbers of the audit). */
function report(type: string, d: Record<string, number>) {
  test.info().annotations.push({type, description: JSON.stringify(d)});
  console.log(`G10 ${type}: ${JSON.stringify(d)}`);
}
/** Moves the installed clock `ms` in `step` slices, so each poll's answer lands before the next timer fires. */
async function run(page: Page, ms: number, step: number) {
  for (let t = 0; t < ms; t += step) await page.clock.runFor(step);
}

async function openTrades(page: Page, at: string, session: () => Record<string, unknown>, c: ReturnType<typeof counter>) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: new Date(at)});
  page.on('request', c.on);   // every backend GET (a later route answers some before the shell fixture sees them)
  await mockTrades(page);
  // the phase source: a later route wins over the shell fixture's, so a test can change the phase
  await page.route(`**${SESSION}`, r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(session())}));
  await page.goto('/personal-trades');
  await expect(page.getByTestId('fills-sync')).toBeVisible({timeout: 30_000});
  await run(page, 5_000, 1_000);
  c.reset();
}

test.describe('G10 one poll cadence from the session phase', () => {
  test.describe.configure({timeout: 180_000});

  test('Trades at night with an open position: prices, positions and Kite positions at the slow cadence', async ({page}) => {
    const c = counter();
    await openTrades(page, '2026-10-23T21:00:00+05:30', () => NIGHT, c);   // Fri 23 Oct 2026 21:00 IST
    await run(page, 10 * 60_000, 20_000);                                   // ten minutes of the night
    const perHour = (p: string) => c.n(p) * 6;
    report('requests/hour at night', {prices: perHour(PRICES), positions: perHour(POSITIONS),
      kitePositions: perHour(KITE_POS), sessionMode: perHour(SESSION), allBackend: c.total() * 6});
    report('Trades page reads per path in 10 min at night', c.byPath());
    expect(c.n(PRICES), 'prices in 10 min (old: 600, every 1 s)').toBeLessThanOrEqual(1);
    expect(c.n(POSITIONS), 'positions in 10 min (old: 120, every 5 s)').toBeLessThanOrEqual(1);
    expect(c.n(KITE_POS), 'Kite positions in 10 min (old: 40)').toBeLessThanOrEqual(1);
    expect(c.n(SESSION), 'the phase is still read once a minute').toBeGreaterThanOrEqual(9);
    expect(c.n(SESSION)).toBeLessThanOrEqual(11);
  });

  test('Trades in session: prices every 1 s and positions every 15 s (the load as before)', async ({page}) => {
    const c = counter();
    await openTrades(page, '2026-10-23T11:00:00+05:30', () => LIVE, c);
    await run(page, 60_000, 1_000);
    report('requests/hour in session', {prices: c.n(PRICES) * 60, positions: c.n(POSITIONS) * 60,
      kitePositions: c.n(KITE_POS) * 60, sessionMode: c.n(SESSION) * 60, allBackend: c.total() * 60});
    expect(c.n(PRICES), 'prices in 60 s').toBeGreaterThanOrEqual(30);
    expect(c.n(POSITIONS), 'positions in 60 s (every 15 s)').toBeGreaterThanOrEqual(3);
    expect(c.n(POSITIONS), 'positions in 60 s (G10 decision: not every 5 s)').toBeLessThanOrEqual(6);
    expect(c.n(SESSION), 'session/mode every 15 s').toBeGreaterThanOrEqual(3);
  });

  test('the open re-reads at once: a phase change from closed to in session restarts the 1 s prices poll', async ({page}) => {
    const c = counter();
    let phase: Record<string, unknown> = NIGHT;
    await openTrades(page, '2026-10-23T09:10:00+05:30', () => phase, c);
    await run(page, 3 * 60_000, 20_000);
    expect(c.n(PRICES), 'closed: no fast prices poll').toBeLessThanOrEqual(1);
    phase = LIVE;
    c.reset();
    await run(page, 62_000, 1_000);   // the off-market phase read comes within a minute; the change re-reads every query
    expect(c.n(PRICES), 'in session again: prices every 1 s').toBeGreaterThanOrEqual(3);
    expect(c.n(POSITIONS)).toBeGreaterThanOrEqual(1);
  });

  test('off-market a tab that comes back re-reads at once instead of waiting for its 15 min poll', async ({page}) => {
    const c = counter();
    await openTrades(page, '2026-10-24T11:00:00+05:30', () => ({...NIGHT, mode: 'CLOSED', session: 'WEEKEND', trading_day: false}), c);   // Saturday
    const setHidden = (hidden: boolean) => page.evaluate((h) => {
      Object.defineProperty(document, 'hidden', {configurable: true, get: () => h});
      Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => (h ? 'hidden' : 'visible')});
      document.dispatchEvent(new Event('visibilitychange', {bubbles: true}));   // a real one bubbles to window (React Query listens there)
    }, hidden);
    await setHidden(true);
    await run(page, 5 * 60_000, 20_000);
    c.reset();
    await setHidden(false);
    await run(page, 2_000, 1_000);
    expect(c.n(POSITIONS), 'positions re-read on return').toBeGreaterThanOrEqual(1);
  });
});

test.describe('G10 the Desk polls at the slow cadence off-market', () => {
  test.describe.configure({timeout: 180_000});
  const EMPTY = {items: [], picks: [], signals: [], families: {}, alerts: [], active: [], queue: {items: []}};
  async function openDesk(page: Page, at: string, session: Record<string, unknown>, c: ReturnType<typeof counter>) {
    await page.setViewportSize({width: 1920, height: 1080});
    await page.clock.install({time: new Date(at)});
    // an event stream that never opens (no push, no reconnect churn): every read is a poll
    await page.addInitScript(() => {
      class QuietEventSource extends EventTarget { readyState = 0; url: string; onopen = null; onerror = null; onmessage = null;
        constructor(url: string) { super(); this.url = String(url); } close() { this.readyState = 2; } }
      Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: QuietEventSource});
    });
    page.on('request', c.on);
    await page.route('**/mia-backend/orchestrator/api/orchestrator/**', route => {
      const p = new URL(route.request().url()).pathname;
      if (p.endsWith('/config-context')) return route.fallback();   // MIA's config fixture (support/test.ts)
      return route.fulfill({json: p.endsWith('/session/mode') ? session : EMPTY});
    });
    await page.goto('/orchestrator');
    await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 30_000});
    await run(page, 5_000, 1_000);
    c.reset();
  }
  test('night: the Desk and shell reads drop to a few an hour per source', async ({page}) => {
    const night = counter();
    await openDesk(page, '2026-10-23T21:00:00+05:30', NIGHT, night);
    await run(page, 10 * 60_000, 20_000);
    const nightTotal = night.total();
    report('Desk page backend requests/hour', {night: nightTotal * 6});
    report('Desk page reads per path in 10 min at night', night.byPath());
    // every Desk source is 10-60 s in session (desk-model.js SOURCES); at night each reads at most once in 10 min, the
    // phase read once a minute
    expect(night.n(SESSION)).toBeLessThanOrEqual(11);
    expect(night.n('/api/orchestrator/picks'), 'picks (10 s in session)').toBeLessThanOrEqual(1);
    expect(night.n('/api/orchestrator/observed-signals'), 'observed signals (10 s in session)').toBeLessThanOrEqual(1);
    expect(night.n('/api/orchestrator/desk/watch'), 'NIFTY watch (15 s in session)').toBeLessThanOrEqual(1);
    expect(nightTotal, `all backend reads in 10 min at night: ${nightTotal}`).toBeLessThanOrEqual(60);
  });

  test('session: the Desk sources keep their own periods', async ({page}) => {
    const c = counter();
    await openDesk(page, '2026-10-23T11:00:00+05:30', LIVE, c);
    await run(page, 60_000, 1_000);
    report('Desk page backend requests/hour in session', {all: c.total() * 60});
    expect(c.n('/api/orchestrator/picks'), 'picks every 10 s').toBeGreaterThanOrEqual(4);
    expect(c.n('/api/orchestrator/desk/watch'), 'NIFTY watch every 15 s').toBeGreaterThanOrEqual(3);
  });
});
