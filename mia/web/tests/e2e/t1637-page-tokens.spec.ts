import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1637 (finishes T-1486): the Dashboard and Options pages take every colour from the ONE token file
// (mia/config/ui/tokens.json -> app/ui-tokens.css), not from a copy of its values in their own stylesheet. SIMULATED
// backends, fixed clock. The check changes a token on the page and expects the page to follow it, in both themes.
// Fails on the old pages: Dashboard.module.css and InsightScreen.module.css each held their own hex copy of the palette,
// so a card kept #151a21 / #ffffff and the text #cdd5df / #161b22 whatever the token file said.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const PROBE = {'--panel': 'rgb(1, 2, 3)', '--text': 'rgb(4, 5, 6)', '--okBg': 'rgb(7, 8, 9)'};

async function openDashboard(page: Page) {
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.route('**/api/news*', r => r.fulfill(json({fetchedAt: AT, items: []})));
  await page.goto('/dashboard');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  return page.locator('main[data-page="dashboard"]');
}

async function openOptions(page: Page) {
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  return page.getByTestId('market-insight-screen');
}

const PAGES = {Dashboard: openDashboard, Options: openOptions};

for (const [name, open] of Object.entries(PAGES)) {
  for (const theme of ['dark', 'light'] as const) {
    test(`T-1637 ${name} (${theme}): the page colours follow the token file`, async ({page}) => {
      await page.setViewportSize({width: 1366, height: 768});
      await page.clock.setFixedTime(new Date(AT));
      const root = await open(page);
      if (theme === 'light') await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; });
      await page.evaluate(probe => {
        const sel = document.documentElement.dataset.theme === 'light' ? ':root[data-theme="light"]' : ':root';
        const style = document.createElement('style');
        style.textContent = `${sel} { ${Object.entries(probe).map(([k, v]) => `${k}: ${v};`).join(' ')} }`;
        document.head.append(style);
      }, PROBE);
      const read = () => root.evaluate(el => {
        const cs = getComputedStyle(el);
        return {s1: cs.getPropertyValue('--s1').trim(), tx: cs.getPropertyValue('--tx').trim(),
          learnBg: cs.getPropertyValue('--learnBg').trim(), color: cs.color};
      });
      await expect.poll(read).toEqual({s1: PROBE['--panel'], tx: PROBE['--text'], learnBg: PROBE['--okBg'], color: PROBE['--text']});
    });
  }
}
