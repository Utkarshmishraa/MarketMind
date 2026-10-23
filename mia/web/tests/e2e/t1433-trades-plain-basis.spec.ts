import {test, expect, type Page} from './support/test';
import {NOW, POSITIONS, OPEN_A, closedLeg, mockTrades} from './support/trades-fixtures';

// T-1433: the Trades page shows plain sentences, never the Trade Tracker's internal basis codes
// (SINCE_ENTRY_FILLS_FIFO_V1, TODAY_OPENED_TODAY_FILLS_FIFO_V1, risk_inputs.entry_charges ...). The raw label is kept
// only in a title tooltip. SIMULATED payload shaped like trade_tracker/fills_basis.py; fixed clock. Fails on the old
// code, which printed the codes in the "How the money is counted" card and the key figures.
const CODE = /[A-Z_]{6,}_V\d|risk_inputs\./;
const GROSS = 'SINCE_ENTRY_FILLS_FIFO_V1: realised (FIFO from fills) + open quantity x (LTP - open average); before charges';
const OPEN_REASON = 'leg still open: its charges are final only when it closes (charges paid so far: risk_inputs.entry_charges / partial_exit_charges)';

const real = (leg: Record<string, unknown>) => ({
  ...leg, gross_since_entry_basis: GROSS, pnl_today_basis: 'TODAY_OPENED_TODAY_FILLS_FIFO_V1', charges_since_entry_basis: 'MIA_ESTIMATE_COSTS_YAML: config/costs.yaml rates on the leg orders',
  net_since_entry_basis: 'net_since_entry = gross_since_entry - charges_since_entry (closed leg)',
});
const withCodes = {
  ...POSITIONS,
  items: [
    real({...OPEN_A, charges_since_entry: null, charges_since_entry_reason: OPEN_REASON, net_since_entry: null, net_since_entry_reason: OPEN_REASON,
      pnl_today: 405, charges_today: null, charges_today_reason: OPEN_REASON, net_today: null, net_today_reason: OPEN_REASON}),
    real(closedLeg(0)),
  ],
};

async function open(page: Page, w: number, h: number) {
  await mockTrades(page, {positions: withCodes});
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: w, height: h});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

const mainText = (page: Page) => page.evaluate(() => (document.querySelector('[data-ui-page]') as HTMLElement).innerText);

for (const [w, h] of [[1366, 768], [1920, 1080]]) {
  test(`T-1433 Trades at ${w}x${h}: no internal basis code in the page text, the open trade or the closed one`, async ({page}) => {
    await open(page, w, h);
    expect(await mainText(page)).not.toMatch(CODE);
    await page.getByTestId('trade-row').filter({hasText: 'FEDERALBNK'}).first().click();
    expect(await mainText(page)).not.toMatch(CODE);
  });
}

test('T-1433 "How the money is counted": short plain sentences, details behind More, raw label only in a tooltip', async ({page}) => {
  await open(page, 1366, 768);
  const card = page.locator('[data-card="basis"]');
  const short = await card.getByTestId('basis-short').innerText();
  expect(short.length, 'the card body is a short sentence').toBeLessThan(260);
  await card.locator('.ui-card-title').click();
  const drawer = page.locator('.ui-drawer[data-open="true"]');
  await drawer.locator('summary', {hasText: 'More'}).click();
  const text = await drawer.innerText();
  expect(text).not.toMatch(CODE);
  expect(text).toContain('Counted from your own fills since entry');
  const tips = await drawer.locator('[title]').evaluateAll(els => els.map(e => e.getAttribute('title') || ''));
  expect(tips.join(' | '), 'the raw code survives in a tooltip').toContain('SINCE_ENTRY_FILLS_FIFO_V1');
});
