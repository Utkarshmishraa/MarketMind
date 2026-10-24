import {test, expect, type Page} from './support/test';
import {mockShell} from './support/shell-fixtures';
import {internalTokens} from '../../lib/ui-core/plain-words.js';
import STORAGE from '../fixtures/t1516-storage-view.json';

// T-1516 (owner 23 Oct 22:50: "we are not getting any details on how data storage is working, how many days of data is
// being stored, all those details are missing on System"). Fails on the old app: System had no Storage tab and nothing
// showed a store's days, size, growth, retention or the copies. The mocked body is the decisions service's own answer
// for a fixed body (mia/orchestrator/tests/test_t1516_storage_view.py keeps the two equal). SIMULATED, fixed clock.
// FUNCTIONAL: one row per store with days held, size, growth a day and kept-for; the store's what / where / rule / setting
// in the drawer; the copies and disks behind their KPIs. UX: urgency first (the failed nightly snapshot is "Act now" in
// the first KPI and the line under the strip; the stores to check lead the table), plain words, no ticking age, compact
// rows and no inner scroll in the table.
const NOW = new Date('2026-10-23T22:30:00+05:30');

async function open(page: Page, w = 1366, h = 768, body: unknown = STORAGE) {
  await page.setViewportSize({width: w, height: h});
  await page.clock.setFixedTime(NOW);
  await mockShell(page);
  await page.route('**/api/operations/storage', route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)}));
  await page.goto('/system?view=storage');
  await expect(page.getByRole('table', {name: 'Data stores'})).toBeVisible({timeout: 30_000});
}

for (const [w, h] of [[1366, 768], [1920, 1080]] as const) {
  test(`T-1516 System › Storage at ${w}x${h}: act now first, one compact table, plain words`, async ({page}) => {
    await open(page, w, h);
    await expect(page.locator('a, [role="tab"]').filter({hasText: /^Storage$/}).first()).toBeVisible();
    // urgency first: the failed nightly snapshot leads the KPI strip and the line under it
    const backups = page.locator('[data-kpi="backups"]');
    await expect(backups).toHaveAttribute('data-state', 'crit');
    await expect(backups.locator('.ui-kpi-value')).toHaveText('Failed');
    await expect(backups).toContainText('Nightly snapshot');
    await expect(page.getByTestId('storage-headline')).toHaveAttribute('data-tone', 'crit');
    await expect(page.getByTestId('storage-headline')).toContainText('Act now · Nightly snapshot: the last run at 23 Oct 04:30 failed; last good 22 Oct 04:30');
    await expect(page.locator('[data-kpi="docker"] .ui-kpi-value')).toHaveText('200 GB');
    // the stored total carries no ticking age while fresh (T-1445)
    await expect(page.locator('[data-kpi="stored"] .ui-kpi-age')).toHaveText('');

    const table = page.getByRole('table', {name: 'Data stores'});
    await expect(table.locator('thead th')).toHaveText(['Store', 'Days held', 'Size', 'Growth a day', 'Kept']);
    const firstCells = await table.locator('tbody tr').evaluateAll(rows => rows.map(r => (r.querySelector('td') as HTMLElement).innerText.replace(/\s+/g, ' ').trim()));
    expect(firstCells).toEqual(['Check News (AI service)', 'Check Tick spool', 'Decisions, ideas and alerts', 'Quote tapes (live sessions)', 'Backtest cache']);
    const spool = table.locator('tr', {hasText: 'Tick spool'});
    await expect(spool.locator('td')).toHaveText(['Check Tick spool', '7 days', '1.3 GB', '+41.4 MB', '3 days']);
    const backtest = table.locator('tr', {hasText: 'Backtest cache'});
    await expect(backtest.locator('td')).toHaveText(['Backtest cache', '10.0 years', '2.5 GB', '—', 'Forever']);
    await expect(table.locator('tr', {hasText: 'Decisions, ideas'}).locator('td').nth(3)).toHaveText('+3.3 MB');

    const facts = await page.evaluate(() => {
      const wrap = document.querySelector('[data-ui="data-table"]') as HTMLElement;
      const rows = Array.from(wrap.querySelectorAll<HTMLElement>('tbody tr'));
      return {inner: wrap.scrollHeight > wrap.clientHeight + 1, rowH: Math.max(...rows.map(r => r.getBoundingClientRect().height)),
        pageScrollX: document.scrollingElement!.scrollWidth > innerWidth + 1};
    });
    expect(facts.inner, 'no inner scroll in the table').toBe(false);
    expect(facts.rowH, 'a store is one compact row').toBeLessThanOrEqual(36);
    expect(facts.pageScrollX, 'no sideways page scroll').toBe(false);
    expect(internalTokens(await page.locator('main').innerText()), 'plain words only').toEqual([]);
  });
}

