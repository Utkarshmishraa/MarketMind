import {test, expect, type Page} from './support/test';
import type {Locator} from '@playwright/test';
import {VISUAL, expectScreen, linuxOnly} from './support/visual';

const NOW = '2026-10-08T11:41:58+05:30';

async function mockTools(page: Page, active = true) {
  const state = {ticker: 0, ideas: 0, done: false};
  await page.clock.install({time: new Date(NOW)});
  await page.clock.pauseAt(new Date(Date.parse(NOW) + 1000));
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (new URL(route.request().url()).origin === 'http://127.0.0.1:8001' && p === '/') return route.fulfill({json: {
      server: 'healthy', orchestrator: 'healthy', tracker: 'healthy', insight: 'healthy', zerodha: 'connected',
    }});
    if (!p.startsWith('/api/') && !p.startsWith('/mia-backend/')) return route.continue();
    if (p === '/api/shell/context') return route.continue();
    if (p.endsWith('/system/links')) return route.fulfill({json: {observed_at: NOW, items: [
      {name: 'Research service', group: 'Market data', status: 'UP', ms: 18},
      {name: 'Nightly scheduler', group: 'Operations', status: 'UP', ms: 21},
    ]}});
    if (p.endsWith('/tickers/scan/run')) {state.ticker++; return route.fulfill({json: {started: true}});}
    if (p.endsWith('/ideas/scan')) {state.ideas++; return route.fulfill({json: {started: true}});}
    if (p.endsWith('/tickers/scan/status')) return route.fulfill({json: {
      running: state.ticker > 0 && !state.done, progressPct: state.done ? 100 : state.ticker ? 50 : 0,
      symbolsProcessed: state.done ? 50 : state.ticker ? 25 : 0, symbolsTotal: 50,
    }});
    if (p.endsWith('/ideas/top')) return route.fulfill({json: {as_of: NOW, test_mode: {active, enabled: true, label: 'SIMULATED replay'}}});
    if (p.endsWith('/health')) return route.fulfill({json: {
      server: 'healthy', orchestrator: 'healthy', tracker: 'healthy', insight: 'healthy', zerodha: 'connected',
    }});
    return route.fulfill({status: 503, json: {detail: 'SIMULATED: endpoint not used by this test'}});
  });
  return state;
}

