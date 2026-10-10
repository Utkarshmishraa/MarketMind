// T-452: bounded Chromium audit against the local smoke stack. It loads pages only; every observed request must be read-only.
// Run with node tests/e2e/cls-check.cjs. Override PLAYWRIGHT_BASE_URL / ORCH_URL for an isolated smoke stack.
const assert = require('node:assert/strict');
const path = require('node:path');
const PW = process.env.PLAYWRIGHT_MODULE
  || path.resolve(__dirname, '../../mia/athena/app/client/node_modules/@playwright/test');
const {chromium} = require(PW);

const BASE = (process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000').replace(/\/$/, '');
const ORCH = (process.env.ORCH_URL || 'http://127.0.0.1:8001').replace(/\/$/, '');
const PAGES = ['/dashboard?dash=v2', '/personal-trades?pt=v2', '/session?session=v2', '/batches'];
const WIDTHS = [{width: 1366, height: 768}, {width: 390, height: 844}];
const WAIT_MS = Number(process.env.T452_SETTLE_MS || 1800);

async function main() {
  const browser = await chromium.launch({headless: true});
  const failures = [];
  try {
    for (const route of PAGES) {
      for (const viewport of WIDTHS) {
        const page = await browser.newPage({viewport, timezoneId: 'Asia/Kolkata'});
        const writes = [];
        page.on('request', request => {
          if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) writes.push(`${request.method()} ${request.url()}`);
        });
        await page.addInitScript(() => {
          window.__t452Cls = 0;
          window.__t452Shifts = [];
          new PerformanceObserver(list => {
            for (const entry of list.getEntries()) if (!entry.hadRecentInput) {
              window.__t452Cls += entry.value;
              window.__t452Shifts.push({value: entry.value, sources: (entry.sources || []).map(source => ({
                element: source.node?.tagName + (source.node?.id ? `#${source.node.id}` : '') + (typeof source.node?.className === 'string' && source.node.className ? `.${source.node.className.trim().replace(/\s+/g, '.')}` : ''),
                text: source.node?.textContent?.trim().replace(/\s+/g, ' ').slice(0, 80),
              }))});
            }
          }).observe({type: 'layout-shift', buffered: true});
        });
        const response = await page.goto(`${BASE}${route}`, {waitUntil: 'domcontentloaded', timeout: 30000});
        assert.ok(response && response.status() < 400, `${route}: document returned ${response?.status()}`);
        await page.waitForTimeout(WAIT_MS);
        const metrics = await page.evaluate(() => ({
          cls: window.__t452Cls,
          viewportWidth: window.innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          largestShifts: window.__t452Shifts.sort((a, b) => b.value - a.value).slice(0, 3),
        }));
        const label = `${route} at ${viewport.width}x${viewport.height}`;
        console.log(`[T-452] ${label}: CLS ${metrics.cls.toFixed(3)}, width ${metrics.documentWidth}/${metrics.viewportWidth}; shifts ${JSON.stringify(metrics.largestShifts)}`);
        if (metrics.cls >= 0.1) failures.push(`${label}: CLS ${metrics.cls.toFixed(3)} is not below 0.1`);
        if (viewport.width === 390 && metrics.documentWidth > metrics.viewportWidth + 1) {
          failures.push(`${label}: horizontal overflow ${metrics.documentWidth - metrics.viewportWidth}px`);
        }
        if (writes.length) failures.push(`${label}: attempted non-read-only requests: ${writes.join(', ')}`);
        await page.close();
      }
    }

    const desk = await browser.newPage({viewport: {width: 390, height: 844}, timezoneId: 'Asia/Kolkata'});
    const deskWrites = [];
    desk.on('request', request => {
      if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) deskWrites.push(`${request.method()} ${request.url()}`);
    });
    await desk.addInitScript(() => {
      window.__t452Cls = 0;
      window.__t452Shifts = [];
      new PerformanceObserver(list => {
        for (const entry of list.getEntries()) if (!entry.hadRecentInput) {
          window.__t452Cls += entry.value;
          window.__t452Shifts.push({value: entry.value, sources: (entry.sources || []).map(source => ({
            element: source.node?.tagName + (source.node?.id ? `#${source.node.id}` : '') + (typeof source.node?.className === 'string' && source.node.className ? `.${source.node.className.trim().replace(/\s+/g, '.')}` : ''),
            text: source.node?.textContent?.trim().replace(/\s+/g, ' ').slice(0, 80),
          }))});
        }
      }).observe({type: 'layout-shift', buffered: true});
    });
    const response = await desk.goto(`${ORCH}/?desk=v2`, {waitUntil: 'domcontentloaded', timeout: 30000});
    assert.ok(response && response.status() < 400, `Orchestrator desk returned ${response?.status()}`);
    await desk.waitForTimeout(WAIT_MS);
    const metrics = await desk.evaluate(() => ({width: document.documentElement.scrollWidth, viewport: innerWidth, cls: window.__t452Cls,
      largestShifts: window.__t452Shifts.sort((a, b) => b.value - a.value).slice(0, 3)}));
    console.log(`[T-452] Orchestrator desk at 390x844: CLS ${metrics.cls.toFixed(3)}, width ${metrics.width}/${metrics.viewport}; shifts ${JSON.stringify(metrics.largestShifts)}`);
    if (metrics.width > metrics.viewport + 1) failures.push(`Orchestrator desk at 390x844: horizontal overflow ${metrics.width - metrics.viewport}px`);
    if (deskWrites.length) failures.push(`Orchestrator desk: attempted non-read-only requests: ${deskWrites.join(', ')}`);
    await desk.close();
  } finally {
    await browser.close();
  }
  assert.deepEqual(failures, [], failures.join('\n'));
  console.log('T-452 passed: CLS and phone-width checks are within limits.');
}

main().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
