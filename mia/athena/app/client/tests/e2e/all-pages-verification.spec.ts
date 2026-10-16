import {test, expect} from '@playwright/test';

const FIXTURE_NOW = new Date('2026-10-02T10:00:00Z');

test.beforeEach(async ({page}) => {
  await page.clock.setFixedTime(FIXTURE_NOW);
  // Shared across smoke and interaction checks. Fixture-specific routes may fulfil
  // their own isolated requests; no real approvals, settings writes or runs occur.
  await page.route('**/*', async route => {
    const method = route.request().method(), path = new URL(route.request().url()).pathname;
    if (path.endsWith('/api/operations/events') && method === 'POST') {
      await route.fulfill({status:204}); // Do not send test telemetry to the real collector.
    } else if (!['GET','HEAD','OPTIONS'].includes(method) && path !== '/knowledge/ask') {
      await route.fulfill({status:409, contentType:'application/json', body:'{"detail":"Read-only UI verification"}'});
    } else await route.continue();
  });
});

const pages = [
  ['/', 'Dashboard'], ['/dashboard', 'Dashboard'], ['/news', 'Market news'],
  ['/portfolio', 'Portfolio'], ['/backtesting', 'Research lab'], ['/session', 'Session and checks'], ['/system', 'System'],
  ['/settings', 'Settings'], ['/batches', 'Batch jobs'],
  ['/development', 'Development board'], ['/ux-designs', 'UX designs'], ['/chart', 'Live chart'],
  ['/orchestrator', 'Desk'],
  ['/insight', 'Market insight'], ['/market-insight', 'Market insight'], ['/kite-callback', null],
  ['/audit', 'Settings'], ['/ledger-maintenance', 'Settings'],
] as const;

for (const [path, heading] of pages) {
  test(`live page ${path}: content, viewport, requests and runtime`, async ({page}, info) => {
    const errors: string[] = [], failures: object[] = [], responses: object[] = [];
    // Keep audit output free of credentials, account bodies, query strings and HTML dumps.
    page.on('pageerror', error => errors.push(error.name));
    page.on('requestfailed', request => {
      const u = new URL(request.url());
      if (request.failure()?.errorText !== 'net::ERR_ABORTED')
        failures.push({port: u.port, path: u.pathname, reason: request.failure()?.errorText});
    });
    page.on('response', response => {
      if (response.status() >= 400) {
        const u = new URL(response.url());
        responses.push({port: u.port, path: u.pathname, status: response.status()});
      }
    });
    const started = performance.now();
    const response = await page.goto(path, {waitUntil: 'domcontentloaded'});
    expect(response?.status()).toBeLessThan(400);
    if (path === '/audit' || path === '/ledger-maintenance')
      expect(new URL(page.url()).pathname).toBe('/settings');
    await expect(page.locator('.app-shell')).toBeVisible();
    if (heading) await expect(page.getByRole('heading', {name: heading, exact: true})).toBeVisible();
    else if (path === '/kite-callback') await expect(page.getByRole('link', {name:'Back to Settings'})).toBeVisible();
    else await expect(page.locator('main, .heatmap-header').first()).toBeVisible();
    const shellReadyMs = performance.now() - started;
    // Bounded settle: streaming connections mean networkidle is inappropriate.
    await page.waitForTimeout(3500);
    const metrics = await page.evaluate(() => {
      const root = document.documentElement;
      const scrollRegions = [...document.querySelectorAll('main,section,div')].filter(element => {
        const style = getComputedStyle(element), rect = element.getBoundingClientRect();
        return rect.height > 50 && rect.width > 50 && ['auto','scroll'].includes(style.overflowY) && element.scrollHeight > element.clientHeight + 2;
      }).map(element => {
        let parent = element.parentElement, nested = false;
        while (parent) {
          if (['auto','scroll'].includes(getComputedStyle(parent).overflowY) && parent.scrollHeight > parent.clientHeight + 2) nested = true;
          parent = parent.parentElement;
        }
        return {tag: element.tagName, label: element.getAttribute('aria-label'), nested};
      });
      return {width: innerWidth, height: innerHeight, documentWidth: root.scrollWidth,
        documentHeight: root.scrollHeight, scrollRegions, headingCount: document.querySelectorAll('h1').length,
        alerts: document.querySelectorAll('[role=alert]').length};
    });
    await info.attach('sanitised-page-audit', {body: JSON.stringify({path, finalPath: new URL(page.url()).pathname,
      shellReadyMs, metrics, errors, failures, responses}, null, 2), contentType: 'application/json'});
    expect.soft(errors, 'Unhandled page exceptions').toEqual([]);
    expect.soft(failures, 'Unreachable services prevent full integration acceptance').toEqual([]);
    const unexpectedResponses = responses.filter((item:any) => !(item.status === 409 && item.path === '/api/orchestrator/replay/kite'));
    expect.soft(unexpectedResponses, 'Unavailable data or broken endpoints prevent full integration acceptance').toEqual([]);
    expect.soft(metrics.documentWidth, 'No root horizontal overflow').toBeLessThanOrEqual(metrics.width + 2);
    if (path === '/news') {
      expect.soft(metrics.scrollRegions.filter(region => region.nested), 'News must not have nested vertical scrollbars').toEqual([]);
      expect.soft(metrics.scrollRegions.length, 'One News content scroll owner').toBeLessThanOrEqual(1);
    }
    if (path !== '/orchestrator')
      expect.soft(metrics.documentHeight, 'One viewport; details must scroll internally').toBeLessThanOrEqual(metrics.height + 2);
    // Public-data screenshots only; never capture accounts, settings credentials or chat bodies.
    if (['/news','/development','/batches','/chart'].includes(path))
      await info.attach('public-workspace', {body: await page.screenshot(), contentType: 'image/png'});
  });
}

