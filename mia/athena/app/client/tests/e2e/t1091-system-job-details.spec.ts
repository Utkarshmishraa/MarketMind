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
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({observed_at: '2026-10-19T02:00:00Z', alerts: [], jobs: []}));
    if (url.pathname.endsWith('/batch/daily')) return route.fulfill(json({items: []}));
    if (url.pathname.endsWith('/operations/batches')) return route.fulfill(json({observed_at: '2026-10-19T02:00:00Z', jobs: [{
      id: 'news-ingestion', name: 'News ingestion', owner: 'Orchestrator', status: 'SUCCESS', href: '/news',
      source: '/srv/marketmind/jobs/news_ingestion.py', coverage: 'Read-only fixture job.', last_run_at: '2026-10-19T01:30:00Z',
      result: {status: 'SUCCESS', items: 12, source: '/srv/data/news.json', module: 'news_ingestion.cli', session: '2026-10-19'},
      history: [{at: '2026-10-19T01:30:00Z', status: 'SUCCESS', module: 'news_ingestion.cli', source: '/srv/data/news.json', result: {items: 12, mode: 'cached'}}],
    }]}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-19T02:00:00Z'}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

test('T-1091 job results use readable lines and keep source paths in details', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(fixedNow);
  await mockJobs(page);
  await page.goto('/system?view=jobs');

  const detail = page.getByRole('region', {name: 'Selected job details'});
  await expect(detail.getByRole('heading', {name: 'News ingestion'})).toBeVisible();
  await expect(detail.getByRole('list').getByText('status: SUCCESS')).toBeVisible();
  await expect(detail.getByText('items: 12')).toBeVisible();
  await expect(detail.getByText('source: /srv/data/news.json')).toHaveCount(0);
  const visibleText = await page.locator('body').evaluate(element => (element as HTMLElement).innerText);
  expect(visibleText).not.toMatch(/[{}]|\.py\b/);
  await detail.getByLabel('Job source details').click();
  await expect(detail.getByText('/srv/marketmind/jobs/news_ingestion.py')).toBeVisible();
});