test('T-1516 System › Storage: a store opens its details in the drawer; the copies and disks are the KPI drawers', async ({page}) => {
  await open(page);
  const drawer = page.locator('.ui-drawer');
  await page.getByRole('button', {name: /Tick spool/}).click();
  await expect(drawer).toHaveAttribute('data-open', 'true');
  const detail = drawer.getByTestId('storage-store-detail');
  await expect(detail).toContainText('Holdsspool rows');
  await expect(detail).toContainText('Days held7 days (17 Oct – 23 Oct), 6 with data');
  await expect(detail).toContainText('Keptdays older than 3 days are removed once their bars are verified');
  await expect(detail).toContainText('Set bylive signal recorder settings: spool keep days');
  await expect(detail).toContainText('Whyholds 7 days but its rule keeps 3: the clean-up may not be running');
  await expect(detail).toContainText('Wherereplay and candle data (replay-data)');
  // T-1551: the store's last clean-up time (old app: no such line, the stale run was invisible)
  await expect(detail).toContainText('Last clean-up16 Oct 16:00: 1 day(s) removed');
  await expect(detail).toContainText('Whyholds 7 days but its rule keeps 3: the clean-up may not be running; the last clean-up was 174 h ago');
  expect(internalTokens(await drawer.innerText())).toEqual([]);

  await page.locator('[data-kpi="backups"]').click();
  const backups = drawer.getByTestId('storage-backups');
  await expect(backups.locator('li').first()).toHaveAttribute('data-backup', 'nightly');
  await expect(backups.locator('li').first()).toContainText('snapshot failed; the folder is kept for inspection');
  await expect(backups.locator('li[data-backup="external"]')).toContainText('External drive E: not connected: 2 day(s) waiting.');
  await expect(backups.locator('li[data-backup="after_close"]')).toContainText('last good copy 23 Oct 20:30');

  await page.locator('[data-kpi="backupdrive"]').click();
  await expect(drawer.getByTestId('storage-disks').locator('li[data-disk="backup"]')).toContainText('300 GB free of 900 GB');
});

test('T-1516 System › Storage: calm when every copy is current; the service down says so', async ({page}) => {
  const calm = JSON.parse(JSON.stringify(STORAGE));
  calm.level = 'ok';
  calm.headline = 'All copies are current and the disks have room.';
  calm.backups = calm.backups.map((b: any) => ({...b, level: 'ok', word: 'Done'}));
  calm.stores = calm.stores.map((s: any) => ({...s, level: 'ok', why: null}));
  calm.problems = [];
  await open(page, 1366, 768, calm);
  await expect(page.getByTestId('storage-headline')).toHaveAttribute('data-tone', 'ok');
  await expect(page.getByTestId('storage-headline')).toContainText('OK · All copies are current and the disks have room.');
  await expect(page.locator('[data-kpi="backups"] .ui-kpi-value')).toHaveText('All current');
  await expect(page.getByRole('table', {name: 'Data stores'}).getByText('Check')).toHaveCount(0);

  await page.unroute('**/api/operations/storage');
  await page.route('**/api/operations/storage', route => route.fulfill({status: 503, contentType: 'application/json', body: '{}'}));
  await page.reload();
  await expect(page.getByRole('alert').filter({hasText: 'The storage view did not answer.'})).toBeVisible({timeout: 30_000});
});