test('live workspaces preserve navigation and research pane controls', async ({page}) => {
  await page.goto('/backtesting');
  await expect(page.locator('#backtesting-pane')).toBeAttached();
  await expect(page.locator('#research-pane')).toBeAttached();
  const switcher = page.getByRole('navigation', {name:'Workspace panes'});
  await expect(switcher.getByRole('button')).toHaveCount(2);
  for (const button of await switcher.getByRole('button').all()) {
    await button.click(); await expect(button).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator(`#${await button.getAttribute('aria-controls')}`)).toBeVisible();
  }
  await page.goto('/development');
  await expect(page.getByRole('button').filter({hasText:'T-049'})).toBeVisible();
  await page.getByLabel('Search tasks').fill('T-049');
  await page.getByRole('button').filter({hasText:'T-049'}).click();
  await expect(page.getByRole('dialog')).toContainText('Claude');
  await page.getByRole('button', {name:'Close task details'}).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.goto('/batches');
  await expect(page.getByRole('navigation', {name:'Batch jobs'}).getByRole('button')).not.toHaveCount(0);
  // F7-14: the duplicate NOT_IMPLEMENTED "External reference comparison" card is gone (the Liquide comparison card remains).
  await expect(page.getByRole('button').filter({hasText:'External reference comparison'})).toHaveCount(0);
  await page.getByRole('button').filter({hasText:'Daily decision report'}).click();
  await expect(page.getByRole('region', {name:'Selected job details'})).toContainText('Stored decision summaries');
});

test('isolated fixture: backtest metrics and grounded chat stay visible with separate context', async ({page}) => {
  await page.route('**/backtest/**', route => route.fulfill({contentType:'application/json', body:JSON.stringify(
    route.request().method() === 'POST'
      ? {mode:'SIMULATED_TEST_ONLY', symbol:'RELIANCE', metrics:{win_rate:0.5,total_trades:4,profit_factor:1.2}, limitations:['UI fixture; not financial evidence']}
      : {runs:[]})}));
  await page.route('**/knowledge/metrics', route => route.fulfill({contentType:'application/json', body:'{"status":"TEST_ONLY","documents":{"count":2}}'}));
  await page.route('**/knowledge/ask', route => route.fulfill({contentType:'application/json', body:JSON.stringify({
    status:'TEST_ONLY',intent:'research',answer:'Fixture answer grounded in the supplied source.',
    limitations:['UI fixture; no accuracy claim'],citations:[{sourceName:'Fixture evidence',excerpt:'Fixture source excerpt',publishedAt:'2026-10-02',indexedAt:'2026-10-02'}],results:[]})}));
  await page.goto('/backtesting');
  await page.getByLabel('Start date').fill('2026-09-01');
  await page.getByLabel('End date').fill('2026-09-30');
  await page.getByRole('button', {name:'Run backtest', exact:true}).click();
  await expect(page.getByRole('region', {name:'Backtest result'})).toContainText('50.0%');
  await page.getByRole('navigation', {name:'Workspace panes'}).getByRole('button', {name:'Chat & evidence'}).click();
  await page.getByLabel('Research question').fill('Explain the recorded evidence');
  await page.getByRole('form', {name:'Ask a question'}).getByRole('button', {name:/Ask|Search/}).click();
  await expect(page.getByRole('region', {name:'Grounded answer'})).toContainText('Fixture source excerpt');
  await expect(page.locator('#research-pane')).toContainText('Backtest results and previous answers are not sent to chat');
});

