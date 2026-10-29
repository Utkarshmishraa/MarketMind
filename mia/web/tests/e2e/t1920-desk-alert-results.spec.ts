import {test, expect} from './support/test';
import {T0, openNew, readyNew, type DeskFixture, noFramedDeskPaths, startDeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const isoDay = (ms: number) => new Date(ms).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
const addDays = (day: string, count: number) => new Date(Date.parse(`${day}T00:00:00Z`) + count * 86400000).toISOString().slice(0, 10);

test('T-1920 Desk shows today and the previous verified session alerts with linked outcomes', async ({page}) => {
  const today = isoDay(T0), previous = addDays(today, -1);
  const requested: string[] = [];
  await openNew(page, fx, {override: url => {
    if (url.pathname.endsWith('/config-context')) return {schedule: {session_days: {days: {[today]: 'OPEN', [previous]: 'OPEN'}}}};
    if (url.pathname.endsWith('/alerts/history')) {
      const day = url.searchParams.get('date') || '';
      requested.push(`history:${day}`);
      return {count: 1, items: [{event_id: `alert-${day}`, event_at: `${day}T10:15:00+05:30`, tier: 'action', event_type: 'TARGET_1_HIT',
        idea_id: day === today ? 'idea-today' : 'idea-previous', tradingsymbol: day === today ? 'TODAYCE' : 'PREVPE', summary: `${day} alert summary`}]};
    }
    if (url.pathname.endsWith('/session-outcomes')) {
      const day = url.searchParams.get('date') || '';
      requested.push(`outcomes:${day}`);
      return {items: [{idea_id: day === today ? 'idea-today' : 'idea-previous', outcome: day === today ? 'T1_BEFORE_STOP' : 'STOP_FIRST',
        r_multiple: day === today ? 1.5 : -1, net_rupees_1_lot: day === today ? 900 : -650}]};
    }
    return undefined;
  }});
  await readyNew(page);
  await page.locator('[data-testid="react-desk"] [data-kpi="decide"]').click();
  const earlier = page.getByTestId('desk-alerts-earlier-today');
  await expect(earlier).toContainText('TODAYCE');
  await expect(earlier).toContainText('Target 1 before the stop');
  await expect(earlier).toContainText('+1.5 R');
  expect(requested).toContain(`history:${previous}`);
  const prior = page.getByTestId('desk-alerts-previous-session');
  await expect(prior).toContainText('PREVPE');
  await expect(prior).toContainText('Stop hit first');
  await expect(prior).toContainText('−1 R');
  expect(requested).toContain(`history:${today}`);
  expect(requested).toContain(`outcomes:${today}`);
  expect(requested).toContain(`outcomes:${previous}`);
});
