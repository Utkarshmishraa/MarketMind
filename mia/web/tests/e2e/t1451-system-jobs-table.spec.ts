import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// Owner 23 Oct 20:26 (live, System › Jobs): a column of tall cards with an inner scroll and no run time per job; the detail
// opened on "Market news collection" and read "Last run 1 Jan 1970" / "Duration 0ms" (epoch 0 as a date); a banner said
// "WARNING · Backtest Run: needs attention" while the list said SUCCESS; AI jobs read UNAVAILABLE as a fault. Now one compact
// table (job, status, last run, duration, next run), the detail opens on the first failed job, epoch 0 reads "Not recorded",
// banner and row share one state and the banner names why, and a stopped AI reads "AI stopped". SIMULATED, fixed clock.
const fixedNow = new Date('2026-10-23T20:30:00+05:30');
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockJobs(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({
      observed_at: '2026-10-23T14:00:00Z',
      backtest_results: {state: 'STALE', stale: true},
      alerts: [{severity: 'WARNING', kind: 'BACKTEST_RESULTS_STALE', job: 'backtest_run', at: '2026-10-23T12:00:00Z'}],
      jobs: [
        {job: 'backtest_run', module: 'backtest.cli', session: '2026-10-23', status: 'SUCCESS', attempts: 1, exit_code: 0, started_at: '2026-10-23T11:00:00Z', finished_at: '2026-10-23T11:05:00Z'},
        {job: 'market_events', module: 'market_events.cli', session: '2026-10-23', status: 'FAILED', attempts: 2, exit_code: 1, reason: 'source did not answer',
          started_at: '2026-10-23T10:00:00Z', finished_at: '2026-10-23T10:01:00Z', last_success_session: '2026-10-22'},
      ],
    }));
    if (url.pathname.endsWith('/batch/daily')) return route.fulfill(json({items: []}));
    if (url.pathname.endsWith('/operations/batches')) return route.fulfill(json({observed_at: '2026-10-23T14:00:00Z', jobs: [
      {id: 'news-ingestion', name: 'Market news collection', owner: 'MIA batch scheduler', status: 'SUCCESS', href: '/news', last_run_at: 0, duration_ms: 0, interval_seconds: 60,
        coverage: 'Fixture job.', result: {status: 'SUCCESS'}, history: []},
      {id: 'aiad-news', name: 'AI news writer', owner: 'AIAD', status: 'UNAVAILABLE', href: '/system?tab=ai', coverage: 'Fixture job.', history: []},
      {id: 'recorder', name: 'Minute recorder', owner: 'MIA batch scheduler', status: 'SUCCESS', href: '/system', last_run_at: '2026-10-23T14:55:00Z', duration_ms: 1500, interval_seconds: 60, history: []},
    ]}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-23T14:00:00Z'}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

for (const [w, h] of [[1366, 768], [1568, 800]] as const) {
  test(`T-1451 System › Jobs at ${w}x${h}: one compact table, honest times, one state per job, opens on the failed job`, async ({page}) => {
    await page.setViewportSize({width: w, height: h});
    await page.clock.setFixedTime(fixedNow);
    await mockJobs(page);
    await page.goto('/system?view=jobs');
    const table = page.getByTestId('job-table');
    await expect(table).toBeVisible({timeout: 30_000});
    await expect(table.locator('thead th')).toHaveText(['Job', 'Status', 'Last run', 'Duration', 'Next run']);
    // compact rows, no inner scroll, no run of "MIA batch scheduler" repeated per job
    const facts = await page.evaluate(() => {
      const wrap = document.querySelector('[aria-label="Batch jobs"]') as HTMLElement;
      const rows = Array.from(wrap.querySelectorAll<HTMLElement>('tbody tr'));
      return {scrolls: wrap.scrollHeight > wrap.clientHeight + 1, rowH: Math.max(...rows.map((r) => r.getBoundingClientRect().height)),
        owners: (wrap.textContent || '').split('MIA batch scheduler').length - 1};
    });
    expect(facts.scrolls, 'no inner scroll').toBe(false);
    expect(facts.rowH, 'a job is one compact row').toBeLessThanOrEqual(36);
    expect(facts.owners, 'the owner is not repeated on every row').toBe(0);
    // the detail opens on the first failed / warning job, not on the first in the list
    await expect(page.getByRole('region', {name: 'Selected job details'}).getByRole('heading', {level: 2})).toHaveText('After-close: market events');   // T-1473: the job name in words
    // epoch 0 is "not recorded", never 1970; a duration needs a run time
    const text = await page.locator('body').innerText();
    expect(text).not.toMatch(/1970|1 Jan 1970/);
    // T-2142: no row for the daily decision report nothing writes (it said "no recorded reports" for weeks)
    expect(text).not.toContain('Daily decision report');
    const news = table.locator('tr', {hasText: 'Market news collection'});
    await expect(news.locator('td').nth(0)).toHaveText('SUCCESS');
    await expect(news.locator('td').nth(1)).toHaveText('—');
    await expect(news.locator('td').nth(2)).toHaveText('—');
    await news.getByRole('button').click();
    const detail = page.getByRole('region', {name: 'Selected job details'});
    await expect(detail).toContainText('Last runNot recorded');
    await expect(detail).toContainText('DurationNot recorded');
    // banner and row are the same state, and the banner names why
    const banner = page.getByRole('region', {name: 'Batch incidents and warnings'});
    await expect(banner).toContainText('Backtest Run');
    await expect(banner).toContainText('STALE');
    await expect(banner).not.toContainText('needs attention');
    await expect(table.locator('tr', {hasText: 'After-close: backtest run'}).locator('td').first()).toHaveText('Warning');
    // a stopped AI is a calm word, not a fault
    const ai = table.locator('tr', {hasText: 'AI news writer'});
    await expect(ai.locator('td').first()).toHaveText('AI stopped');
    await expect(ai.locator('td').first().locator('span')).toHaveAttribute('data-tone', 'info');
    // run time and duration where recorded
    const rec = table.locator('tr', {hasText: 'Minute recorder'});
    await expect(rec.locator('td').nth(2)).toHaveText('1.5 s');
  });
}