test('live settings and portfolio section tabs expose their content', async ({page}) => {
  for (const path of ['/settings','/portfolio']) {
    await page.goto(path);
    const navigation = page.getByRole('navigation', {name:'Page sections'});
    await expect(navigation).toBeVisible();
    const buttons = navigation.getByRole('button');
    expect(await buttons.count()).toBeGreaterThan(1);
    for (const button of await buttons.all()) {
      await button.click();
      await expect(button).toHaveAttribute('aria-pressed','true');
      await expect(page.locator('.section-deck-panel > section:visible')).toHaveCount(1);
    }
  }
});

test('live Orchestrator starts with F&O and lifecycle priority controls', async ({page}, info) => {
  await page.goto('/orchestrator');
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.getByRole('heading', {name:'Trade monitor',exact:true})).toBeVisible();
  await expect(frame.locator('.ideas-segments > button').first()).toHaveClass(/segment-fno/);
  await expect(frame.getByRole('button', {name:'Active',exact:true})).toBeVisible();
  await expect(frame.getByRole('button', {name:'Target hits',exact:true})).toBeVisible();
  await expect(frame.getByRole('button', {name:/Stop approaching|Stop near/,exact:true})).toBeVisible();
  for (const label of ['Stop approaching', 'Active trades', 'Target hits'])
    await expect(frame.getByRole('heading', {name:new RegExp(`^${label} ·`)})).toBeVisible();
  await info.attach('public-trade-desk', {body:await page.locator('iframe').screenshot(),contentType:'image/png'});
});

test('isolated fixture: chart renders candles and survives a plain-text server failure', async ({page}, info) => {
  const errors:string[]=[]; page.on('pageerror',error=>errors.push(error.name));
  let failing=false, requests=0;
  await page.route('**/api/orchestrator/chart-data?*', route => {
    requests++;
    if(failing) return route.fulfill({status:500,contentType:'text/plain',body:'Internal Server Error'});
    return route.fulfill({contentType:'application/json',body:JSON.stringify({symbol:'NIFTY',interval:'5minute',count:3,to:'2026-10-02T10:00:00Z',candles:[
      {time:1790931600,open:23000,high:23030,low:22990,close:23020,volume:10},
      {time:1790931900,open:23020,high:23040,low:23010,close:23035,volume:20},
      {time:1790932200,open:23035,high:23050,low:23025,close:23045,volume:30}],indicators:{ema20:[],ema50:[]}})});
  });
  await page.goto('/chart');
  await expect(page.getByText(/3 candles/)).toBeVisible();
  await expect(page.locator('canvas').first()).toBeVisible();
  expect(requests).toBe(1);
  await info.attach('fixture-chart',{body:await page.screenshot(),contentType:'image/png'});
  failing=true;
  await page.getByRole('button',{name:/Refresh/}).click();
  await expect(page.locator('main [role=alert]')).toContainText('HTTP 500');
  await expect(page.locator('main [role=alert]')).not.toContainText('Unexpected token');
  await expect(page.getByText(/3 candles/)).toHaveCount(0);
  expect(errors).toEqual([]);
});


test('live Kite replay loads a session chart and supports broader timeframes without approvals', async ({page}, info) => {
  // This endpoint only fetches historical bars and computes a report/in-memory cache.
  // All other write routes remain blocked by the shared guard.
  await page.route('http://127.0.0.1:8001/api/orchestrator/replay/kite', route =>
    route.request().method() === 'POST' ? route.continue() : route.fallback());
  await page.goto('/orchestrator');
  const frame=page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await frame.getByRole('navigation',{name:'Market workspace'}).getByRole('button',{name:'Replay',exact:true}).click();
  await expect(frame.locator('#replay-summary')).toContainText(/\d+ candles/, {timeout:30000});
  await expect(frame.locator('#replay-chart canvas').first()).toBeVisible();
  await expect(frame.locator('#replay-download')).toBeEnabled();
  await frame.locator('#replay-timeframe').selectOption('15');
  await expect(frame.locator('#replay-detail')).toContainText('15m');
  await frame.locator('#replay-timeframe').selectOption('60');
  await expect(frame.locator('#replay-detail')).toContainText('1h');
  await info.attach('public-replay-chart',{body:await page.locator('iframe').screenshot(),contentType:'image/png'});
});
