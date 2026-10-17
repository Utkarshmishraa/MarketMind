import {expect, test} from './support/test';

const NOW = '2026-10-16T06:00:00Z';
const stock = (n: number) => ({symbol: `SIMULATED_STOCK_${n}`, segment: 'EQUITY', status: 'TRIGGERED', triggered_at: new Date(Date.parse(NOW) - 60_000).toISOString(), entry: 100, stop: 95, targets: [110]});
const option = (side: string, n: number) => ({...stock(n), symbol: `SIMULATED_${side}_${n}`, segment: 'FNO', horizon: 'OPTION'});
const stocks = Array.from({length: 8}, (_, i) => stock(i));
const calls = [option('CE', 1), option('CE', 2)], puts = [option('PE', 1), option('PE', 2)];
const staleSell = {...stock(99), symbol: 'SIMULATED_OLD_STOCK_SELL'};
const payload = {as_of: NOW, source: 'SIMULATED', state: {state: 'IDLE'}, stocks: {buy: stocks, sell: [staleSell]},
  fno: {calls, puts}, buy: [...stocks, ...calls], sell: [staleSell, ...puts]};

test.beforeEach(async ({page}) => {
  await page.clock.setFixedTime(new Date(NOW));
  await page.route('**/api/orchestrator/ideas/top?**', route => route.fulfill({json: payload}));
});

for (const viewport of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
  test(`T-881 stock research has no SELL column at ${viewport.width}`, async ({page}) => {
    await page.setViewportSize(viewport);
    await page.goto('/dashboard?dash=v1');
    const rail = page.getByRole('region', {name: 'Research setups'});
    await expect(rail.getByRole('heading', {name: /Buy research/})).toBeVisible();
    await expect(rail.getByRole('heading', {name: /Sell research/})).toHaveCount(0);
    await expect(rail.getByRole('heading', {level: 3})).toHaveCount(1);
    await expect(rail.getByRole('listitem')).toHaveCount(6);
    await expect(rail.getByRole('heading', {name: /Buy research/})).toContainText('6 of 8');
    await expect(rail).not.toContainText(staleSell.symbol);
    const widths = await rail.locator('h3').evaluate(n => {
      const grid = n.parentElement!.parentElement!, style = getComputedStyle(grid);
      return {column: n.parentElement!.getBoundingClientRect().width,
        grid: grid.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)};
    });
    expect(Math.abs(widths.column - widths.grid)).toBeLessThanOrEqual(1);
  });

  test(`T-881 bearish research means bought puts and KPI excludes cash sells at ${viewport.width}`, async ({page}, testInfo) => {
    await page.setViewportSize(viewport);
    await page.goto('/dashboard?dash=v1');
    const summary = page.getByRole('group', {name: 'Session summary'});
    const research = summary.getByRole('link').filter({hasText: 'Research'});
    await expect(research).toContainText('10 bullish · 2 bearish');
    await research.focus();
    await expect(page.getByRole('tooltip')).toContainText('Bearish: bought puts');
    await expect(page.getByRole('tooltip')).not.toContainText('Sell (stocks + options)');
    const rail = page.getByRole('region', {name: 'Research setups'});
    await rail.getByRole('button', {name: 'F&O', exact: true}).click();
    await expect(rail.getByRole('heading', {name: /Bearish: bought puts/})).toBeVisible();
    await expect(rail.getByRole('listitem')).toHaveCount(4);
    await expect(rail).toContainText(puts[0].symbol);
    await expect(rail).not.toContainText(staleSell.symbol);
    const put = rail.getByRole('listitem').filter({hasText: puts[0].symbol});
    await put.scrollIntoViewIfNeeded();
    await page.mouse.move(0, 0);
    await put.focus();
    await expect(page.getByRole('tooltip')).toContainText('Bought put · bearish');
    await testInfo.attach('SIMULATED-bought-puts', {body: await rail.screenshot(), contentType: 'image/png'});
  });
}
