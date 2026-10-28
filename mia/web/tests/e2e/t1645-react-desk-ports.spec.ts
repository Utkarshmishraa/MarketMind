import {test, expect, type Page, type Route} from './support/test';
import {caseCard} from './support/react-desk';

// T-1645 (owner 24 Oct 2026: "retire and delete old screen now"): the old Desk's own-fixture browser checks, ported to the
// React Desk at /orchestrator before the old Desk (desk-v2.js and its fixture pages) was deleted. Same SIMULATED answers,
// same fixed clocks, the same facts asserted on the React Desk's list rows and case cards:
//   T-1048 adopt a personal trade (was t1048-adopt-personal-trade.spec.ts), T-1119 family backtest numbers
//   (t1119-desk-family-backtest.spec.ts), T-1120 option risk facts (t1120-desk-risk-facts.spec.ts), T-758 / T-900 broker GTT
//   plan and the current-session watch rows (t758-desk-data.spec.ts). Decision support only: nothing here orders anything.

type Handler = (url: URL, route: Route) => unknown | undefined;
/** The React Desk with every Orchestrator read answered by `handler` (a JSON body), else an empty SIMULATED answer. */
async function openDesk(page: Page, at: string, handler: Handler, size = {width: 1920, height: 1080}) {
  await page.setViewportSize(size);
  await page.clock.setFixedTime(new Date(at));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/**', async route => {
    const url = new URL(route.request().url());
    const own = await handler(url, route);
    if (own === null) return undefined;   // the handler answered the route itself
    return route.fulfill({json: own === undefined ? {items: [], picks: [], signals: [], families: {}, alerts: [], active: [], queue: {items: []}} : own});
  });
  await page.goto('/orchestrator');
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 30_000});
}
const row = (page: Page, key: string) => page.locator(`[data-testid="react-desk"] [data-testid="desk-row"][data-key="${key}"]`);
const desk = (page: Page) => page.getByTestId('react-desk');
const fact = (card: import('@playwright/test').Locator, label: string) => card.locator('.ui-fact').filter({has: card.page().locator('dt', {hasText: new RegExp(`^${label}$`)})}).locator('dd');
const SESSION = {mode: 'LIVE', calendar_verified: true, session: 'ACTIVE', schedule: {verified: true, new_alerts_allowed: true,
  segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}}};

test('T-1048 a personal position offers "Track with this plan" only for one exact hint and records the after-entry adoption', async ({page}) => {
  const AT = '2026-10-05T04:35:00Z';
  const calls: Array<{method: string; body: unknown}> = [];
  const exact = {key: 'personal-1', position_id: 'personal-1', source: 'PERSONAL', name: 'SIMULATED 100 CE', tradingsymbol: 'SIMULATED_100CE', exchange: 'NFO', kind: 'OPTION',
    side: 'BUY', quantity: 100, lots: 1, lot_size: 100, avg_price: 10, ltp: 10.5, opened_at: AT, first_seen: AT, status: 'OPEN', quote_age_seconds: 1,
    quote_stale: false, stop: 8, current_stop: 8, targets: [12], r_multiple_now: 0.25, alerts: [], link: null,
    hint: {idea_ids: ['idea-1'], note: 'matches MIA idea (not approved)'}};
  const ambiguous = {...exact, key: 'personal-2', position_id: 'personal-2', name: 'SIMULATED 200 CE', tradingsymbol: 'SIMULATED_200CE',
    hint: {idea_ids: ['idea-2', 'idea-3'], note: 'matches MIA ideas (not approved)'}};
  await openDesk(page, AT, (url, route) => {
    const endpoint = url.pathname.split('/').at(-1);
    if (route.request().method() === 'POST' && url.pathname.endsWith('/links/adopt')) {
      calls.push({method: route.request().method(), body: route.request().postDataJSON()});
      return {status: 'APPROVED', adopted_after_entry: true, link: {state: 'ENTERED'}};
    }
    if (endpoint === 'monitor') return {version: '1', as_of: AT, view: 'desk', active: [exact, ambiguous], waiting: [],
      queue: {items: [], blocked: [], held: []}, alerts: [], config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}};
    if (endpoint === 'ideas') return {items: [{idea_id: 'idea-1', symbol: 'SIMULATED', kind: 'OPTION', side: 'BUY',
      contract: {tradingsymbol: 'SIMULATED_100CE', option_type: 'CE', lot_size: 100}, status: 'ACTIVE', opened_session: '2026-10-05', events: [{at: AT}]}]};
    if (url.pathname.endsWith('/session/mode')) return SESSION;
    if (endpoint === 'risk-budget') return {one_r: 100, equity: 5000, confirmed: true};
    if (endpoint === 'test-mode') return {enabled: false, allowed: false};
    return undefined;
  });
  await expect(row(page, 'pos:personal-1')).toBeVisible();
  await row(page, 'pos:personal-1').click();
  const track = desk(page).getByRole('button', {name: 'Track with this plan'});
  await expect(track).toBeVisible();
  await row(page, 'pos:personal-2').click();
  await expect(desk(page)).toHaveAttribute('data-case', 'pos:personal-2');
  await expect(track).toHaveCount(0);   // two matching ideas: no guess
  await row(page, 'pos:personal-1').click();
  await track.click();
  await expect.poll(() => calls.length).toBe(1);
  expect(calls).toEqual([{method: 'POST', body: {idea_id: 'idea-1', position_id: 'personal-1'}}]);
  await expect(desk(page)).toContainText('adopted after entry');
  expect(calls.some(call => /orders|place_order|modify_order|cancel_order/i.test(JSON.stringify(call)))).toBe(false);
});

// The old Desk's browser smoke (tests/e2e/smoke.cjs, deleted with it): My trades newest first and stable across a re-read,
// the same row nodes kept (patched in place), and no approve control inside a list row, also for a lifecycle notice or a
// watch row. SIMULATED rows, fixed clock.
test('the browser smoke, ported: My trades newest first and stable across a re-read, rows kept in place, no approve control in a list row', async ({page}) => {
  const T = (h: number) => `2026-10-06T0${h}:00:00+00:00`;
  const pos = (key: string, name: string, openedAt: string) => ({key, position_id: key, name: `SIMULATED ${name}`, tradingsymbol: name.replace(/\s/g, ''),
    exchange: 'NFO', side: 'BUY', kind: 'OPTION', quantity: 75, lots: 1, lot_size: 75, avg_price: 120, ltp: 131, stop: 100, current_stop: 100,
    targets: [150, 180], opened_at: openedAt, opened_at_basis: 'ENTRY', source: 'PERSONAL', status: 'OPEN', alerts: [], link: null});
  const item = (id: string, category: string, eventType: string) => ({event_id: id, category, status: 'PENDING_APPROVAL', title: `SIMULATED ${eventType}`,
    created_at: T(5), event_at: T(5), segment: 'FNO', payload: {event_type: eventType, symbol: 'NIFTY', name: `SIMULATED ${eventType}`}, risk_gate: {verdict: 'N/A'}});
  let ltp = 131;
  await openDesk(page, '2026-10-06T07:00:00Z', url => {
    if (url.pathname.endsWith('/monitor')) {
      ltp += 3;   // every read moves the price, as the old smoke's second version did
      return {version: `v${ltp}`, as_of: T(6), view: 'desk', config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}, waiting: [], alerts: [],
        active: [pos('p-old', 'NIFTY 24400 CE', T(4)), pos('p-new', 'NIFTY 24500 PE', T(6)), pos('p-mid', 'BANKNIFTY 52000 CE', T(5))].map(r => ({...r, ltp})),
        queue: {items: [item('q-entry', 'IDEA', 'ENTRY'), item('q-stop', 'IDEA', 'STOP_HIT')], blocked: [], held: [], watch: [item('q-watch', 'INDEX_PLAN', 'WATCHLIST')], backlog: []}};
    }
    if (url.pathname.endsWith('/session/mode')) return SESSION;
    return undefined;
  });
  const mine = page.locator('[data-testid="desk-list"] section[data-lane="active"] [data-testid="desk-row"]');
  await expect(mine).toHaveCount(3);
  const keys = () => mine.evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.key));
  expect(await keys()).toEqual(['pos:p-new', 'pos:p-mid', 'pos:p-old']);   // newest first
  await mine.evaluateAll(ns => ns.forEach((n, i) => { (n as HTMLElement).dataset.smokeId = String(i); }));
  const before = await mine.first().textContent();
  await page.clock.setFixedTime(new Date('2026-10-06T07:01:00Z'));
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('mia-refresh', {detail: {source: 'spec', at: Date.now()}})));
  await expect.poll(() => mine.first().textContent(), {timeout: 15_000}).not.toBe(before);   // the re-read landed (a new LTP)
  expect(await keys()).toEqual(['pos:p-new', 'pos:p-mid', 'pos:p-old']);   // order stable across the re-read
  expect(await mine.evaluateAll(ns => ns.every(n => (n as HTMLElement).dataset.smokeId !== undefined))).toBe(true);   // same nodes
  await expect(page.locator('[data-testid="desk-row"] button, [data-testid="desk-row"] [role="button"]').filter({hasText: /Approve|Monitor this idea/})).toHaveCount(0);
  for (const key of ['q:q-stop', 'q:q-watch']) {   // a lifecycle notice and a watch row are never approvable
    const r = row(page, key);
    if (!(await r.count())) continue;
    await r.click();
    await expect(page.getByTestId('case-decision').getByRole('button', {name: 'Monitor this idea'})).toHaveCount(0);
  }
});

test('T-1119 the Desk opens the wrapped inbox evidence and shows the family backtest numbers with the small-sample qualifier', async ({page}) => {
  const AT = '2026-10-19T04:35:00Z';
  const card = {event_id: 'event-1119', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: 'SIMULATED backtest fixture', event_at: AT,
    payload: {idea_id: 'idea-1119', event_type: 'IDEA', kind: 'OPTION', side: 'BUY', symbol: 'SIM', price: 100, family: 'SIM_FAMILY',
      contract: {tradingsymbol: 'SIM26OCT100CE', option_type: 'CE', lot_size: 25, underlying: 'SIM'}, detail: {entry: 100, stop: 90, targets: [120]}},
    risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 99, ask: 100}};
  const backtest = {status: 'OK', family: 'SIM_FAMILY', side: 'CE', primary: 'MODELLED|5minute', layers: {
    'MODELLED|5minute': {symbol: {development: null}, universe: {development: {n: 6, t1_rate: .5, expectancy_rupees: 23, baseline: {min_n: 20, sufficient: false}}}}}};
  await openDesk(page, AT, url => {
    if (url.pathname.endsWith('/monitor')) return {version: '1', as_of: AT, view: 'desk', active: [], waiting: [], alerts: [],
      queue: {items: [card], blocked: [], held: []}, config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}};
    if (url.pathname.endsWith('/inbox/event-1119')) return {mode: 'LIVE', view: 'full', item: {...card, backtest}};
    if (url.pathname.endsWith('/session/mode')) return SESSION;
    return undefined;
  });
  await expect(row(page, 'q:event-1119')).toBeVisible();
  await row(page, 'q:event-1119').click();
  await page.waitForSelector('[data-testid="react-desk"][data-case="q:event-1119"][data-pending=""]');
  const evidence = await caseCard(page, 'evidence');
  // T-1512 plain words on the card face; the model's full line (with the ₹ per lot) is the fact's tooltip
  const bt = fact(evidence, 'Backtest');
  await expect(bt).toContainText(/family CE: 6 trades \(too few to judge\)/i);
  await expect(bt).toHaveAttribute('title', /too few trades to judge \(n=6\).*₹23/);
  await expect(desk(page)).not.toContainText('T1 50%');
  await expect(desk(page)).not.toContainText('UNAVAILABLE: not in this payload');
});

test('T-1120 the option risk card uses the returned contract, charges and cash facts', async ({page}) => {
  const AT = '2026-10-19T04:35:00Z';
  const card = {event_id: 'event-1120', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: 'SIMULATED risk fixture', event_at: AT,
    payload: {idea_id: 'idea-1120', event_type: 'IDEA', kind: 'OPTION', side: 'BUY', symbol: 'SIM', price: 100,
      contract: {tradingsymbol: 'SIM26OCT100CE', option_type: 'CE', lot_size: 50, underlying: 'SIM'}, detail: {entry: 100, stop: 50, targets: [150]}},
    risk_gate: {verdict: 'PASS', checks: []}, liquidity: {verdict: 'OK', bid: 99, ask: 100}};
  const sizing = {fit: 'FITS', lots_that_fit: 2, lots_that_fit_by_cash: 2, binding: 'cash', text: 'Lots that fit: 2 (by cash 2). Binding: cash.',
    loss_per_lot_at_stop: 2500, costs_per_lot: 42, slippage_per_lot: 55, loss_per_lot_all_in: 2597, cash_per_lot: 5027.11, worst_case_per_lot: 5027.11,
    unavailable: {}, notes: []};
  await openDesk(page, AT, url => {
    if (url.pathname.endsWith('/monitor')) return {version: '1', as_of: AT, view: 'desk', active: [], waiting: [], alerts: [],
      queue: {items: [card], blocked: [], held: []}, config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}};
    if (url.pathname.endsWith('/inbox/event-1120')) return {mode: 'LIVE', view: 'full', item: {...card, sizing}};
    if (url.pathname.endsWith('/risk-budget')) return {live_cash: 10094.15};
    if (url.pathname.endsWith('/risk-day')) return {open_risk: 0, legs: []};
    if (url.pathname.endsWith('/session/mode')) return SESSION;
    return undefined;
  });
  await row(page, 'q:event-1120').click();
  await page.waitForSelector('[data-testid="react-desk"][data-case="q:event-1120"][data-pending=""]');
  const risk = await caseCard(page, 'risk');
  // the server's sizing facts in plain words (T-1512); nothing worked out on the page
  await expect(fact(risk, '1 lot loses')).toContainText('₹2,597 all-in');
  await expect(fact(risk, 'Lots that fit')).toHaveText('2, cash');
  await expect(fact(risk, 'Kite cash')).toContainText('₹10,094');
  await expect(fact(risk, 'Worst case')).toContainText('₹5,027 per lot');
  await expect(risk).not.toContainText('charges UNAVAILABLE');
  const oneLot = fact(risk, '1 lot loses');
  await expect(oneLot).toHaveAttribute('title', /charges ₹42/);
  await expect(oneLot).toHaveAttribute('title', /slippage ₹55/);
  await expect(oneLot).toHaveAttribute('title', /₹2,597/);
});

test('T-1046 a linked My trade shows its approved plan next to the fill and marks stale R', async ({page}) => {
  const AT = '2026-10-25T06:00:00Z';
  const active = {key: 'plan-position', position_id: 'plan-position', name: 'SIMULATED stock', tradingsymbol: 'SIMULATED', exchange: 'NSE', kind: 'EQUITY',
    side: 'BUY', quantity: 1, avg_price: 101, ltp: 108, opened_at: AT, first_seen: AT, status: 'OPEN', quote_age_seconds: 180,
    quote_stale: true, stop: 95, current_stop: 95, targets: [110, 115], r_multiple_now: 1.4, alerts: [], link: {idea_id: 'plan-idea', entered_at: AT}};
  await openDesk(page, AT, (url) => {
    const endpoint = url.pathname.split('/').at(-1);
    if (endpoint === 'monitor') return {version: '1', as_of: AT, view: 'desk', active: [active], waiting: [], queue: {items: []}, alerts: [],
      config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}};
    if (endpoint === 'ideas') return {items: [{idea_id: 'plan-idea', symbol: 'SIMULATED', kind: 'EQUITY', status: 'ACTIVE', entry: 100,
      stop: 95, targets: [110, 115], plan_exit_at: '2026-10-25T15:15:00+05:30', opened_session: '2026-10-25', events: [{at: AT}]}]};
    if (url.pathname.endsWith('/session/mode')) return SESSION;
    if (endpoint === 'risk-budget') return {one_r: 100, equity: 5000, confirmed: true};
    if (endpoint === 'test-mode') return {enabled: false, allowed: false};
    return undefined;
  });

  const held = row(page, 'pos:plan-position');
  await expect(held).toBeVisible();
  await held.click();
  await page.waitForSelector('[data-testid="react-desk"][data-case="pos:plan-position"][data-pending=""]');
  const trade = await caseCard(page, 'trade');
  await expect(fact(trade, 'Plan entry')).toContainText('100.00');
  await expect(fact(trade, 'Trade R')).toContainText('1.40 R');
  await expect(fact(trade, 'Trade R')).toContainText('last quote');
  await expect(fact(trade, 'LTP')).toContainText('stale as of');
  await expect(trade).not.toContainText(/P&L/i);
});

for (const [width, height] of [[1920, 1080], [1366, 768]] as const) {
  test(`T-758 / T-900 at ${width}: the broker GTT plan is a visible fact on My trade; only the current session's watch rows`, async ({page}) => {
    const AT = '2026-10-14T04:35:00Z';
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    const broker = {status: 'AVAILABLE', as_of: AT, triggers: [
      {label: 'STOP_TRIGGER', trigger: 8, price: 7.9, quantity: 2, covers_position: true},
      {label: 'TARGET_TRIGGER', trigger: 12, price: 11.9, quantity: 2, covers_position: true}]};
    const active = {key: 'p1', position_id: 'p1', name: 'SYNTHETIC CE', tradingsymbol: 'SYNTHETIC_CE', exchange: 'NFO', kind: 'OPTION',
      side: 'BUY', quantity: 2, lots: 1, lot_size: 2, avg_price: 10, ltp: 11, pnl: 2, opened_at: AT, first_seen: AT, opened_at_basis: 'FIRST_FILL',
      status: 'OPEN', quote_age_seconds: 1, quote_stale: false, stop: null, current_stop: 7.9, current_stop_source: 'BROKER_GTT',
      targets: [], broker_gtt: broker, r_multiple_now: null, alerts: [], link: null};
    await openDesk(page, AT, url => {
      const endpoint = url.pathname.split('/').at(-1);
      if (endpoint === 'monitor') return {version: '1', as_of: AT, view: 'desk', active: [active], waiting: [], queue: {items: []}, alerts: [],
        config: {quote_stale_seconds: 120}, closed_today: {count: 0, items: []}};
      if (endpoint === 'ideas') return {items: [
        {idea_id: 'old', symbol: 'OLD SYNTHETIC', kind: 'OPTION', side: 'BUY', contract: {tradingsymbol: 'OLD_CE', option_type: 'CE', lot_size: 2}, status: 'APPROACHING', opened_session: '2026-10-09', events: [{at: '2026-10-09T04:00:00Z'}]},
        {idea_id: 'today', symbol: 'CURRENT SYNTHETIC', kind: 'OPTION', side: 'BUY', contract: {tradingsymbol: 'CURRENT_CE', option_type: 'CE', lot_size: 2}, status: 'APPROACHING', opened_session: '2026-10-14', events: [{at: AT}]}]};
      if (url.pathname.endsWith('/session/mode')) return SESSION;
      if (endpoint === 'risk-budget') return {one_r: 100, equity: 5000, confirmed: true};
      if (endpoint === 'test-mode') return {enabled: false, allowed: false};
      return undefined;
    }, {width, height});
    const held = row(page, 'pos:p1');
    await expect(held).toBeVisible();
    const today = row(page, 'appr:today');
    if (!(await today.count())) await page.getByTestId('watch-more').first().click();   // T-2111: Watch only opens its rows from its head
    await expect(today).toBeAttached();
    await expect(row(page, 'appr:old')).toHaveCount(0);   // an earlier session's watch is not today's
    await expect(held).not.toContainText('NO STOP');
    await held.click();
    await page.waitForSelector('[data-testid="react-desk"][data-case="pos:p1"][data-pending=""]');
    // T-900: a VISIBLE fact line on the My trade card, beside MIA's stop (not only a note or a tooltip)
    const trade = await caseCard(page, 'trade');
    const gtt = fact(trade, 'Broker GTT');
    await expect(gtt).toHaveCount(1);
    await expect(gtt).toBeVisible();
    for (const text of ['SL 8.00', 'Target 12.00', 'qty 2']) await expect(gtt).toContainText(text);
    if (width >= 1366) await expect(gtt).toBeInViewport({ratio: 1});
    // the full broker plan (limit prices, "execution is not guaranteed") is the card's note, one click away
    await trade.locator('[data-card-details], [data-card-more]').first().click();
    const full = page.locator('.ui-drawer[data-open="true"], [data-testid="react-desk"] article.ui-card[data-card="trade"]');   // the drawer or the card grown in place
    await expect(full.filter({hasText: 'limit 7.90'})).toHaveCount(1);
    await expect(full.filter({hasText: 'limit 7.90'})).toContainText('execution is not guaranteed');
    expect(errors).toEqual([]);
  });
}
