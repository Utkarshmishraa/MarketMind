import {test, expect, type Page} from './support/test';
import {type DeskFixture, T0, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (7, 10): the React counterpart of the old Desk's desk-service-alert-kinds-ui.cjs (T-1270, T-1335, T-1348 audit):
// the one alert service's own kinds on the alert line over the case (the alerts on no row, their list in the drawer):
// each with its own label, its plain line and the severity tone; a monitoring failure has a dashed edge; the line pulses
// while it holds an unacknowledged ACTION alert and stops once acknowledged; "harder to exit" sits on its open position.
// Fails on the old React Desk: the kind label was plain text with no style, both kinds looked the same, and the line did
// not pulse. SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const iso = (minAgo: number) => new Date(T0 - minAgo * 60000).toISOString();
const INVALIDATED = {event_id: 'SIM-ev-inv', category: 'OPTION_IDEA', status: 'ALERT_ONLY', event_at: iso(3), title: 'SIMULATED idea',
  symbol: 'NIFTY', segment: 'FNO', event_type: 'IDEA_CANCELLED', idea_id: 'SIM-IDEA-NOT-ON-DESK', position_id: null,
  alert_id: 'SIM-a-inv', alert_key: 'SIM-a-inv', alert_state: 'FIRING', fire_no: 1, reports: 1, acked: false,
  kind: 'SIGNAL_INVALIDATED', severity: 'action', tier: 'info', alert_detail: {reason: 'UNDERLYING_INVALIDATION', invalidation: 24500, underlying: 24480.5}};
const MONITORING = {event_id: 'monitor:SIM', category: 'MONITOR', status: 'ALERT_ONLY', event_at: iso(1), title: 'Desk monitoring failed',
  symbol: null, event_type: 'MONITORING_FAILED', position_id: null, idea_id: null,
  alert_id: 'SIM-a-mon', alert_key: 'SIM-a-mon', alert_state: 'FIRING', fire_no: 1, reports: 2, acked: false,
  kind: 'MONITORING_FAILED', severity: 'action', tier: 'info', alert_detail: {causes: ['POSITIONS_UNREADABLE']}};
const WORSE = {event_id: 'SIM-liq', category: 'PERSONAL_TRADE', status: 'ALERT_ONLY', event_at: iso(2), title: 'SIMULATED leg',
  symbol: 'NIFTY', event_type: 'LIQUIDITY_WORSENED', position_id: 'p3', tradingsymbol: 'NIFTY26O1325150CE', idea_id: null,
  alert_id: 'SIM-a-liq', alert_key: 'SIM-a-liq', alert_state: 'FIRING', fire_no: 1, reports: 3, acked: false,
  kind: 'LIQUIDITY_WORSENED', severity: 'action', tier: 'info',
  alert_detail: {read: 'FRESH', age_s: 4, verdict: 'THIN', bid: 9.0, spread_pct: 5.26, volume_lots: 240, oi_lots: 900,
    limits: {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 500}}};

async function withAlerts(page: Page, extra: Record<string, unknown>[]) {
  const body = {...fx.snapshot, alerts: [...((fx.snapshot.alerts as unknown[]) || []), ...extra]};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? body
    : u.pathname.endsWith('/alerts/ack') ? {ok: true} : undefined)});
  await readyNew(page);
}
const tag = (page: Page, kind: string) => page.locator(`.ui-drawer[data-open="true"] [data-testid="loose-tag"][data-kind="${kind}"]`);

test('service kinds: own label, plain line, same tone; the monitoring failure has a dashed edge; nothing cut off at 1366', async ({page}) => {
  await withAlerts(page, [INVALIDATED, MONITORING]);
  await page.getByTestId('loose-alerts').click();
  const inv = tag(page, 'SIGNAL_INVALIDATED'), mon = tag(page, 'MONITORING_FAILED');
  await expect(inv.locator('[data-field="kind-label"]')).toHaveText('Idea cancelled');
  await expect(inv).toContainText(/idea cancelled: NIFTY broke 24,500(\.00)? \(closed 24,480\.5/);
  await expect(mon.locator('[data-field="kind-label"]')).toHaveText('Monitoring failed');
  await expect(mon).toContainText('monitoring failed: your open positions could not be read');
  await expect(mon).toContainText('×2');   // the service's report count
  await page.waitForFunction(() => { const d = document.querySelector('.ui-drawer[data-open="true"]'); return d && getComputedStyle(d).transform === 'none'; });
  const s = await page.evaluate(() => {
    const q = (k: string) => document.querySelector(`.ui-drawer[data-open="true"] [data-testid="loose-tag"][data-kind="${k}"]`) as HTMLElement;
    const i = q('SIGNAL_INVALIDATED'), m = q('MONITORING_FAILED');
    const label = getComputedStyle(m.querySelector('[data-field="kind-label"]') as Element);
    return {inv: getComputedStyle(i).borderStyle, mon: getComputedStyle(m).borderStyle, ci: getComputedStyle(i).color, cm: getComputedStyle(m).color,
      labelWeight: label.fontWeight, labelCase: label.textTransform, cut: [i, m].some(n => n.getBoundingClientRect().right > innerWidth + 1 || n.getBoundingClientRect().width === 0)};
  });
  expect(s.mon).toBe('dashed');
  expect(s.inv).not.toBe('dashed');
  expect(s.cm).toBe(s.ci);   // same severity, same tone
  expect([s.labelWeight, s.labelCase]).toEqual(['800', 'uppercase']);
  expect(s.cut).toBe(false);
});

test('the alert line pulses while it holds an unacknowledged ACTION alert; Acknowledge stops it', async ({page}) => {
  await page.emulateMedia({reducedMotion: 'no-preference'});   // the suite's default is reduced motion (no pulse then)
  const acks: string[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/alerts/ack')) acks.push(String(r.postDataJSON()?.key)); });
  await withAlerts(page, [INVALIDATED]);
  const line = page.getByTestId('loose-alerts');
  await expect(line).toHaveAttribute('data-tone', 'action');
  expect(await line.evaluate(n => getComputedStyle(n).animationName)).not.toBe('none');
  await line.click();
  await page.locator('.ui-drawer[data-open="true"] button', {hasText: 'Acknowledge'}).click();
  await expect.poll(() => acks.includes('SIM-a-inv'), {timeout: 10_000}).toBe(true);
  await expect.poll(async () => (await line.count()) === 0 || (await line.getAttribute('data-tone')) !== 'action').toBe(true);
});

test('T-1335: "harder to exit" sits on its open position with the read facts', async ({page}) => {
  await withAlerts(page, [WORSE]);
  await selectNew(page, 'pos:p3');
  await expect.poll(() => page.evaluate(() => `${document.querySelector('[data-testid="react-desk"]')?.textContent || ''} ${document.querySelector('.ui-drawer')?.textContent || ''}`))
    .toMatch(/harder to exit: bid 9\.00 · spread 5\.3% \(max 2%\)/);
});
