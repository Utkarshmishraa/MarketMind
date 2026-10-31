import {test, expect} from './support/test';
import {FORBIDDEN_SOURCE} from '../../lib/ui-core/plain-words.js';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture, unfoldAll, noFramedDeskPaths} from './support/react-desk';

// T-1574: the old Desk's browser suites (tests/e2e/desk-*-ui.cjs), ported check by check to the React Desk on the SAME
// SIMULATED fixture and fixed clock. Ported so far, each test naming its source suite:
//  - desk-case-cards-ui: the KPIs (T-2507 wave 2: Ready, Not takeable now, Alerts today, Favoured side, Room today),
//    each with its value or reason; a click opens its basis in the drawer, Esc closes it
//  - desk-alert-focus-ui: ?focus=latest opens the CRITICAL card (the open trade at its stop)
//  - desk-case-order-ui: T-2507 (design 8.2): an idea's case is in urgency order, Decision first, then Size
//  - desk-loss-warnings-ui: a losing streak is one advisory line over the case (T-2507: the Losses KPI is a Trades fact)
//  - desk-no-timers-ui: a fresh card shows no age chip and no "N s" counter
//  - desk-plain-words-ui: no internal code in the visible text of the list, every case file and the Review
//  - desk-held-families-ui + T-1572: a held card shows its backtest numbers (backtest_hold.figures, the server shape)
// The old suites stay until the switch-over.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('desk-case-cards: the six KPIs with a value or a reason; a KPI opens its basis in the drawer and Esc closes it', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const ids = await page.locator('[data-testid="react-desk"] .ui-kpis [data-kpi]').evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.kpi));
  // T-2507 wave 2 (design 8.2 Desk): open trades, the day net and losses in a row are Trades facts and left this strip
  expect(ids).toEqual(['decide', 'watch', 'alerts', 'nifty', 'room']);
  for (const id of ids) {
    const kpi = page.locator(`[data-testid="react-desk"] [data-kpi="${id}"]`);
    expect(((await kpi.locator('.ui-kpi-value').textContent()) || (await kpi.getAttribute('title')) || '').trim(), `${id}: a value or a reason`).not.toBe('');
  }
  const decide = page.locator('[data-testid="react-desk"] [data-kpi="decide"]');
  await expect(decide.locator('.ui-kpi-value')).toHaveText(/^\d+\s*ideas?$/);
  await decide.click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await expect(drawer).toHaveAttribute('data-drawer', 'kpi:decide');
  await page.keyboard.press('Escape');
  await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
});

// T-2507 B2: the newest CRITICAL is on your trade p3: its one home is Trades, so the focus opens it there
test('desk-alert-focus: ?focus=latest on a trade\'s CRITICAL opens that trade on Trades', async ({page}) => {
  await openNew(page, fx, {query: '?focus=latest'});
  await expect(page).toHaveURL(/\/personal-trades\?trade=p3$/);
});

test('desk-case-order: an idea\'s case is in urgency order, Decision first (top-left), then Size, then Trade levels', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  for (const key of ['q:25100']) {
    await selectNew(page, key);
    const order = await page.locator('[data-testid="react-desk"] .ui-grid article.ui-card[data-card]').evaluateAll(ns => ns
      .map(n => ({id: (n as HTMLElement).dataset.card, r: n.getBoundingClientRect()})).sort((a, b) => a.r.top - b.r.top || a.r.left - b.r.left).map(x => x.id));
    expect(order.slice(0, 3), `${key}: act now (Decision, Size), then watch (Trade levels)`).toEqual(['decision', 'size', 'levels']);
  }
});

test('desk-loss-warnings: three losses in a row are one advisory line over the case (nothing blocked)', async ({page}) => {
  const riskDay = await (await fetch(`${fx.base}/api/ideas/risk-day`)).json();
  riskDay.pattern = {enabled: true, status: 'WARN', facts: {losses_in_a_row: 3, realised_net: -2400},
    checks: [{name: 'loss_streak', label: 'Losing trades in a row today', status: 'WARN', value: 3, limit: 3, text: '3 losing trades in a row today.'}], warnings: []};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/risk-day') ? riskDay : undefined)});
  await readyNew(page);
  await expect(page.locator('[data-testid="react-desk"] [data-kpi="losses"]')).toHaveCount(0);   // T-2507: a Trades fact
  const warn = page.getByTestId('loss-warning');
  await expect(warn).toHaveText(/^⚠ Losing streak: .*3 losing trades in a row.* · Advisory — nothing is blocked$/);
  await expect(warn).toHaveAttribute('data-tone', 'warn');
  await expect(warn).toHaveAttribute('title', /advisory only: nothing is blocked/);
});

