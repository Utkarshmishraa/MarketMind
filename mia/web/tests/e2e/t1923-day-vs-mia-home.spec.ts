import {test, expect} from './support/test';
import {mockTrades} from './support/trades-fixtures';

test('T-1923 day comparison is available on Trades history performance from its date read', async ({page}) => {
  await mockTrades(page);
  const reads: string[] = [];
  await page.route(url => url.pathname.endsWith('/api/orchestrator/personal/day-review'), route => {
    reads.push(new URL(route.request().url()).searchParams.get('date') || '');
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({date: '2026-10-23', as_of: '2026-10-23T15:45:00+05:30',
      yours: {trades: 4, wins: 3, losses: 1, net: 2150, weak_entries: 1, flips: 0},
      mia: {ideas_alerted: 2, t1_before_stop: 1, stopped: 1, open: 0, net_after_costs: 350, label: 'PAPER', source: 'SIMULATED outcomes'},
      overlap: ['NIFTY · one overlapping idea'], label: 'Facts, not advice'} )});
  });
  await page.clock.setFixedTime(new Date('2026-10-23T11:30:00+05:30'));
  await page.goto('/personal-trades?tab=history');
  const views = page.getByTestId('history-views');
  await views.getByRole('button', {name: 'Performance'}).click();
  const review = page.getByTestId('trades-day-review');
  await expect(review).toBeVisible();
  await expect(review.getByTestId('dayreview-yours')).toContainText('Net after costs');
  await expect(review.getByTestId('dayreview-yours')).toContainText('₹2,150');
  await expect(review.getByTestId('dayreview-mia')).toContainText('SIMULATED · PAPER');
  await expect(review.getByTestId('dayreview-mia')).toContainText('₹350');
  await expect(review).toContainText('NIFTY · one overlapping idea');
  expect(reads).toContain('2026-10-23');
});
