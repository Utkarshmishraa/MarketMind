import {test, expect, type Page} from './support/test';
import {ALERTS_VIEW, SHELL_NOW, mockShell} from './support/shell-fixtures';

// T-1184 (owner 24 Oct 2026, spec 7.1): the alerts about your own positions are listed on Personal Trades (Today), read
// from the shell's one alerts feed (no request of their own). SIMULATED payloads, fixed clock. Old behaviour: Personal
// Trades listed no alert at all (they reached only the Desk and the header's Alert box).
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function openTrades(page: Page, alerts: unknown = ALERTS_VIEW) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page, {alerts});
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({as_of: SHELL_NOW.toISOString(), items: [],
    day: {open_legs: 0}, sync: {last_ok_sync_at: SHELL_NOW.toISOString(), last_sync_status: 'OK', market: 'OPEN'}})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'LIVE', label: 'live (simulated)'}})));
  await page.goto('/personal-trades');
}

test('T-1184 Personal Trades lists today\'s alerts on your trades, newest first, the stop one red', async ({page}) => {
  const monitorReads: string[] = [];
  page.on('request', r => { if (r.url().includes('/api/orchestrator/monitor')) monitorReads.push(new URL(r.url()).search); });
  await openTrades(page);
  const box = page.getByTestId('pt-alerts');
  await expect(box).toHaveAttribute('data-state', 'ok', {timeout: 30_000});
  const rows = box.getByTestId('pt-alert');
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText('AXISBANK NOV 1200 PE (SIMULATED)');   // 40 s ago, newer than the target one
  await expect(rows.nth(0)).toHaveAttribute('data-tone', 'crit');
  await expect(rows.nth(0)).toContainText(/Stop/);
  await expect(rows.nth(1)).toContainText('KALYANKJIL OCT 530 PE (SIMULATED)');
  await expect(box).toContainText('Acknowledge in the Alert box at the top');
  expect(monitorReads.every(q => q.includes('view=alerts')), `only the shell's alerts view is read: ${monitorReads}`).toBe(true);
});

test('T-1184 no alert today reads "No alert on your trades today"', async ({page}) => {
  await openTrades(page, {...ALERTS_VIEW, alerts: []});
  await expect(page.getByTestId('pt-alerts-empty')).toHaveText('No alert on your trades today.', {timeout: 30_000});
});
