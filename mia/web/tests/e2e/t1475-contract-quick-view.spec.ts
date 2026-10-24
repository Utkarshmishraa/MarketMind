import fs from 'node:fs';
import path from 'node:path';
import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import {NOW, OPEN_A, OPEN_B, POSITIONS, mockTrades} from './support/trades-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1475 (owner 23 Oct 21:20: "when we get a contract details we always have to jump to chart page to see the
// details"): ONE Contract quick view in the shared right-side drawer, opened from Trades (list row and trade file), the
// Options chain, the Alert box and the Desk framed in the shell (its postMessage). SIMULATED backends, fixed clock.
// FUNCTIONAL: today's 5-minute chart is drawn, the last price names its source, MIA levels and YOUR GTT are listed apart,
// OI / IV / spread show for a chain leg, "Open full chart" points at the Charts page for that contract. UX: Enter / Space
// open it, Esc closes it (opened from an Options chart drawer it replaced, Esc goes back to that one: T-1666), focus returns to what opened it, a fresh
// price shows no ticking age. Fails on the old app: no quick view existed (no `.ui-drawer[data-drawer="quick-view"]`),
// the Desk had no way to open one, and a contract name was plain text everywhere but the Charts page.

const REPO = path.resolve(__dirname, '../../../..');
const QV = '.ui-drawer[data-drawer="quick-view"]';
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

/** 5-minute candles of one IST day from 09:15 until `untilHm` (SIMULATED zig-zag around `base`). */
function candles(day: string, untilHm: string, base: number) {
  const start = Math.floor(Date.parse(`${day}T09:15:00+05:30`) / 1000), end = Math.floor(Date.parse(`${day}T${untilHm}:00+05:30`) / 1000);
  const out = [];
  for (let t = start, i = 0; t + 300 <= end; t += 300, i++) {
    const o = base + (i % 4) * 0.2, c = base + ((i + 1) % 4) * 0.2;
    out.push({time: t, open: o, high: Math.max(o, c) + 0.1, low: Math.min(o, c) - 0.1, close: c, volume: 1000 + i});
  }
  return out;
}
const asked: string[] = [];
async function mockQuickReads(page: Page, day: string, until: string) {
  await page.route('**/zerodha/candles/history*', r => { asked.push(r.request().url()); return r.fulfill(json({source: 'kite (SIMULATED)', candles: candles(day, until, 6.5)})); });
  await page.route('**/api/orchestrator/ideas*', r => r.fulfill(json({ideas: []})));
}

async function expectQuickView(page: Page, title: RegExp) {
  const drawer = page.locator(QV);
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId('quick-view-title')).toHaveText(title);
  await expect(drawer.getByTestId('quick-view-chart')).toHaveAttribute('data-state', 'ok', {timeout: 20_000});
  await expect(drawer.locator('[data-testid="quick-view-chart"] canvas').first()).toBeVisible();
  return drawer;
}

// O1 with the Tracker's one price block (T-1327) and its level block (T-1311): MIA rule stop vs your broker GTT.
const PRICED_A = {...OPEN_A, price: {ltp: 6.87, price_at: new Date(NOW.getTime() - 4000).toISOString(), source: 'KITE_WS_TICK', age_seconds: 4, delayed: false, label: 'live · Kite stream'},
  level_sources: {mia: {stop: 4.05, initial_stop: 4.05, trailed: false, targets: [8.7, 10.85, 13.3]}, yours: {gtt_stop: 5, gtt_target: null, own_stop: null}}};

