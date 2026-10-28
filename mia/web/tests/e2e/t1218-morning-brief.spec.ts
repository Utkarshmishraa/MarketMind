import {test, expect} from './support/test';
import {BASE_URL} from './support/env';
import {BRIEF_AT, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

test('T-1218 pre-open brief shows bias and existing levels, sourced unavailable data and stale data', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T09:10:00+05:30'));
  await mockBackends(page, undefined, PREMARKET_PLAN, BRIEF_AT);
  await page.goto(`${BASE_URL}/dashboard`);
  const brief = page.getByTestId('morning-brief');
  await expect(brief).toBeVisible();
  await expect(brief.getByTestId('brief-bias')).toHaveText('RANGE');
  await expect(brief.getByTestId('brief-above')).toContainText('above 25,250 -> next 25,300 / 25,400');
  await expect(brief).toContainText('Not available (option data not published yet)');
  await expect(brief).toContainText('older than the session');   // T-1943: a stale fact in words, never STALE
  await expect(brief).toContainText('Kite daily candle');
  await expect(page.getByTestId('evening-recap')).toHaveCount(0);
});

test('T-1218 evening recap renders only after 15:30 with sourced session outcomes', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T15:35:00+05:30'));
  const closeAt = '2026-10-08T15:35:00+05:30';
  const plan = {...PREMARKET_PLAN, evening_recap: {visible: true, session: '2026-10-08', ideas: 4, hits: 2, stops: 1,
    total_r: 1.25, biggest_mover: {symbol: 'NIFTY', r: 1.5, source: 'Orchestrator session outcomes', as_of: closeAt},
    source: 'Orchestrator session outcomes', as_of: closeAt, reasons: {}}};
  await mockBackends(page, undefined, plan);
  await page.goto(`${BASE_URL}/dashboard`);
  const recap = page.getByTestId('evening-recap');
  await expect(recap).toBeVisible();
  await expect(recap).toContainText('4');
  await expect(recap).toContainText('+1.25 R');
  await expect(recap).toContainText('NIFTY · +1.50 R');   // T-2160: the one R formatter (signed, two decimals)
  await expect(recap).toContainText("MIA's idea results");   // T-1943: the source in words
  await expect(recap).toContainText('as of');
});
