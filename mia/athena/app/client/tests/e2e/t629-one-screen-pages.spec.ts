import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

async function mockReadOnlyBackends(page: import('@playwright/test').Page) {
  const app = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.origin === app.origin && (['/session', '/settings', '/ux-designs', '/system', '/development', '/news'].includes(url.pathname) || url.pathname.startsWith('/_next/') || url.pathname === '/favicon.ico')) {
      return route.continue();
    }
    if (url.pathname.endsWith('/news')) {
      const items = Array.from({length: 18}, (_, index) => ({id: `fixture-news-${index + 1}`, title: `Market update ${index + 1}: NIFTY and rate context`,
        description: 'Fixture headline summary with context for the page fit check.', url: `https://example.invalid/news/${index + 1}`,
        source: `Fixture wire ${index + 1}`, publisher: `Publisher ${index + 1}`, region: 'India', publishedAt: '2026-10-08T06:11:00Z',
        tickers: index === 0 ? ['NIFTY'] : [], indiaImpact: index < 2 ? [{channel: 'rates', interpretation: 'Context only; not a trade call.'}] : []}));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items, total: 18,
        page: {nextOffset: 18, hasMore: false}, fetchedAt: '2026-10-08T06:11:00Z', ingestion: {sourceCount: 3, refreshing: false}})});
    }
    if (url.pathname.endsWith('/system/links')) {
      const groups = ['Trading services', 'Market data', 'AI services', 'Operations'];
      const items = Array.from({length: 21}, (_, index) => ({name: `Service ${String(index + 1).padStart(2, '0')}`,
        group: groups[Math.floor(index / 6)], status: index % 4 === 0 ? 'DEGRADED' : 'UP', ms: 18 + index,
        description: `Fixture health detail for service ${index + 1}.`, url: 'http://127.0.0.1:8000/health'}));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items})});
    }
    if (url.pathname.endsWith('/development/board')) {
      const states = ['TODO', 'IN PROGRESS', 'IN REVIEW', 'READY TO DEPLOY', 'BLOCKED', 'DONE', 'UNKNOWN'];
      const items = states.flatMap(state => Array.from({length: 6}, (_, index) => ({id: `${state.replaceAll(' ', '-')}-${index + 1}`,
        title: `${state} task ${index + 1}`, owner: 'Claude', reviewer: 'Codex', priority: 'P2', state,
        category: 'TASK', reported_status: 'Fixture status. Review pending.', scope: 'Mock board row for containment.'})));
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({items, task_count: items.length,
        done_count: 6, source: 'fixture', updated_at: '2026-10-08T06:11:00Z', completion_basis: 'fixture'})});
    }
    if (url.origin === app.origin && url.pathname === '/api/ux-designs') {
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({designs: [
        {id: 'fixture-one', page: 'Dashboard', ticket: 'T-552', version: 2, title: 'One-screen overview', lead_status: 'DRAFT', notes: 'Keep the primary signal in view.', effective: {since: '2026-10-08T06:11:00Z'}},
        {id: 'fixture-two', page: 'Portfolio', ticket: 'T-595', version: 1, title: 'Portfolio review', lead_status: 'IN_REVIEW', notes: 'Fixture card for overflow measurement.', effective: {since: '2026-10-08T06:11:00Z'}},
        {id: 'fixture-three', page: 'Market insight', ticket: 'T-608', version: 2, title: 'Context and chain', lead_status: 'DRAFT', notes: 'Fixture card for overflow measurement.', effective: {since: '2026-10-08T06:11:00Z'}},
      ], problems: []})});
    }
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({mode: 'SIMULATED', items: [], checks: [], symbols: [], status: 'UNKNOWN'})});
  });
}

