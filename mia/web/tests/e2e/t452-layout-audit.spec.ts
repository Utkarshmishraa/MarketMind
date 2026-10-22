import {test, expect} from './support/test';
import {VISUAL, linuxOnly, shellSettled} from './support/visual';
import {BASE_URL} from './support/env';
import audit from '../../../../tests/e2e/cls-check.cjs';

// Legacy Session, Settings, and maintenance routes are redirects; audit their shared destination once.
const PAGE_ROUTES = audit.routes().filter(route => !['/audit', '/ledger-maintenance', '/session', '/settings', '/batches'].includes(route));
for (const route of PAGE_ROUTES) for (const viewport of audit.VIEWPORTS) {
  test(`layout audit ${route} at ${viewport.width}x${viewport.height}`, async ({page}, info) => {
    const result = await audit.audit(page, BASE_URL, route, viewport);
    await info.attach('layout-metrics', {body: JSON.stringify(result, null, 2), contentType: 'application/json'});
    console.log('[T-452] ' + JSON.stringify(result));
    if (route !== '/orchestrator') {
      expect(result.browserErrors, 'client page does not crash').toEqual([]);
      expect(result.writes, 'audit navigation is read-only').toEqual([]);
    }
    expect(result.metrics.cls, JSON.stringify(result.metrics.largestShifts)).toBeLessThan(.1);
    expect(result.metrics.total, 'original accumulated startup-shift budget').toBeLessThan(.1);
    expect(result.metrics.documentWidth, 'no horizontal page overflow').toBeLessThanOrEqual(viewport.width + 1);
    expect(result.metrics.small, 'visible text is at least 12px').toEqual([]);
  });
}


// The gate box is loaded, so the first paint can come before the whole document is parsed. A CPU-throttled phone load
// reproduces that every time: with auto grid rows the Backtest panes re-split when the Knowledge pane arrived (CLS 0.14).
test('layout audit /backtesting at 390x844 on a slow CPU (partly parsed first paint)', async ({page}) => {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Emulation.setCPUThrottlingRate', {rate: 8});
  const result = await audit.audit(page, BASE_URL, '/backtesting', {width: 390, height: 844});
  expect(result.metrics.cls, JSON.stringify(result.metrics.largestShifts)).toBeLessThan(.1);
});

test('visual: phone chart reserves status rows', VISUAL, async ({page}) => {
  linuxOnly();
  await audit.audit(page, BASE_URL, '/chart', {width: 390, height: 844});
  await expect(page.getByTestId('live-chart-last-price')).not.toHaveAttribute('data-stream-status', 'CONNECTING');
  await shellSettled(page);
  await expect(page).toHaveScreenshot('chart-phone-status.png', {mask: [page.getByTestId('marketmind-version')]});
});