test('desk-no-timers: a fresh card shows no age chip and no seconds counter', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  await expect(page.locator('[data-testid="desk-case"] [data-field="age"]')).toHaveCount(0);
  const text = await page.getByTestId('react-desk').innerText();
  expect(text, 'no "N s" counter on the Desk').not.toMatch(/\b\d+\s?s\b(?! ago)/);
});

test('desk-plain-words: no internal code in the list, every case file and the Review', async ({page}) => {
  test.setTimeout(120_000);
  await openNew(page, fx);
  await readyNew(page);
  const found = new Set<string>();
  const scan = async (where: string) => {
    const hits: string[] = await page.evaluate(src => {
      const rx = new RegExp(src, 'g'), out: string[] = [];
      const root = document.querySelector('[data-testid="react-desk"]')?.parentElement || document.body;
      const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) {
        const t = n.textContent || '', el = n.parentElement;
        if (!t.trim() || !el || el.getClientRects().length === 0) continue;
        for (const m of t.matchAll(rx)) out.push(`${m[0]}: "${t.trim().slice(0, 120)}"`);
      }
      return out;
    }, FORBIDDEN_SOURCE);
    hits.forEach(h => found.add(`${where} › ${h}`));
  };
  await scan('list');
  const keys = await page.locator('[data-testid="desk-row"]').evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.key as string));
  for (const key of keys.slice(0, 20)) { await selectNew(page, key); await scan(`case ${key}`); }
  await page.getByTestId('desk-review-open').click();
  await expect(page.getByTestId('desk-review')).toBeVisible();
  // T-1601: one Review section at a time; every section is scanned (the ported ones with their answers drawn)
  const ids = await page.locator('[data-testid="desk-review"] nav button[data-section]').evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.section as string));
  // T-1923 cut this screen to Today, Why no alert and Alert history; the prior section sweep covered retired views.
  expect(ids).toEqual(['today', 'quiet', 'alerts']);
  for (const id of ids) {
    await page.locator(`[data-testid="desk-review"] nav button[data-section="${id}"]`).click();
    const sec = page.locator(`[data-testid="desk-review"] section[data-review="${id}"]`);
    await expect(sec).toBeVisible();
    if (id === 'closed') await expect(page.getByTestId('review-closed-leg').first()).toBeVisible();
    await expect(sec).not.toContainText(/Loading…|Reading the/);
    await scan(`review ${id}`);
  }
  expect([...found]).toEqual([]);
});

test('desk-held-families + T-1572: a held card shows its backtest numbers from backtest_hold.figures', async ({page}) => {
  const snap = JSON.parse(JSON.stringify(fx.snapshot));
  const held = (snap.queue.held || [])[0];
  held.payload = {...held.payload, backtest_family: undefined, backtest_hold: {gate: 'BACKTEST', status: 'HELD_BACKTEST', mode: 'enforce_negative', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS',
    reason: 'backtest expectancy after costs -355 rupees per lot is negative (n 29279)',
    figures: {family: 'STAGED_BREAKDOWN', n: 29279, t1_rate: 0.55, break_even_t1_rate: 0.6, expectancy: -355, stressed_expectancy: -420, as_of: '2026-10-22'}}};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? snap : undefined)});
  await readyNew(page);
  await unfoldAll(page);
  const line3 = page.locator(`[data-testid="desk-row"][data-key="q:${held.event_id}"] [data-field="line3"]`);
  // T-1580: a held card (T-2111: Watch only) shows its levels like every card; the backtest figures are its tooltip
  await expect(line3).toHaveAttribute('title', /STAGED_BREAKDOWN · n 29279 · T1 55% vs break-even 60%/);
  await expect(line3).not.toHaveAttribute('title', /not in this answer/);
  await selectNew(page, `q:${held.event_id}`);
  await expect(await caseCard(page, 'levels')).toBeVisible();
  // T-2507 (design 8.2): the idea's step facts (the backtest gate among them) open in the Decision card's drawer
  await (await caseCard(page, 'decision')).locator('.ui-card-title').click();
  const gateFact = page.locator('.ui-drawer[data-open="true"] .ui-facts .ui-fact')
    .filter({has: page.getByText('Backtest gate', {exact: true})}).locator('dd[data-tone]');
  // the drawer holds the step's headline (what holding means) and its full fact with the reason: both held, in info tone
  await expect(gateFact).toHaveCount(2);
  for (const fact of await gateFact.all()) await expect(fact).toHaveAttribute('data-tone', 'info');
  await expect(gateFact).toHaveText(['Held, watch only, not approvable', /^Held, (?!watch only).*negative expectancy/]);
});
