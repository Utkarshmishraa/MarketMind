// T-2037 (owner 26 Oct 2026): in the one Alert box a non-critical alert can be snoozed (5 / 15 min, or to the session
// close the server reads from market_schedule) and dismissed, and each section has "Clear all"; a critical alert on a
// position is never snoozed or dismissed (Clear all marks it Seen). SIMULATED payloads, fixed clock, behaviour only.
import {test, expect} from './support/test';
import {ALERTS_VIEW, SHELL_NOW, mockShell, openAlerts} from './support/shell-fixtures';

const SESSION_END = '2026-10-23T10:10:00.000Z';   // 15:40 IST, the server's answer
const early = {...ALERTS_VIEW.alerts[1], event_id: 'e-ee', alert_key: 'k-ee', event_type: 'EARLY_EXIT_WARNING'};
const alerts = {...ALERTS_VIEW, alerts: [...ALERTS_VIEW.alerts, early], queue: {items: []}};

test('T-2037 snooze to close, Clear all dismisses the rest and only marks the critical stop Seen', async ({page}) => {
  const posts: {path: string, body: any}[] = [];
  await mockShell(page, {alerts});
  await page.route('**/api/orchestrator/alerts/**', async (route) => {
    const request = route.request(), path = new URL(request.url()).pathname;
    const reply = (body: unknown) => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
    if (request.method() === 'GET' && path.endsWith('/alerts/acks')) return reply({acks: [], snooze_minutes: [5, 15], snooze_session_end: SESSION_END});
    // (the ack read lists no snooze: one sent before the snooze landed must not bring the alert back)
    if (request.method() !== 'POST') return route.fallback();
    const body = request.postDataJSON();
    posts.push({path: path.slice(path.lastIndexOf('/') + 1), body});
    if (path.endsWith('/alerts/snooze')) return reply({ok: true, ack: {key: body.key, snooze_until: SESSION_END}});
    if (path.endsWith('/alerts/dismiss')) return reply({ok: true, dismissed: body.alert_ids, acked: [], skipped: []});
    if (path.endsWith('/alerts/ack')) return reply({ok: true});
    return route.fallback();
  });
  await page.setViewportSize({width: 1366, height: 900});
  await page.clock.setFixedTime(SHELL_NOW);
  await page.goto('/dashboard');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  const box = page.getByTestId('alert-box');
  const list = box.getByTestId('alert-list');
  await expect(box).toHaveAttribute('data-state', 'ok');
  await expect(list.locator('[data-alert]')).toHaveCount(3);

  // the critical stop on an open position: Seen only
  const stop = list.locator('[data-alert="k-stop"]');
  await expect(stop.locator('[data-control="seen"]')).toBeVisible();
  await expect(stop.locator('[data-control="snooze"], [data-control="dismiss"]')).toHaveCount(0);

  // snooze the target to the session close: it leaves the list and waits in Snoozed
  const t1 = list.locator('[data-alert="k-t1"]');
  await expect(t1.locator('[data-control="snooze"]')).toHaveText(['Snooze 5 min', 'Snooze 15 min', 'Snooze to close']);
  // The page's first gesture unlocks audio and plays the waiting stop siren; a click on a list button AS that first
  // gesture is lost today (found here, 26 Oct: reported for its own ticket, the T-1298 class). The user's first tap
  // goes to the box header, so this test checks the buttons, not that open defect.
  await box.locator('strong').first().click();
  await t1.locator('[data-control="snooze"][data-minutes="session_end"]').click();
  await expect.poll(() => posts.map((p) => p.path)).toEqual(['snooze']);
  await expect(list.locator('[data-alert="k-t1"]')).toHaveCount(0);
  await box.locator('button[data-fold="snoozed"]').click();
  await expect(box.getByTestId('alert-snoozed-until')).toHaveText('Snoozed until 15:40 IST');
  expect(posts[0]).toEqual({path: 'snooze', body: expect.objectContaining({key: 'k-t1', minutes: 'session_end', kind: 'TARGET_HIT'})});

  // Clear all on the live list: the warning is dismissed, the critical stop is acknowledged (moves to Seen today)
  await box.locator('[data-control="clear-all"][data-section="live"]').click();
  await expect(list.locator('[data-alert]')).toHaveCount(0);
  await expect(box.getByTestId('alert-count')).toHaveAttribute('data-zero', 'true');
  await expect(box.locator('button[data-fold="seen"]')).toContainText('Seen today (1)');
  expect(posts.slice(1).map((p) => p.path).sort()).toEqual(['ack', 'dismiss']);
  expect(posts.find((p) => p.path === 'dismiss')?.body).toEqual({alert_ids: ['k-ee'], source: 'web-shell'});
  expect(posts.find((p) => p.path === 'ack')?.body).toMatchObject({key: 'k-stop', kind: 'STOP_HIT'});
});