test('T-629 Settings keeps Kite status and section controls on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/settings?settings=v2');
  const root = page.locator('[data-viewer]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('navigation', {name: 'Settings sections'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'Zerodha Kite'})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const root = document.querySelector('[data-viewer]') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, viewportHeight: innerHeight,
      bottom: box.bottom, scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'Settings has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'Settings root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'Settings root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('settings-v2-one-screen-1366x768.png', {fullPage: false});
  await info.attach('settings-v2-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 UX designs keeps the review status visible on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/ux-designs');
  const root = page.locator('[data-ux-designs], div[class*="UxDesigns_page"]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('heading', {name: 'UX designs'})).toBeVisible();
  await expect(root.getByRole('heading', {name: 'One-screen overview'})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const root = document.querySelector('[data-ux-designs], div[class*="UxDesigns_page"]') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, bottom: box.bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'UX designs has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'UX designs root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'UX designs root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('ux-designs-one-screen-1366x768.png', {fullPage: false});
  await info.attach('ux-designs-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 System keeps service health visible on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/system');
  const root = page.getByRole('heading', {name: 'System'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByRole('heading', {name: 'System'})).toBeVisible();
  await expect(root.getByText('15/21 reachable')).toBeVisible();
  await expect(root.getByRole('link', {name: /Service 21/})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const title = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.trim() === 'System');
    const root = title?.closest('main') as HTMLElement;
    const box = root.getBoundingClientRect();
    return {documentHeight: document.documentElement.scrollHeight, bottom: box.bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'System has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'System root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'System root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('system-links-one-screen-1366x768.png', {fullPage: false});
  await info.attach('system-links-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 Development keeps board counts visible and long columns collapsed at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/development');
  const root = page.getByRole('heading', {name: 'Development board'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByText('42 matching tasks/reviews')).toBeVisible();
  const todo = root.getByRole('region', {name: 'TODO'});
  await expect(todo.locator(':scope > button')).toHaveCount(2);
  const more = todo.locator('details');
  await expect(more).toContainText('Show 4 more');
  await expect(more).not.toHaveAttribute('open', '');
  await more.locator('summary').click();
  await expect(more.locator('button')).toHaveCount(4);
  const bounds = await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.includes('Development board'));
    const root = heading?.closest('main') as HTMLElement;
    return {documentHeight: document.documentElement.scrollHeight, bottom: root.getBoundingClientRect().bottom};
  });
  expect(bounds.documentHeight, 'Development has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'Development root fits below the shell').toBeLessThanOrEqual(769);
  await more.locator('summary').click();
  await todo.evaluate(element => { element.scrollTop = 0; });
  await expect(page).toHaveScreenshot('development-board-one-screen-1366x768.png', {fullPage: false});
  await info.attach('development-board-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

test('T-629 News keeps filters and the newest fixture story on one screen at 1366x768 @visual', async ({page}, info) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
  await mockReadOnlyBackends(page);
  await page.goto('/news');
  const root = page.getByRole('heading', {name: 'Market news'}).locator('xpath=ancestor::main[1]');
  await expect(root).toBeVisible();
  await expect(root.getByLabel('Publication window')).toBeVisible();
  await expect(root.getByRole('region', {name: 'News feed'})).toBeVisible();
  await expect(root.getByRole('link', {name: 'Market update 1: NIFTY and rate context', exact: true})).toBeVisible();
  const bounds = await page.evaluate(() => {
    const heading = Array.from(document.querySelectorAll('h1')).find(item => item.textContent?.includes('Market news'));
    const root = heading?.closest('main') as HTMLElement;
    return {documentHeight: document.documentElement.scrollHeight, bottom: root.getBoundingClientRect().bottom,
      scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
  });
  expect(bounds.documentHeight, 'News has no page-level scroll').toBeLessThanOrEqual(769);
  expect(bounds.bottom, 'News root fits below the shell').toBeLessThanOrEqual(769);
  expect(bounds.scrollHeight, 'News root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
  await expect(page).toHaveScreenshot('market-news-one-screen-1366x768.png', {fullPage: false});
  await info.attach('market-news-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
});

for (const [width, height] of [[1366, 768], [1536, 730], [1673, 908]] as const) {
  test(`T-629 Session keeps readiness visible on one screen at ${width}x${height}${width === 1366 ? ' @visual' : ''}`, async ({page}, info) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date('2026-10-08T11:41:58+05:30'));
    await mockReadOnlyBackends(page);
    await page.goto('/session?session=v2');
    const root = page.locator('[data-session-v2]');
    await expect(root).toBeVisible();
    await expect(root.getByRole('heading', {name: 'Session and checks'})).toBeVisible();
    await expect(root.locator('[data-readiness]')).toBeVisible();
    const bounds = await page.evaluate(() => {
      const root = document.querySelector('[data-session-v2]') as HTMLElement;
      const box = root.getBoundingClientRect();
      return {documentHeight: document.documentElement.scrollHeight, viewportHeight: innerHeight,
        top: box.top, bottom: box.bottom, scrollHeight: root.scrollHeight, clientHeight: root.clientHeight};
    });
    expect(bounds.documentHeight, 'Session has no page-level scroll').toBeLessThanOrEqual(height + 1);
    expect(bounds.top).toBeGreaterThanOrEqual(0);
    expect(bounds.bottom, 'Session root fits below the shell').toBeLessThanOrEqual(height + 1);
    expect(bounds.scrollHeight, 'Session root does not contain a hidden second page').toBeLessThanOrEqual(bounds.clientHeight + 2);
    if (width === 1366) {
      await expect(page).toHaveScreenshot('session-v2-one-screen-1366x768.png', {fullPage: false});
      await info.attach('session-v2-1366x768', {body: await page.screenshot(), contentType: 'image/png'});
    }
  });
}
