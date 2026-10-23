import {test, expect} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';

// SIMULATED, fixed-clock paper samples. Counts and server verdicts must survive the copy change.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const cases = [
  {name: 'above minimum', count: '224', min: 30, summary: '2 of 22 families have enough',
    cells: Array.from({length: 22}, (_, i) => ({family: `SIMULATED_${i}`, n: i < 2 ? 40 : i < 6 ? 8 : 7, status: i < 2 ? 'OK' : 'INSUFFICIENT_SAMPLE'}))},
  {name: 'below minimum', count: '3', min: 30, summary: '0 of 1 families have enough',
    cells: [{family: 'SIMULATED', n: 3, status: 'INSUFFICIENT_SAMPLE'}]},
  {name: 'minimum unavailable', count: '3', min: null, summary: '0 of 1 families have enough',
    cells: [{family: 'SIMULATED', n: 3, status: 'INSUFFICIENT_SAMPLE'}]},
];

for (const width of [1366, 1920]) for (const sample of cases) {
  test(`T-1434 Backtest paper wording at ${width}: ${sample.name}`, async ({page}) => {
    await page.setViewportSize({width, height: 1080});
    await page.clock.setFixedTime(SHELL_NOW);
    await mockShell(page);
    await page.route('**/api/orchestrator/paper-ledger*', route => route.fulfill(json({
      status: 'OK', kind: 'LIVE', min_n: sample.min, live_rows: Number(sample.count), cells: sample.cells,
      sessions: [], freshness: {stale: false}, runs: [{built_at: SHELL_NOW.toISOString()}],
    })));
    await page.goto('/paper-ledger');
    const kpi = page.locator('[data-kpi="paper"]');
    await expect(kpi.locator('.ui-kpi-value')).toHaveText(`${sample.count}trades`);
    await expect(kpi.locator('.ui-kpi-change')).toHaveText(sample.min === null ? 'minimum not reported' : 'minimum 30 to judge');
    await expect(kpi).not.toContainText(`${sample.count} of 30`);
    expect(await kpi.evaluate(el => el.scrollWidth <= el.clientWidth + 1), 'the complete figure fits').toBe(true);
    await kpi.click();
    await expect(page.locator('.ui-drawer')).toContainText(sample.summary);
    // T-1512: in the drawer the change is its own fact row ("Change  Minimum 30 to judge"), so it starts with a capital;
    // the tile above keeps the lower-case line that reads on from the count
    await expect(page.locator('.ui-drawer')).toContainText(sample.min === null ? 'Minimum not reported' : 'Minimum 30 to judge');
  });
}