test('T-1475 Trades: the list row name and the trade file title open the quick view; chart, price, MIA vs YOUR levels; Esc / Close return focus', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockTrades(page, {positions: {...POSITIONS, items: [PRICED_A, OPEN_B, ...POSITIONS.items.slice(2)]}});
  await mockQuickReads(page, '2026-10-23', '12:00');
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await expect(page.locator(QV)).toHaveCount(0);   // nothing is drawn (or read) before it is asked for

  // mouse: the contract name in the list row (the row also selects the trade)
  const row = page.getByTestId('trade-row').filter({hasText: 'KALYANKJIL'});
  await row.locator('[data-quick-view="name"]').click();
  const drawer = await expectQuickView(page, /KALYANKJIL OCT 530 PE \(SIMULATED\)/);
  expect(asked.some(u => /symbol=KALYANKJILOCT530PESIM/.test(u) && /interval=5minute/.test(u) && /range=1D/.test(u) && /exchange=NFO/.test(u))).toBe(true);
  await expect(drawer.getByTestId('quick-view-ltp')).toContainText('6.87');
  await expect(drawer.getByTestId('quick-view-ltp-source')).toHaveText('Your trade · live · Kite stream');
  await expect(drawer.getByTestId('quick-view-ltp-age')).toHaveCount(0);   // fresh: no age, no timer (T-1445)
  await expect(drawer.getByTestId('quick-view-levels-mia')).toContainText('MIA STOP AT ENTRY 4.05');
  await expect(drawer.getByTestId('quick-view-levels-mia')).toContainText('MIA T1 8.70');
  await expect(drawer.getByTestId('quick-view-levels-yours')).toContainText('YOUR GTT STOP 5.00');
  await expect(drawer.getByTestId('quick-view-levels-yours')).not.toContainText('MIA');
  await expect(drawer.getByTestId('quick-view-links').locator('[data-link="trade"]')).toHaveAttribute('data-status', 'OPEN');
  await expect(drawer.getByTestId('quick-view-full-chart')).toHaveAttribute('href', '/chart?trade=O1');
  const box = await drawer.boundingBox(), content = await page.locator('.app-content').boundingBox();
  expect(Math.abs(box!.width - content!.width * 0.45)).toBeLessThanOrEqual(2);   // the shared 45 % drawer, inside the page area
  await page.keyboard.press('Escape');
  await expect(page.locator(QV)).toHaveCount(0);
  expect(await page.evaluate(() => (document.activeElement as HTMLElement)?.dataset.testid)).toBe('trade-row');

  // keyboard: the trade file's title is a button; Enter opens, Close returns focus; Space opens too
  const head = page.getByTestId('trade-head-quick-view');
  await head.focus();
  await page.keyboard.press('Enter');
  await expectQuickView(page, /KALYANKJIL OCT 530 PE/);
  await expect(page.locator(`${QV} [data-drawer-close]`)).toBeFocused();
  await page.locator(`${QV} [data-drawer-close]`).click();
  await expect(page.locator(QV)).toHaveCount(0);
  await expect(head).toBeFocused();
  await page.keyboard.press(' ');
  await expect(page.locator(QV)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(head).toBeFocused();
});

test('T-1475 Options chain: a leg opens its quick view in place of the chain drawer with OI / IV / spread; Esc goes back to the chain', async ({page}) => {
  await page.clock.setFixedTime(new Date(F.NOW));
  await page.setViewportSize({width: 1366, height: 768});
  await mockShell(page);
  const chain = {...F.CHAIN, strikes: F.CHAIN.strikes.map((r: {strikePrice: number; CE: object; PE: object}) => ({...r,
    CE: {...r.CE, tradingsymbol: `NIFTY26O13${r.strikePrice}CE`}, PE: {...r.PE, tradingsymbol: `NIFTY26O13${r.strikePrice}PE`}}))};
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(chain)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await mockQuickReads(page, '2026-10-07', '10:05');
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('mi-tools').locator('[data-drawer-launcher="chain"] button').click();
  const overlay = page.locator('[role="dialog"][data-drawer="chain"]');
  await expect(overlay).toBeVisible();
  const leg = overlay.locator('[data-leg="25000CE"]').first();
  await leg.focus();
  await page.keyboard.press('Enter');
  const drawer = await expectQuickView(page, /NIFTY 25,?000 CE · exp 2026-10-13/);
  await expect(drawer.getByTestId('quick-view-ltp')).toContainText('120.50');
  await expect(drawer.getByTestId('quick-view-ltp-source')).toHaveText('option chain snapshot');
  await expect(drawer.getByTestId('quick-view-ltp-age')).toHaveCount(0);   // 30 s old, limit 60 s: fresh, no age shown
  await expect(drawer.locator('[data-fact="oi"] dd')).toHaveText('79 L');
  await expect(drawer.locator('[data-fact="iv"] dd')).toHaveText('11.8%');
  await expect(drawer.locator('[data-fact="spread"] dd')).toContainText('0.17%');
  await expect(drawer.getByTestId('quick-view-full-chart')).toHaveAttribute('href', '/chart?symbol=NIFTY26O1325000CE&exchange=NFO');
  // T-1666: the quick view REPLACES the chain drawer (one drawer in the app, never one over another) and keeps a Back step
  await drawer.locator('[data-drawer-close]').click({trial: true});
  await expect(page.locator('.ui-drawer')).toHaveCount(1);
  await expect(overlay).toHaveCount(0);
  await expect(drawer.locator('[data-drawer-back]')).toBeVisible();
  await page.keyboard.press('Escape');   // Esc steps back to the chain drawer, focus on the leg that opened the quick view
  await expect(page.locator(QV)).toHaveCount(0);
  await expect(overlay).toBeVisible();
  await expect(leg).toBeFocused();
});

