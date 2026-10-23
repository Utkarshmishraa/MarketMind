import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1535 (dataviz review 23 Oct, section 5): Backtest › Idea families answers "which family is closest to profitable"
// in one look. SIMULATED nightly results (REPLAY), fixed clock; behaviour, not pixels. Fails on the old page: four cards
// with one big red (crit) rupee number each and no chart, so the families could only be compared by reading.
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const fam = (family: string, side: string, trades: number, rs: number, t1: number, ci: number[] | null) => ({family, side, trades, expectancy_rs: rs,
  expectancy_ci: ci, t1_rate: t1, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []}});
const FAMILIES = {
  state: 'OK', config_version: 'e19781d65813', run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'Backtest results are current.'},
  basis: 'Modelled trades on the development sessions, net rupees per trade after modelled costs. Replay data, not live results.',
  // the server's order is not the chart's: the chart sorts worst first
  families: [fam('INTRADAY_BREAKOUT', 'CE', 2410, -85, 0.5, [-160, -10]), fam('INTRADAY_BREAKDOWN', 'PE', 46635, -390, 0.45, [-520, -260]),
    fam('STAGED_BREAKOUT', 'CE', 955, 140, 0.64, null), fam('STAGED_BREAKDOWN', 'PE', 5320, -360, 0.57, [-450, -270])],
};

async function open(page: Page, size = LAYOUT.viewports.laptop) {
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/orchestrator/backtest/families*', route => route.fulfill(json(FAMILIES)));
  await page.route(u => u.pathname.endsWith('/api/orchestrator/paper-ledger'), route => route.fulfill(json({status: 'OK', min_n: 30, cells: [], runs: []})));
  await page.goto('/backtesting');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}

for (const [size] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1535 Backtest at ${size.w}x${size.h}: one expectancy chart, every family on one axis with a zero line, worst first`, async ({page}) => {
    await open(page, size);
    const chart = page.locator('[data-card="expectancy"] [data-viz="expectancy"]');
    await expect(chart).toBeVisible();
    await expect(chart.locator('figcaption')).toHaveText('Best: Staged breakout · CE, +₹140 per trade');
    const g = await chart.evaluate(el => [...el.querySelectorAll<HTMLElement>('[data-family]')].map(row => {
      const track = row.querySelector<HTMLElement>('[role="img"]')!.getBoundingClientRect();
      const zero = row.querySelector<HTMLElement>('[data-zero]')!.getBoundingClientRect().left;
      const bar = row.querySelector<HTMLElement>('[class*="expBar"]')!;
      const b = bar.getBoundingClientRect();
      return {family: row.dataset.family, sign: row.dataset.sign, left: track.left, width: track.width, zero, barLeft: b.left, barRight: b.right,
        band: Boolean(row.querySelector('[data-band]')), colour: getComputedStyle(bar).backgroundColor, text: row.textContent};
    }));
    expect(g.map(r => r.family), 'worst first').toEqual(['INTRADAY_BREAKDOWN-PE', 'STAGED_BREAKDOWN-PE', 'INTRADAY_BREAKOUT-CE', 'STAGED_BREAKOUT-CE']);
    // one axis: every track has the same box and its zero line at the same x
    for (const r of g) { expect(Math.abs(r.left - g[0].left)).toBeLessThanOrEqual(1); expect(Math.abs(r.width - g[0].width)).toBeLessThanOrEqual(1); expect(Math.abs(r.zero - g[0].zero)).toBeLessThanOrEqual(1); }
    // a loss goes left of zero, a profit right of it, never by colour alone
    for (const r of g.filter(x => x.sign === 'loss')) expect(r.barRight).toBeLessThanOrEqual(r.zero + 2);
    const gain = g.find(x => x.sign === 'gain')!;
    expect(gain.barLeft).toBeGreaterThanOrEqual(gain.zero - 1);
    expect(g[0].text).toContain('−₹390');
    expect(g[0].text).toContain('46,635 trades · Target 1 hit 45% · likely −₹520 to −₹260');
    expect(g.filter(r => r.band).map(r => r.family), 'the likely range where the server reports one').toEqual(['INTRADAY_BREAKDOWN-PE', 'STAGED_BREAKDOWN-PE', 'INTRADAY_BREAKOUT-CE']);
    expect(gain.text).toContain('likely range not reported');
    // losses wear the down token, not the red act-now one; the family cards and the Lost money KPI are calm too
    const tokens = await page.evaluate(() => {
      const probe = (v: string) => { const d = document.createElement('i'); d.style.color = `var(${v})`; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
      return {down: probe('--down'), crit: probe('--crit')};
    });
    expect(g[0].colour).toBe(tokens.down);
    const big = page.locator('[data-card="fam-INTRADAY_BREAKDOWN-PE"] p[data-tone]');
    expect(await big.evaluate(el => getComputedStyle(el).color)).toBe(tokens.down);
    await expect(page.locator('[data-card="fam-INTRADAY_BREAKDOWN-PE"] .ui-chip')).toHaveAttribute('data-tone', 'info');
    await expect(page.locator('[data-kpi="lost"]')).not.toHaveAttribute('data-state', 'crit');
    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight > innerHeight + 1), 'nothing scrolls the page').toBe(false);
  });
}
