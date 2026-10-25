import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';

// T-1659 (owner, System page 24 Oct 2026): "INCIDENT · Backtest Fetch: failed with exit code 1" (market-data was
// stopped), "WARNING · Backtest Run: backtest version mismatch (no further reason recorded)" (a rebuild was at 97/219)
// and Paper Replay's bare exit 2. Fixture batch-health body as the service now sends it; on the old page the lines
// showed the exit codes and the bare alert kind.
const fixedNow = new Date('2026-10-24T09:00:00+05:30');
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockHealth(page: Page) {
  const appOrigin = new URL(BASE_URL).origin;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (request.method() !== 'GET' && request.method() !== 'HEAD' && request.method() !== 'OPTIONS') return route.abort();
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (url.pathname.endsWith('/api/orchestrator/batch-health')) return route.fulfill(json({
      observed_at: '2026-10-24T03:30:00Z',
      alerts: [
        {severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'paper_replay', at: '2026-10-23T11:15:30Z', attempts: 1,
          reason: 'exit code 2: CONFIG: t857-cap2-15m: pre-registration docs/reviews/2026-10/t857-preregistration.md not found (write it first)',
          failure_class: 'PERMANENT', retry_stopped: true,
          plain_reason: 'a study file it needs (docs/reviews/2026-10/t857-preregistration.md) was missing in that version; fixed since: the running version (build 3431cf51) has it'},
        {severity: 'WARNING', kind: 'BATCH_JOB_FAILED', job: 'backtest_fetch', at: '2026-10-23T21:26:00Z', attempts: 1,
          reason: 'market-data was not running (stopped or restarting): its address could not be found (exit code 1: httpx.ConnectError: [Errno -2] Name or service not known)',
          failure_class: 'DEPENDENCY_DOWN', next_attempt_at: '2026-10-23T21:41:00Z', retry_stopped: false,
          plain_reason: 'market-data was not running (stopped or restarting): its address could not be found'},
        {severity: 'WARNING', kind: 'BACKTEST_VERSION_MISMATCH', job: 'backtest_run', at: '2026-10-24T03:26:00Z', reason: 'BLIND',
          plain_reason: 'rebuilding for the new version: 97 of 219 symbols (started 24 Oct 08:40 IST)', message: 'runner detail'},
      ],
      jobs: [{job: 'backtest_fetch', module: 'replay_lab.backtest.cli', session: '2026-10-23', status: 'FAILED', attempts: 1,
        exit_code: 1, reason: 'market-data was not running (stopped or restarting): its address could not be found',
        started_at: '2026-10-23T21:16:00Z', finished_at: '2026-10-23T21:26:00Z', last_success_session: '2026-10-22'}],
      incident_count: 1, warning_count: 2,
    }));
    if (url.pathname.endsWith('/batch/daily')) return route.fulfill(json({items: []}));
    if (url.pathname.endsWith('/operations/batches')) return route.fulfill(json({observed_at: '2026-10-24T03:30:00Z', jobs: []}));
    if (url.pathname.endsWith('/system/links')) return route.fulfill(json({items: [], observed_at: '2026-10-24T03:30:00Z'}));
    return route.fulfill(json({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'}));
  });
}

test('T-1659 System job lines say the plain cause, not an exit code or "no further reason"', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(fixedNow);
  await mockHealth(page);
  await page.goto('/system?view=jobs');

  const lines = page.getByRole('region', {name: 'Batch incidents and warnings'}).locator('p');
  const fetch = lines.filter({hasText: 'Backtest Fetch'});
  await expect(fetch).toContainText('Warning · Backtest Fetch: market-data was not running (stopped or restarting)');
  await expect(fetch).toContainText('next try 03:11');
  await expect(fetch).not.toContainText(/exit code|INCIDENT|Name or service/);

  const version = lines.filter({hasText: 'Backtest Run'});
  await expect(version).toContainText('rebuilding for the new version: 97 of 219 symbols');
  await expect(version).not.toContainText('no further reason recorded');

  const replay = page.getByRole('alert').filter({hasText: 'Paper Replay'});   // the one INCIDENT
  await expect(replay).toContainText('Urgent');
  await expect(replay).not.toContainText('INCIDENT');
  await expect(replay).toContainText('a study file it needs');
  await expect(replay).toContainText('fixed since: the running version (build 3431cf51) has it');
  await expect(replay).not.toContainText('exit code 2');
});
