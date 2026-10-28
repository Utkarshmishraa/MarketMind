import {test, expect} from './support/test';
import {ALERTS_VIEW, mockShell, openAlerts} from './support/shell-fixtures';

test('T-1897 ENTRY_DETECTED is plain wording in the quiet alert information list', async ({page}) => {
  const entry = {...ALERTS_VIEW.alerts[0], event_id: 'e-entry-detected', event_type: 'ENTRY_DETECTED', tier: 'info'};
  await mockShell(page, {alerts: {...ALERTS_VIEW, alerts: [entry], queue: {items: []}}});
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-23T11:30:00+05:30'));
  await page.goto('/dashboard');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  const box = page.getByTestId('alert-box');
  await expect(box).toHaveAttribute('data-state', 'ok');
  await box.locator('button[data-fold="info"]').click();
  await expect(box.getByText('ENTRY FOUND', {exact: true})).toBeVisible();
  await expect(box.getByText('Entry found: your buy is now tracked with the plan', {exact: true})).toBeVisible();
  await expect(box).not.toContainText('ENTRY_DETECTED');
});
