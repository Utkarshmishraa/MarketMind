// T-906 (SSOT-06): a manual F&O exit at 15:35 (inside the 15:40 F&O close of the closing-auction era) is accepted and
// sent to the Trade Tracker; a time after the schedule's close is refused by the time input. The old journal hard-coded
// 09:15-15:30 and refused every F&O exit at 15:31-15:39. Mocked backends, fixed clock, the real session schedule (read
// by the page's server config).
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t906-journal-fo-close   (the gate: bash scripts/client-e2e.sh)
import {test, expect, type Page} from './support/test';

const DAY = '2026-10-08';
const NOW = new Date(`${DAY}T15:45:00+05:30`);

async function mockBackends(page: Page, posted: unknown[], now = NOW) {
  await page.clock.setFixedTime(now);
  const json = (body: unknown) => ({contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/mia-backend/tracker/api/tracker/manual-trades*', async route => {
    const req = route.request();
    if (req.method() === 'POST') {
      const body = req.postDataJSON();
      posted.push(body);
      return route.fulfill(json({trade: {...body, id: 'm-1', source: 'MANUAL'}}));
    }
    return route.fulfill(json({items: [], summary: null}));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json({
    as_of: now.toISOString(), items: [], day: {open_legs: 0},
    sync: {last_sync_status: 'OK', last_ok_sync_at: now.toISOString(), last_sync_at: now.toISOString(), market: 'CLOSED'}})));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json({items: [], totals: null})));
}

async function openJournalForm(page: Page) {
  await page.setViewportSize({width: 1366, height: 768});
  // T-1394 port (spec 6.3): the journal is the "Journal and import" view of Trades › History
  await page.goto('/personal-trades?tab=history');
  await page.getByTestId('history-views').getByRole('button', {name: 'Journal and import'}).click({timeout: 30_000});
  await page.getByText('Add a trade not in this Kite account').click();
  const form = page.getByRole('form', {name: 'Record a manual trade'});
  await expect(form).toBeVisible({timeout: 30_000});
  return form;
}

test('T-906 a manual F&O exit at 15:35 is accepted (F&O closes 15:40 since the closing auction)', async ({page}) => {
  const posted: Array<Record<string, unknown>> = [];
  await mockBackends(page, posted);
  const form = await openJournalForm(page);
  await form.getByLabel('Contract').fill('NIFTY 25000 CE (fixture)');
  await form.getByLabel('Lot size').fill('75');
  await form.getByLabel('Entry IST').fill('15:20');
  await form.getByLabel('Entry ₹').fill('100');
  await form.getByLabel('Exit IST').fill('15:35');
  await form.getByLabel('Exit ₹').fill('110');
  await form.getByLabel('Reason').fill('fixture trade');
  // the inputs carry the schedule's window, not 15:30
  await expect(form.getByLabel('Exit IST')).toHaveAttribute('max', '15:40');
  await form.getByRole('button', {name: 'Record trade'}).click();
  await expect(page.getByText(/^Recorded NIFTY 25000 CE \(fixture\) at/)).toBeVisible();
  expect(posted).toHaveLength(1);
  expect(posted[0].exit_at).toBe(`${DAY}T15:35:00+05:30`);
  await expect(page.getByText(/must be within 09:15-15:30/)).toHaveCount(0);
});

test('T-906 an exit after the schedule close (15:41) is refused before anything is sent', async ({page}) => {
  const posted: unknown[] = [];
  await mockBackends(page, posted);
  const form = await openJournalForm(page);
  const exit = form.getByLabel('Exit IST');
  await exit.fill('15:41');
  expect(await exit.evaluate((el: HTMLInputElement) => el.validity.rangeOverflow)).toBe(true);
  await exit.fill('15:39');
  expect(await exit.evaluate((el: HTMLInputElement) => el.validity.rangeOverflow)).toBe(false);
  expect(posted).toHaveLength(0);
});

test('an unverified day explains that the schedule is unavailable in plain words', async ({page}) => {
  const posted: unknown[] = [];
  await mockBackends(page, posted, new Date('1999-12-31T10:00:00+05:30'));
  const form = await openJournalForm(page);
  await form.getByLabel('Contract').fill('NIFTY 25000 CE (fixture)');
  await form.getByLabel('Lot size').fill('75');
  await form.getByLabel('Entry ₹').fill('100');
  await form.getByLabel('Reason').fill('fixture trade');
  const entry = form.getByLabel('Entry IST');
  await entry.evaluate(input => input.removeAttribute('required')); // reach the form's custom validation, not browser's required prompt
  await form.getByRole('button', {name: 'Record trade'}).click();
  const validation = page.getByRole('status').filter({hasText: 'Entry time must be HH:MM IST'});
  await expect(validation).toContainText('session schedule is unavailable');
  await expect(validation).not.toContainText('UNAVAILABLE');
  expect(posted).toHaveLength(0);
});
