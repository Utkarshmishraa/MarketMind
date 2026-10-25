import {test, expect} from './support/test';
import {PAGES} from './support/sweep-pages';

const checks = PAGES.find(page => page.path === '/system?view=checks')!;

test('System checks glossary keeps its sources in plain words', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(checks.when));
  await checks.mock(page);
  await page.goto(checks.path);
  await page.getByRole('button', {name: 'Glossary', exact: true}).click();

  const glossary = page.getByRole('region', {name: 'Glossary'}).getByRole('table');
  await expect(glossary).toBeVisible();
  await expect(glossary).toContainText('The Kite check uses a live call made by the MarketMind server, not just the stored token.');
  await expect(glossary).toContainText('Kite account risk read · section 4.1');
  await expect(glossary).not.toContainText(/T-\d+|UNVERIFIED|SHADOW|FAIL\b|risk\.yaml|market_events\.yaml|market_calendar\.json/);
});
