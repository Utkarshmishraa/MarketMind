import {test, expect, type Page, type Request} from './support/test';
import {mockInsightContext} from './support/config-context';
import {LAYOUT} from '../../lib/ui-layout.js';
import {orderSections} from '../../lib/urgency.js';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1402 P4 (T-1394 spec 6.4; owner froze the one layout 22 Oct ~20:50): Options (was Insight) on the one-layout template.
// SIMULATED Insight payloads (tests/market-insight-fixtures.js) on top of the shell fixtures; fixed clock; layout numbers
// from mia/config/ui/layout.json. FUNCTIONAL: six KPIs from ONE read of oi/analytics with ages; the cards (OI ladder,
// change in OI, what this means, max pain, near-the-money, liquidity and cost, the index's day, rules · reference, the ten
// chart / table drawers and the other index pair); header tabs NIFTY · BANKNIFTY and deep links. UX: no spot or index
// price on the page (Market panel), each Insight URL read once, nothing scrolls the page. Fails on the old page: context
// band with the spot, its own market/indices and fyers/status reads, oi/analytics read three times in 10 s.
const SIZES = [[1366, 768, '1366'], [1920, 1080, '1920']] as const;
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const BANK_OI = {...F.OI, symbol: 'BANKNIFTY', atm_strike: 54900, spot_price: 54925.7, max_pain: 55000,
  walls: {...F.OI.walls, support_strike: 54500, resistance_strike: 55500}};

