// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk in a real browser on its one SIMULATED view answer. Act now is first
// (index option alert; a position at its stop is one line to Trades), the reason of a row is behind its ? (click and keyboard), and a
// picked row opens its numbers beside the list. The Desk makes no other ideas read of its own.
import {test, expect} from './support/test';
import {type DeskFixture, noFramedDeskPaths, openNew, readyNew, startDeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));

test('the Desk: ranked rows, the reason behind ?, a row opens its case', async ({page}) => {
  const reads: string[] = [];
  page.on('request', r => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/ideas/')) reads.push(u.pathname); });
  await openNew(page, fx);
  await readyNew(page);
  await expect(page.getByTestId('desk-kpis')).toHaveText('Ready 1 · Alerts today 4 · NIFTY day up +0.40%');
  await expect(page.getByTestId('desk-index')).toContainText('NIFTY 50 25,100.00 · +100.00 (+0.40%) · up');
  const rows = page.locator('[data-testid="desk-row"]');
  await expect(rows.first()).toHaveAttribute('data-key', 'idea:E1');
  // owner 10 Nov 2026: a held position at its stop is one line to Trades, never a Desk row; the first idea opens by itself
  await expect(rows.nth(1)).toHaveAttribute('data-key', 'idea:E2');
  await expect(page.getByTestId('desk-stop-line')).toHaveText('NIFTY NOV 25000 PE (SIMULATED) at stop · open Trades ›');
  await expect(page.getByTestId('desk-stop-line')).toHaveAttribute('href', '/personal-trades');
  await expect(page.getByTestId('desk-case')).toHaveAttribute('data-key', 'idea:E1');
  await expect(rows.first().getByTestId('desk-row-status')).toHaveText('Ready');
  await expect(rows.first().getByTestId('desk-row-numbers')).toContainText('Entry 120.50 · Stop 101.25 · T1 140.00 · OI 1,520 lots · Spread 0.8%');
  // the reason is behind ?: hidden, shown on click, hidden again by the keyboard
  const first = rows.first();
  await expect(first.getByTestId('desk-row-why')).toHaveCount(0);
  const why = first.getByRole('button', {name: /^Why: /});
  await why.click();
  await expect(first.getByTestId('desk-row-why')).toHaveText('Proven family · all checks pass');
  await why.focus();
  await page.keyboard.press('Enter');
  await expect(first.getByTestId('desk-row-why')).toHaveCount(0);
  // a picked row opens its case beside the list
  await rows.nth(1).locator('button.ui-side-item').click();
  const kase = page.getByTestId('desk-case');
  await expect(kase).toHaveAttribute('data-key', 'idea:E2');
  await expect(kase).toContainText('Watch');
  // the info band starts folded and opens on its head
  await expect(page.getByTestId('desk-band-info')).toHaveAttribute('data-folded', 'true');
  await page.getByTestId('desk-band-info').getByRole('button', {expanded: false}).click();
  await expect(page.getByTestId('desk-band-info').locator('[data-testid="desk-row"]')).toHaveCount(1);
  // the Desk's own reads: the one view; none of the old Desk's reads (the shell's own reads are not the Desk's)
  expect(reads).toContain('/api/ideas/desk/view');
  expect(reads.filter(p => /\/api\/ideas\/(picks|premarket-plan|risk-budget|family-evidence|session-outcomes|observed-signals)$/.test(p))).toEqual([]);
});
