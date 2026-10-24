import {test, expect, type Page} from './support/test';

// T-1641: the Dashboard's session phase is the server schedule reader's answer (config/session_days.json from
// mia/market_schedule.py), so Diwali Muhurat on Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941: pre-open 14:05, F&O
// 14:20-15:40) is a session. Mocked backends (every service read 503), fixed clock, MIA's real config files.
// Old behaviour: the browser judged the day by weekday, so Sun 8 Nov was WEEKEND all day and Mon 9 Nov morning showed
// Fri 6 Nov as the last session close.
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function dashboardAt(page: Page, instant: string) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(instant));
  await page.route('**/mia-backend/**', route => route.fulfill(json({detail: 'fixture route not defined'}, 503)));
  await page.goto('/dashboard');
  return page.locator('main[data-page="dashboard"]');
}

for (const [instant, phase] of [
  ['2026-11-07T10:00:00+05:30', 'WEEKEND'],     // Sat 7 Nov
  ['2026-11-08T14:30:00+05:30', 'SESSION'],     // Sun 8 Nov, Muhurat continuous trading
  ['2026-11-08T16:00:00+05:30', 'CLOSED'],      // Sun 8 Nov, after the Muhurat F&O close 15:40
  ['2026-11-09T10:00:00+05:30', 'SESSION'],     // Mon 9 Nov, a regular session
] as const) {
  test(`T-1641 dashboard phase at ${instant} is ${phase}`, async ({page}) => {
    const main = await dashboardAt(page, instant);
    await expect(main).toHaveAttribute('data-phase', phase, {timeout: 30_000});
  });
}