async function mockOptions(page: Page, onRequest?: (r: Request) => void, session?: Record<string, unknown>) {
  await mockShell(page, {onRequest, ...(session ? {session} : {})});
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(new URL(r.request().url()).pathname.endsWith('/BANKNIFTY') ? BANK_OI : F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
}

async function openOptions(page: Page, path = '/market-insight', w = 1366, h = 768) {
  await page.setViewportSize({width: w, height: h});
  await page.goto(path);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

for (const [phase, session] of [['preopen', {mode: 'PRE_OPEN'}], ['session', {mode: 'LIVE'}], ['closed', {mode: 'CLOSED'}]] as const) {
  test(`T-1876 Options follows ${phase} order.json and marks every card on the shared urgency scale`, async ({page}) => {
    await page.clock.install({time: new Date(F.NOW)});
    await mockOptions(page, undefined, session);
    await openOptions(page);
    const grid = page.locator('.ui-grid');
    const rows = await grid.locator(':scope > .ui-card').evaluateAll(els => els.map(el => ({id: el.getAttribute('data-card'), urgency: el.getAttribute('data-urgency')})));
    const ids = rows.map(row => row.id);
    const levels = Object.fromEntries(rows.map(row => [row.id, row.urgency]));
    expect(ids).toEqual(orderSections('options', phase, id => levels[id]).filter(id => ids.includes(id)));
    expect(rows.every(row => ['act', 'watch', 'info'].includes(row.urgency || ''))).toBe(true);
  });
}

for (const [w, h, bp] of SIZES) {
  test(`T-1402 Options at ${w}x${h}: six KPIs from one OI read, the card grid, no spot price, nothing scrolls`, async ({page}) => {
    const reads: string[] = [];
    await page.clock.install({time: new Date(F.NOW)});
    page.on('request', r => { const p = new URL(r.url()).pathname; if (p.includes('/api/market-insight/')) reads.push(p.replace(/^.*\/api\/market-insight\//, '')); });
    await mockOptions(page);
    await openOptions(page, '/market-insight', w, h);
    await page.clock.runFor(9_000);   // the first 10 s of the page
    const layout = LAYOUT.bp[bp as '1366' | '1920'];
    expect(await page.locator('.ui-kpis [data-kpi]').evaluateAll(els => els.map(e => e.getAttribute('data-kpi')))).toEqual(['atm', 'puts', 'calls', 'pcr', 'straddle', 'share']);
    await expect(page.locator('.ui-kpis')).toHaveAttribute('data-kpi-visible', String(layout.kpis));
    await expect(page.locator('[data-kpi="atm"] .ui-kpi-value')).toHaveText('25000strike');
    await expect(page.locator('[data-kpi="puts"] .ui-kpi-value')).toHaveText('24900');
    await expect(page.locator('[data-kpi="pcr"] .ui-kpi-change')).toHaveText('more puts');
    // T-1445: a fresh figure shows no age chip (its exact time "updated HH:MM:SS" is the tooltip); stale / closed show a coarse chip
    for (const k of await page.locator('.ui-kpis [data-kpi]:not([data-kpi-hidden])').evaluateAll(els => els.map(e => ({id: e.getAttribute('data-kpi'),
      age: e.querySelector('.ui-kpi-age')!.textContent, state: e.getAttribute('data-age'), title: e.getAttribute('title') || ''})))) {
      if (k.state === 'fresh') { expect(k.age, `${k.id} age`).toBe(''); expect(k.title, `${k.id} exact time`).toMatch(/updated \d\d:\d\d:\d\d/); }
      else expect(k.age, `${k.id} age`).toMatch(/^STALE · \d+ (min|h|d)$|^Closed · \d\d:\d\d$/);
    }
    const cards = await page.locator('.ui-grid > .ui-card').evaluateAll(els => els.map(e => e.getAttribute('data-card')));
    expect([...cards, 'more']).toEqual(expect.arrayContaining(['ladder', 'change', 'means', 'pain', 'atm']));
    // one fact, one place: the spot / index price is only in the Market panel
    const text = await page.locator('[data-ui-page]').innerText();
    expect(text).not.toMatch(/spot 25,010|22,687\.65|India VIX/);   // the day-line scale keeps its low / high labels
    // each Insight URL once in the first 10 s; no market/indices or fyers/status read of the page's own
    const count = (p: string) => reads.filter(x => x.startsWith(p)).length;
    expect(count('oi/analytics/NIFTY'), 'oi/analytics read once').toBe(1);
    expect(count('signals/atm-signals'), 'atm-signals read once').toBe(1);
    expect(count('market/indices') + count('fyers/status'), 'no indices or provider read of the page').toBe(0);
    const scroll = await page.evaluate(() => document.scrollingElement!.scrollHeight > document.scrollingElement!.clientHeight + 1);
    expect(scroll).toBe(false);
  });
}

test('T-1402 Options: the BANKNIFTY header tab switches the data; deep links still open their index', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await openOptions(page);
  const tabs = page.getByTestId('shell-header').getByTestId('page-tabs');
  await expect(tabs.getByRole('link')).toHaveText(['NIFTY', 'BANKNIFTY']);
  await tabs.getByRole('link', {name: 'BANKNIFTY'}).click();
  await expect(page.getByTestId('market-insight-screen')).toHaveAttribute('data-symbol', 'BANKNIFTY');
  await expect(page.locator('[data-kpi="atm"] .ui-kpi-value')).toHaveText('54900strike');
  await expect(tabs.getByRole('link', {name: 'BANKNIFTY'})).toHaveAttribute('aria-current', 'page');
  await page.goto('/market-insight?index=BANKNIFTY&q=q3');
  await expect(page.getByTestId('market-insight-screen')).toHaveAttribute('data-symbol', 'BANKNIFTY', {timeout: 30_000});
});

test('T-1402 Options keeps every feature (inventory INS-xx): index pair, ten chart and table drawers, question views, ladder', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await openOptions(page);
  const tools = page.getByTestId('mi-tools');
  await expect(tools.getByRole('group', {name: 'Index pair'})).toBeVisible();
  await expect(tools.getByRole('group', {name: 'Context index'})).toBeVisible();
  await expect(tools.locator('[data-drawer-launcher]')).toHaveCount(10);
  await expect(page.getByTestId('mi-ladder')).toBeAttached();
  // card fit (23 Oct): each question's card shows its facts; its whole view is the card's drawer (title click)
  const CARD: Record<string, string> = {q2: 'change', q3: 'liquidity', q5: 'move', ref: 'ref'};
  for (const q of ['q2', 'q3', 'q5', 'ref']) {
    await expect(page.locator(`[data-card="${CARD[q]}"] [data-question-compact="${q}"]`), `${q} facts in the card`).toBeAttached();
    await page.locator(`[data-card="${CARD[q]}"] .ui-card-title`).click();
    await expect(page.locator(`.ui-drawer[data-open="true"] [data-question="${q}"]`), `${q} view in the drawer`).toBeAttached();
    if (q === 'q3') await expect(page.locator('.ui-drawer[data-open="true"] [data-question="q3"]')).toContainText('Charges and slippage are not included in this snapshot');
    await page.keyboard.press('Escape');
  }
  await page.locator('[data-card="means"] .ui-card-title').click();   // OI concentration (q1) is the drawer of "What this means"
  await expect(page.locator('.ui-drawer[data-open="true"] [data-question="q1"]')).toBeAttached();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('market-insight-source')).toBeAttached();
  await tools.locator('[data-drawer-launcher="oiTable"] button').click();
  await expect(page.getByRole('dialog').first()).toBeVisible();
  await page.keyboard.press('Escape');
  // the other pair: FINNIFTY & MIDCAP
  await tools.getByRole('group', {name: 'Index pair'}).getByRole('button', {name: 'FINNIFTY & MIDCAP'}).click();
  await expect(page.getByTestId('market-insight-screen')).toHaveAttribute('data-symbol', 'FINNIFTY');
});

test('Options explains why the volatility chart is unavailable during the index freeze', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json({...F.OPEN, index_frozen: true})));
  await openOptions(page);
  await page.locator('[data-card="liquidity"] .ui-card-title').click();
  await expect(page.locator('.ui-drawer[data-open="true"] [data-viz="iv-smile"]'))
    .toHaveText('The volatility chart is unavailable while index prices are frozen.');
});

