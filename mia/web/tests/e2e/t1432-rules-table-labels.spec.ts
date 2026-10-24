import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1432: the Options "Rules · Reference" table broke the band label in the middle of a word ("NEUTRA / L") at 1366 and
// 1920. Root cause: the table's cells carried `overflow-wrap: anywhere` on four equal columns, so any label wider than its
// column was cut at a letter. Now every label is one line box: it fits or ends in an ellipsis with the full text in the
// cell's title; a word is never split. The table sits in the card's drawer (the card shows the answer's facts, T-1432 card fit).
// SIMULATED Insight payloads, fixed clock; fails on the old CSS (a label wider than its column wrapped to two line boxes).
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function mockOptions(page: Page) {
  await mockShell(page, {});
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
}

for (const [w, h] of [[1366, 768], [1920, 1080]] as const) {
  test(`T-1432 Rules · Reference labels are one line, never cut mid-word, at ${w}x${h}`, async ({page}) => {
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockOptions(page);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/market-insight');
    await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
    // moved fact: the table is not in the card any more, it is in the card's drawer
    await expect(page.locator('[data-card="ref"] table[data-viz="rules"]')).toHaveCount(0);
    await page.locator('[data-card="ref"] .ui-card-title').click();
    const table = page.locator('.ui-drawer[data-open="true"] table[data-viz="rules"]');
    await expect(table).toBeVisible();
    const result = await table.evaluate(t => {
      const drawer = t.closest('.ui-drawer')!.getBoundingClientRect();
      const rows = [...t.querySelectorAll('tbody tr')];
      const cells = rows.flatMap(r => [...r.querySelectorAll('td')]);
      const lineBoxes = (el: Element) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return new Set([...range.getClientRects()].filter(r => r.width > 0).map(r => Math.round(r.top))).size;
      };
      return {
        rows: rows.length,
        multiLine: cells.filter(c => lineBoxes(c) > 1).map(c => c.textContent),
        // a band label that is one word and fits must show whole (NEUTRAL), not an ellipsis
        neutral: cells.filter(c => c.textContent === 'NEUTRAL').map(c => c.scrollWidth <= c.clientWidth),
        outside: Math.round(t.getBoundingClientRect().right - drawer.right),
        titled: cells.filter(c => c.scrollWidth > c.clientWidth && !c.getAttribute('title')).map(c => c.textContent),
      };
    });
    expect(result.rows).toBeGreaterThan(0);
    expect(result.multiLine, 'labels wrapped onto a second line box').toEqual([]);
    expect(result.neutral.every(Boolean), 'NEUTRAL shows whole').toBe(true);
    expect(result.outside, 'the table stays inside its drawer').toBeLessThanOrEqual(0);
    expect(result.titled, 'a shortened label carries its full text in the title').toEqual([]);
  });
}
