import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';
import {SHELL_HEALTH_PATH, shellHealth} from '../../lib/shell-health';

// T-2132 (T-2126 gap): decisions holds the one alert service, so it could not raise an alert about its own outage and
// every page stayed silent while it did not answer. The web front door's health read (GET /api/shell/health) answers the
// one "not answering" 503 naming the service; the shell then shows one line over the page. SIMULATED answers, fixed clock.
// Fails on the old shell: no decisions-down line existed.

const NOT_ANSWERING = {detail: 'The decisions service is not answering (it may be restarting). Retrying in 5 s.',
  status: 'UNAVAILABLE', service: 'decisions', retry_after_s: 5};

test('T-2132 decisions not answering: every page shows one plain line, and an answer never shows it', async ({page}) => {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  let down = true;
  await page.route(`**${SHELL_HEALTH_PATH}`, route => (down
    ? route.fulfill({status: 503, headers: {'Retry-After': '5'}, json: NOT_ANSWERING})
    : route.fulfill({json: shellHealth(BOARD_AI_ON)})));
  await page.goto('/system');
  const line = page.getByTestId('decisions-down');
  await expect(line).toBeVisible({timeout: 30_000});
  await expect(line).toContainText('The decisions service is not answering');
  await expect(line).toContainText('alerts');
  await expect(line).toHaveAttribute('role', 'status');

  down = false;
  await page.goto('/system');
  await expect(page.getByTestId('market-panel').locator('[data-chip="system"]')).toHaveAttribute('data-short', 'System DEGRADED', {timeout: 30_000});   // the fixture board's verdict
  await expect(line).toHaveCount(0);
});

test('T-2132 a bad answer from decisions (500) is not an outage: no decisions-down line', async ({page}) => {
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route(`**${SHELL_HEALTH_PATH}`, route => route.fulfill({status: 500, json: {detail: 'Operations board returned HTTP 500'}}));
  await page.goto('/system');
  await expect(page.getByTestId('market-panel').locator('[data-chip="system"]')).toHaveAttribute('data-short', /System (UNAVAILABLE|STALE)/, {timeout: 30_000});
  await expect(page.getByTestId('decisions-down')).toHaveCount(0);
});