test('T-1402 Options: no layout shift on load and across three polls (CLS 0)', async ({page}) => {
  await page.addInitScript(() => {
    const w = window as unknown as {__cls: number; __shifts: string[]};
    w.__cls = 0; w.__shifts = [];
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Element; previousRect?: DOMRectReadOnly; currentRect?: DOMRectReadOnly}[]}[]) {
        if (e.hadRecentInput) continue;
        // this page's own content only: the Market & status panel's index prices are the shell's (a changed price is a
        // different width in the same cell) and have their own owner and budget
        const own = (e.sources || []).some(x => { const n = x.node as Node | undefined; const el = n && n.nodeType === 3 ? n.parentElement : (n as Element | undefined); return Boolean(el?.closest('[data-ui-page]')); });
        if (!own) continue;
        w.__cls += e.value;
        // T-2115: the moved card's rects and every card's height at the shift, so a growing card above it is named
        const cardsNow = [...document.querySelectorAll<HTMLElement>('.ui-grid > [data-card]')].map(c => `${c.dataset.card}:${Math.round(c.getBoundingClientRect().height)}`).join(' ');
        w.__shifts.push(`${e.value.toFixed(4)} (cards ${cardsNow}): ${(e.sources || []).map(x => x.node ? `${x.node.nodeName}.${(x.node as HTMLElement).className || ''}[${(x.node.parentElement?.closest('[data-card],[data-kpi]') as HTMLElement | null)?.dataset.card || (x.node.parentElement?.closest('[data-kpi]') as HTMLElement | null)?.dataset.kpi || x.node.parentElement?.className || ''}:${(x.node.textContent || '').slice(0, 14)}] y ${Math.round(x.previousRect?.y ?? 0)} -> ${Math.round(x.currentRect?.y ?? 0)}` : '?').join(', ')}`);
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
  await page.clock.install({time: new Date(F.NOW)});
  await mockOptions(page);
  await openOptions(page);
  for (let i = 0; i < 3; i++) await page.clock.runFor(15_000);
  const {cls, shifts} = await page.evaluate(() => { const w = window as unknown as {__cls: number; __shifts: string[]}; return {cls: w.__cls, shifts: w.__shifts}; });
  expect(cls, `layout shifts: ${shifts.join(' | ')}`).toBeLessThanOrEqual(0.001);
});

// Gate aaab946c (CLS 0.0011): the Near-the-money card drew a one-line "loading" body, then its four rows; the grid measured
// a different fit for the two (CardGrid's tight padding), so its footer moved 4 px when the ATM ±2 read landed after the
// first paint (in the gate in the same frame as the shell's first index prices). Deterministic here: the ATM ±2 answer is
// held until the card is painted loading. Fails on the old body (footer 553 -> 557 px, a layout shift inside the card).
test('T-1402 Options: the Near-the-money card does not move when its ATM ±2 read lands after the first paint', async ({page}) => {
  await page.addInitScript(() => {
    const w = window as unknown as {__atmShifts: string[]};
    w.__atmShifts = [];
    new PerformanceObserver(list => {
      for (const e of list.getEntries() as unknown as {value: number; sources?: {node?: Node; previousRect: DOMRectReadOnly; currentRect: DOMRectReadOnly}[]}[]) {
        for (const x of e.sources || []) {
          const el = x.node && x.node.nodeType === 3 ? x.node.parentElement : (x.node as Element | undefined);
          if (el?.closest('[data-card="atm"]')) w.__atmShifts.push(`${el.nodeName}.${el.className}: y ${x.previousRect.y} -> ${x.currentRect.y}, h ${x.previousRect.height} -> ${x.currentRect.height}`);
        }
      }
    }).observe({type: 'layout-shift', buffered: true});
  });
  await page.clock.install({time: new Date(F.NOW)});
  await mockOptions(page);
  let release!: () => void;
  const held = new Promise<void>(r => { release = r; });
  await page.route('**/api/market-insight/signals/atm-signals*', async r => { await held; await r.fulfill(json(F.ATM)); });
  await openOptions(page);
  const card = page.locator('[data-card="atm"]');
  await expect(card.getByText(/Loading the ATM ±2 rows/)).toBeVisible();
  const foot = await card.locator('.ui-card-foot').boundingBox();
  release();
  await expect(card.getByTestId('near-money')).toBeVisible();
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  expect(await card.locator('.ui-card-foot').boundingBox(), 'the footer keeps its place').toEqual(foot);
  const shifts = await page.evaluate(() => (window as unknown as {__atmShifts: string[]}).__atmShifts);
  expect(shifts, 'layout shifts inside the Near-the-money card').toEqual([]);
});

