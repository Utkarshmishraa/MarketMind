import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

test('T-1868 explains an Options settings warning in plain words', async ({page}) => {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.clock.setFixedTime(new Date(F.NOW));
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-1868 fixture: endpoint not mocked'}, 503));
  });
  await mockInsightContext(page, {...F.CONTEXT_CONFIG, problems: ['fixture setting issue']});
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
  await page.goto('/market-insight');

  const screen = page.getByTestId('market-insight-screen');
  await expect(screen).toBeVisible({timeout: 30_000});
  const notice = screen.locator('.ui-state[data-kind="stale"]').filter({hasText: 'Some settings need attention'});
  await expect(notice).toBeVisible();
  await expect(notice).toContainText('(1 issue)');
  const reference = screen.locator('[data-card="ref"]');
  await expect(reference.getByText('Settings', {exact: true})).toBeVisible();
  await expect(reference).not.toContainText('CONFIG');
});