test('T-1475 Alert box: the alerted contract opens its quick view (your leg found by its id); focus returns to the alert', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  const leg = {...PRICED_A, id: 'p1', tradingsymbol: 'AXISBANK25NOV1200PE', display_name: 'AXISBANK NOV 1200 PE (SIMULATED)'};
  await mockTrades(page, {positions: {...POSITIONS, items: [leg]}});
  await mockQuickReads(page, '2026-10-23', '12:00');
  await page.goto('/personal-trades');
  const link = page.getByTestId('shell-rail').getByTestId('alert-quick-view').filter({hasText: 'AXISBANK25NOV1200PE'}).first();
  await expect(link).toHaveText('AXISBANK25NOV1200PE', {timeout: 40_000});
  await link.click();
  const drawer = await expectQuickView(page, /AXISBANK25NOV1200PE/);
  await expect(drawer.locator('[data-testid="quick-view"]')).toHaveAttribute('data-symbol', 'AXISBANK25NOV1200PE');
  await expect(drawer.getByTestId('quick-view-ltp-source')).toHaveText('Your trade · live · Kite stream');
  await expect(drawer.getByTestId('quick-view-levels-yours')).toContainText('YOUR GTT STOP 5.00');
  await expect(drawer.getByTestId('quick-view-full-chart')).toHaveAttribute('href', '/chart?trade=p1');
  await page.keyboard.press('Escape');
  await expect(link).toBeFocused();
});

test('T-1475 News: a story\'s symbol chip opens that stock\'s quick view (NSE, no exchange guessed for the chart link)', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockShell(page);
  await mockQuickReads(page, '2026-10-23', '12:00');
  await page.route(u => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), r => r.fulfill(json({items: [{id: 's1', title: 'Results beat estimates (fixture)',
    url: 'https://publisher.test/s1', source: 'Wire | Publisher', publishedAt: new Date(NOW.getTime() - 600_000).toISOString(), region: 'IN', tickers: ['SBIN'],
    verification: {sourceCount: 1}}], total: 1, page: {hasMore: false, nextOffset: null}, fetchedAt: NOW.toISOString()})));
  await page.goto('/news');
  const chip = page.getByTestId('news-symbol-chip').filter({hasText: 'SBIN'}).first();
  await expect(chip).toBeVisible({timeout: 40_000});
  await chip.focus();
  await page.keyboard.press('Enter');
  const drawer = await expectQuickView(page, /SBIN/);
  expect(asked.some(u => /symbol=SBIN/.test(u) && /exchange=NSE/.test(u))).toBe(true);
  await expect(drawer.getByTestId('quick-view-ltp-source')).toHaveText('last 5-minute candle close · kite (SIMULATED)');
  await expect(drawer.getByTestId('quick-view-ltp-age')).toHaveText('STALE · 3 min');   // past the 60 s limit: one coarse chip, no seconds
  await expect(drawer.getByTestId('quick-view-full-chart')).toHaveAttribute('href', '/chart?symbol=SBIN');
  await page.keyboard.press('Escape');
  await expect(chip).toBeFocused();
});

// The Desk frame: a harness page served at the shell's /orchestrator-ui with the Desk's own desk-quick-view.js from disk.
const DESK_PAGE = `<!doctype html><html><body><button id="qv" data-quick-view="desk">Quick view</button><button id="other">Other</button>
<script src="/desk-quick-view.js"></script><script>
document.getElementById('qv').addEventListener('click', ev => window.MIA_DESK_QUICK_VIEW.request({key: 'pos:O1', symbol: 'KALYANKJILOCT530PESIM',
  exchange: 'NFO', positionId: 'O1', segment: 'FNO', src: {display_name: 'KALYANKJIL OCT 530 PE (SIMULATED)'}}, ev.currentTarget));
document.body.dataset.ready = String(window.MIA_DESK_QUICK_VIEW.framed());
</script></body></html>`;

test('T-1475 Desk in the shell: its Quick view posts to the shell, which opens the same drawer; Esc returns focus into the Desk', async ({page}) => {
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await mockTrades(page, {positions: {...POSITIONS, items: [PRICED_A, OPEN_B]}});
  await mockQuickReads(page, '2026-10-23', '12:00');
  await page.route('**/mia-backend/orchestrator/health', r => r.fulfill(json({status: 'ok'})));
  await page.route('**/orchestrator-ui*', r => r.fulfill({status: 200, contentType: 'text/html', body: DESK_PAGE}));
  await page.route('**/desk-quick-view.js', r => r.fulfill({status: 200, contentType: 'text/javascript',
    body: fs.readFileSync(path.join(REPO, 'mia/orchestrator/dashboard/desk-quick-view.js'))}));
  await page.goto('/orchestrator');
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.locator('body[data-ready="true"]')).toBeAttached({timeout: 40_000});
  await frame.locator('#qv').click();
  const drawer = await expectQuickView(page, /KALYANKJIL OCT 530 PE \(SIMULATED\)/);
  await expect(drawer.getByTestId('quick-view-levels-mia')).toContainText('MIA STOP AT ENTRY 4.05');
  await expect(drawer.getByTestId('quick-view-levels-yours')).toContainText('YOUR GTT STOP 5.00');
  await expect(drawer.getByTestId('quick-view-ltp')).toContainText('6.87');
  await expect(frame.locator('.ui-drawer')).toHaveCount(0);   // no second drawer inside the Desk
  await expect(page.locator(`${QV} [data-drawer-close]`)).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.locator(QV)).toHaveCount(0);
  await expect(frame.locator('#qv')).toBeFocused();
});