test('Options explains missing liquidity in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json({...F.CHAIN, strikes: []})));
  await openOptions(page);
  await page.locator('[data-card="liquidity"] .ui-card-title').click();
  const liquidity = page.locator('.ui-drawer[data-open="true"] [data-question="q3"]');
  await expect(liquidity).toContainText('Liquidity details are not available: this contract is missing from the loaded option chain.');
  await expect(liquidity).not.toContainText('UNAVAILABLE');
});

test('Options explains index-day gaps without internal codes', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await openOptions(page);
  await page.locator('[data-card="move"] .ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await drawer.getByRole('button', {name: 'About: NIFTY today'}).click();
  const info = page.locator('[data-popover-panel]:visible');
  await expect(info).toContainText('Previous session high and low are not available');
  await expect(info).toContainText('An index has no traded volume, so VWAP does not apply');
  await expect(info).not.toContainText(/UNAVAILABLE|D-002|event_calendar\.yaml/);
});

test('Options labels a liquidity check with missing volume in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  const chain = {...F.CHAIN, strikes: F.CHAIN.strikes.map(row => row.strikePrice === F.CHAIN.atm_strike
    ? {...row, CE: {...row.CE, totalTradedVolume: null}} : row)};
  await page.route('**/api/market-insight/market/option-chain/*', route => route.fulfill(json(chain)));
  await openOptions(page);
  await page.locator('[data-card="liquidity"] .ui-card-title').click();
  const volume = page.locator('.ui-drawer[data-open="true"] [data-question="q3"] [data-check="Volume today"]');
  await expect(volume).toContainText('Not available');
  await expect(volume).toContainText('volume missing from this snapshot');
  await expect(volume).not.toContainText('UNAVAILABLE');
});

test('Options describes a missing bid, ask and last price in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  const chain = {...F.CHAIN, strikes: F.CHAIN.strikes.map(row => row.strikePrice === F.CHAIN.atm_strike
    ? {...row, CE: {...row.CE, bidprice: null, askPrice: null, lastPrice: null}} : row)};
  await page.route('**/api/market-insight/market/option-chain/*', route => route.fulfill(json(chain)));
  await openOptions(page);
  await page.locator('[data-card="liquidity"] .ui-card-title').click();
  const question = page.locator('.ui-drawer[data-open="true"] [data-question="q3"]');
  const bidAsk = question.locator('[data-viz="bid-ask"]');
  const cost = question.locator('[data-viz="cost"]');
  await expect(bidAsk).toContainText('Bid and ask are not available: no depth in this snapshot');
  await expect(cost).toContainText('Last price is not available');
  await expect(bidAsk).not.toContainText('UNAVAILABLE');
  await expect(cost).not.toContainText('UNAVAILABLE: no last price');
});

test('Options explains an empty OI change chart in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.route('**/api/market-insight/oi/analytics/*', route => route.fulfill(json({...F.OI, strike_comparison: []})));
  await openOptions(page);
  await page.locator('[data-card="means"] .ui-card-title').click();
  const question = page.locator('.ui-drawer[data-open="true"] [data-question="q1"]');
  await expect(question).toContainText('Change in open interest is not available: no strike data in this snapshot.');
  await expect(question).not.toContainText('UNAVAILABLE');
});

test('Options explains when the open-interest snapshot has no strike data', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json({...F.OI, strike_comparison: []})));
  await openOptions(page);
  await expect(page.getByTestId('mi-ladder')).toContainText('No strike data in this open-interest snapshot.');
});

test('Options explains frozen index values in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockOptions(page);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json({...F.OPEN, index_frozen: true})));
  await openOptions(page);
  const banner = page.locator('[data-kind="stale"]').filter({hasText: 'futures are not available as a live proxy'});
  await expect(banner).toContainText('Spot-based values are not available during this window.');
  await expect(banner).toContainText('NIFTY futures are not available as a live proxy in the Insight feed.');
  await expect(banner).not.toContainText('UNAVAILABLE');
});