// The card is whole once scrolled to: inside the viewport within half a pixel. The scroll range is whole pixels while card
// edges can sit on fractions (0.09 px left over at 1366 once System's board shows its error box), so ratio 1 alone
// cannot tell sub-pixel rounding from a clipped card.
async function expectWhole(card: Locator) {
  const box = (await card.boundingBox())!;
  const clip = await card.evaluate(el => {
    let p = el.parentElement;
    while (p && getComputedStyle(p).overflowY === 'visible') p = p.parentElement;
    const r = (p || document.documentElement).getBoundingClientRect();
    return {top: Math.max(0, r.top), bottom: Math.min(innerHeight, r.bottom)};
  });
  expect(box.y, 'card top visible').toBeGreaterThanOrEqual(clip.top - 0.5);
  expect(box.y + box.height, 'card bottom visible').toBeLessThanOrEqual(clip.bottom + 0.5);
}

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`System keeps research tools in vertical cards at ${width}`, async ({page}) => {
    await page.setViewportSize({width, height});
    const calls = await mockTools(page);
    await page.goto('/system');
    await page.locator('[data-system-section="jobs"] details > summary').filter({hasText: 'Research scans'}).click();   // T-1072: folded (less text)
    await expect(page.locator('[data-system-section="jobs"]'), 'T-1022: open without a click').toHaveAttribute('open', '');
    const research = page.getByTestId('session-research');
    const broken = await page.locator('[data-readiness] [class*="checkBody"] > b').evaluateAll(labels => labels.flatMap(label => {
      const text = label.firstChild!;
      return [...label.textContent!.matchAll(/\S+/g)].filter(match => {
        const range = document.createRange(); range.setStart(text, match.index!); range.setEnd(text, match.index! + match[0].length);
        return range.getClientRects().length !== 1;
      }).map(match => match[0]);
    }));
    expect(broken, 'readiness titles stay readable next to research cards').toEqual([]);

    await expect(research.getByRole('button', {name: 'Run research scan', exact: true})).toBeInViewport({ratio: 1});
    await expect(research.getByTestId('replay-mode')).toContainText('Test mode');
    await expect(research).toContainText('SIMULATED replay');
    const services = page.getByTestId('session-services');
    // T-1286: System now opens with the platform operations board, so the research card sits lower on a 768 px screen;
    // it must still be whole (not clipped by its card) once scrolled to.
    await services.scrollIntoViewIfNeeded();
    await expectWhole(services);
    await expect(services.getByText('MarketMind server', {exact: true})).toBeVisible();
    await expect(services.getByText('healthy', {exact: true})).toHaveCount(4);
    await expect(services).not.toContainText(/notifier|telegram/i);   // T-1183: the notifier row is retired
    for (const card of [research, services]) {
      await expect(card.getByTestId('card-freshness')).toContainText('read 0 s ago');
      await expect(card.getByLabel('About this card')).toHaveAttribute('title', /.+/);
    }
    const cards = await page.locator('[data-system-section]').evaluateAll(nodes => nodes.map(el =>
      el.getBoundingClientRect().width / el.closest('[data-system-page]')!.clientWidth));
    for (const ratio of cards) expect(ratio).toBeLessThanOrEqual(.68);
    await research.getByRole('button', {name: 'Run research scan', exact: true}).click();
    await expect(research.getByRole('progressbar', {name: 'Scan progress'})).toHaveAttribute('aria-valuenow', '50');
    await expect(research.getByRole('button', {name: /Scanning 25\/50/})).toBeDisabled();
    await services.scrollIntoViewIfNeeded();   // T-1286: the click scrolled to the research card; the services card stays whole
    await expectWhole(services);
    expect(calls.ticker).toBe(1); expect(calls.ideas).toBe(1);
    calls.done = true;
    // Stock scan reads share the existing 15 s cache; the second 10 s poll reads completion.
    await page.clock.runFor(20_000);
    await expect(research.getByRole('progressbar', {name: 'Scan progress'})).toHaveAttribute('aria-valuenow', '100');
    await expect(research.getByRole('button', {name: 'Run research scan', exact: true})).toBeEnabled();
  });
}

test('an enabled replay is not labelled active while its active flag is false', async ({page}) => {
  await mockTools(page, false);
  await page.goto('/system');
  await page.locator('[data-system-section="jobs"] details > summary').filter({hasText: 'Research scans'}).click();   // T-1072: folded (less text)
  await expect(page.locator('[data-system-section="jobs"]'), 'T-1022: open without a click').toHaveAttribute('open', '');
  await expect(page.getByTestId('session-research')).toBeVisible();
  await expect(page.getByTestId('replay-mode')).toHaveCount(0);
});

for (const query of ['?dash=v1', '']) {
  test(`retired dashboard selection ${query || 'remembered v1'} opens the current layout`, async ({page}) => {
    await mockTools(page);
    await page.addInitScript(() => localStorage.setItem('mia.dash', 'v1'));
    await page.goto(`/dashboard${query}`);
    await expect(page.locator('main[data-layout="one-screen"]')).toBeVisible();
    await expect(page.locator('a[href="?dash=v1"]')).toHaveCount(0);
    await expect(page.getByRole('button', {name: 'Run research scan', exact: true})).toHaveCount(0);
  });
}


for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`visual: Session research tools at ${width}x${height}`, VISUAL, async ({page}) => {
    linuxOnly();
    await page.setViewportSize({width, height});
    await mockTools(page);
    await page.goto('/system');
    await page.locator('[data-system-section="jobs"] details > summary').filter({hasText: 'Research scans'}).click();   // T-1072: folded (less text)
    await expect(page.locator('[data-system-section="jobs"]'), 'T-1022: open without a click').toHaveAttribute('open', '');
    const research = page.getByTestId('session-research');
    await expect(research.getByTestId('replay-mode')).toContainText('SIMULATED replay');
    await expect(page.getByTestId('session-services').getByText('healthy', {exact: true})).toHaveCount(4);
    await research.getByRole('button', {name: 'Run research scan', exact: true}).click();
    await expect(research.getByRole('progressbar', {name: 'Scan progress'})).toHaveAttribute('aria-valuenow', '50');
    await expectScreen(page, `session-research-tools-${width}x${height}`);
  });
}
