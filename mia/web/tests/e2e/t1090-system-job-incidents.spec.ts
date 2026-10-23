import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

const fixedNow = new Date('2026-10-19T07:30:00+05:30');
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockJobs(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({
      observed_at: '2026-10-19T02:00:00Z',
      alerts: [{severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'market_events', at: '2026-10-19T00:00:00Z',
        attempts: 2, reason: 'job exited 0 but reported no result (it may have produced nothing); attempt 2 failed',
        next_attempt_at: '2026-10-19T01:16:00Z', message: 'runner detail must stay hidden'}],
      jobs: [{job: 'market_events', module: 'market_events.cli', session: '2026-10-19', status: 'FAILED', attempts: 2,
        exit_code: 0, reason: 'job exited 0 but reported no result', started_at: '2026-10-19T00:00:00Z',
        finished_at: '2026-10-19T00:01:00Z', last_success_session: '2026-10-18'}],
    }));
    if (url.pathname.endsWith('/batch/daily')) return route.fulfill(json({items: []}));
    if (url.pathname.endsWith('/operations/batches')) return route.fulfill(json({observed_at: '2026-10-19T02:00:00Z', jobs: []}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-19T02:00:00Z'}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

test('T-1090 incident copy is plain and its job link selects the job', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(fixedNow);
  await mockJobs(page);
  await page.goto('/system?view=jobs');

  const incident = page.getByRole('alert').filter({hasText: 'Market-data archive'});
  await expect(incident).toContainText('Market-data archive: finished without a result record');
  await expect(incident).toContainText('next try 06:46');
  await expect(incident).not.toContainText(/attempt 2|produced nothing|job exited 0/);
  const jobLink = incident.getByRole('link', {name: 'Market-data archive'});
  await expect(jobLink).toHaveAttribute('href', '#job-scheduler-market_events');
  await jobLink.click();
  await expect(page.locator('#job-scheduler-market_events')).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByRole('heading', {name: 'After-close: market events'})).toBeVisible();   // T-1473: the job name in words
});
