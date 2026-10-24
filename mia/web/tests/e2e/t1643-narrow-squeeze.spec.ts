import {test, expect, type Page} from './support/test';
import {NOW, mockTrades} from './support/trades-fixtures';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-1643 (from T-1624, live 24 Oct at 851 px): the 1366 layout counts squeezed a narrow window. The Dashboard drew three
// 169 px cards per row, so "Levels to watch" (109 of 97 px) and "Biggest moves · NIFTY 50" (179 of 97 px) were cut beside
// "more"; Trades drew its selected-trade cards 70 px wide beside a 400 px list (titles 27 px, one word per line); the
// rail's data slot was 61 px, so "Data 12 min" (74 px) was cut. Root cause: the columns followed the window's breakpoint
// only, never the grid's own width, and the rail's Kite slot was always sized for its longest word. Now the grid fits its
// columns to a minimum card width and the list column to 45 % of the content (lib/ui-core/ui.css, breakpoint.js fitCols),
// and the Kite slot is wide only for a long word. SIMULATED fixtures, fixed clock. Fails on the old code.
const W = 851, H = 900;

/** Every visible card on the page: its width and its title's drawn width against the width its words need. */
async function cards(page: Page) {
  return page.locator('.ui-grid > article.ui-card').evaluateAll(els => els.filter(el => (el as HTMLElement).offsetParent !== null).map(el => {
    const t = el.querySelector('.ui-card-title') as HTMLElement;
    return {id: (el as HTMLElement).dataset.card, width: Math.round(el.getBoundingClientRect().width),
      title: (t.textContent || '').trim(), drawn: t.clientWidth, need: t.scrollWidth};
  }));
}

function expectWhole(list: Awaited<ReturnType<typeof cards>>) {
  expect(list.length, 'cards are drawn').toBeGreaterThan(0);
  for (const c of list) {
    expect(c.drawn, `"${c.title}" is drawn whole (${c.drawn} of ${c.need} px)`).toBeGreaterThanOrEqual(c.need - 1);
    // UX: a card is wide enough to read a sentence (the old Trades cards were 70 px: one word per line)
    expect(c.width, `card ${c.id} is ${c.width} px wide`).toBeGreaterThanOrEqual(200);
  }
}

test(`T-1643 Dashboard at ${W} px: every card title is whole, no card squeezed`, async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/dashboard');
  await expect(page.locator('[data-card="n50"] .ui-card-title')).toHaveText('NIFTY 50 today', {timeout: 40_000});
  // FUNCTIONAL: two columns of readable cards in the page's order; what does not fit is listed in "More (n)" (one click)
  await expect(page.locator('.ui-grid')).toHaveAttribute('data-grid-cols', '2');
  await expect(page.locator('[data-card="plan"] .ui-card-title')).toHaveText('Levels to watch');
  const more = await page.locator('[data-card="more"] .ui-card-more-list').innerText();
  for (const title of ['Biggest moves · NIFTY 50', 'NIFTY 50 heatmap']) expect(more, `${title} is one click away`).toContain(title);
  // UX: every drawn title is whole ("Levels to watch" was 97 of 109 px beside "more")
  expectWhole(await cards(page));
});

test(`T-1643 Trades at ${W} px: the selected trade's cards are readable beside the list`, async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  await page.getByTestId('trade-row').first().click();
  await expect(page.locator('.ui-grid > article.ui-card').first()).toBeVisible();
  expectWhole(await cards(page));
  // the list stays usable in its narrower column: every name is whole (T-1479's rule), its longest word inside its
  // column, and never runs under the row's P&L figure
  const bad = await page.getByTestId('trade-row').evaluateAll(rows => rows.flatMap(row => {
    const name = row.querySelector('[data-quick-view="name"]') as HTMLElement;
    const num = name.nextElementSibling as HTMLElement;
    const range = document.createRange(); range.selectNodeContents(name);
    const text = [...range.getClientRects()].reduce((r, b) => Math.max(r, b.right), 0);
    const n = num.getBoundingClientRect(), wide = num.scrollWidth > num.clientWidth + 1;
    return text > n.left + 1 && n.width > 0 || wide ? [`${name.textContent}: text ends ${Math.round(text)}, P&L "${num.textContent}" at ${Math.round(n.left)}${wide ? ' (cut)' : ''}`] : [];
  }));
  expect(bad, 'list rows whose name runs under the P&L').toEqual([]);
});

test(`T-1643 rail at ${W} px: the data slot holds its longest word, the Kite slot its word`, async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/personal-trades');
  await expect(page.locator('[data-testid="market-status"] [data-chip="kite"]')).toHaveText('Kite OK', {timeout: 40_000});
  // the slot's widest words in its own font: "Data 59 min" beside a short Kite word (the live "Data 12 min" was cut)
  const fit = await page.locator('[data-testid="market-status"]').evaluate(row => {
    const width = (sel: string) => (row.querySelector(sel) as HTMLElement).clientWidth;
    const need = (text: string, sel: string) => {
      const s = document.createElement('span');
      s.textContent = text; s.className = (row.querySelector(sel) as HTMLElement).className;
      s.style.cssText = 'position:absolute;visibility:hidden;width:auto;white-space:nowrap';
      row.appendChild(s); const w = s.getBoundingClientRect().width; s.remove(); return w;
    };
    return {data: width('[data-chip="data"]'), kite: width('[data-chip="kite"]'),
      dataNeed: Math.max(...['Data 59 min', 'Data 59 s', 'Data 23 h', 'No feed', 'REPLAY'].map(t => need(t, '[data-chip="data"]'))),
      kiteNeed: Math.max(...['Kite OK', 'Kite STALE', 'Kite …', 'Kite —'].map(t => need(t, '[data-chip="kite"]')))};
  });
  expect(fit.data, `the data slot (${fit.data} px) holds "Data 59 min" (${fit.dataNeed.toFixed(1)} px)`).toBeGreaterThanOrEqual(Math.ceil(fit.dataNeed));
  expect(fit.kite, `the Kite slot (${fit.kite} px) holds its short words (${fit.kiteNeed.toFixed(1)} px)`).toBeGreaterThanOrEqual(Math.ceil(fit.kiteNeed));
});

test(`T-1643 rail at ${W} px: a long Kite word keeps its slot and the data slot still holds its word`, async ({page}) => {
  await mockTrades(page);
  await page.route('**/broker/kite/status', r => r.fulfill({status: 200, contentType: 'application/json',
    body: JSON.stringify({connected: false, hasCredentials: true, tokenExpired: true, tokenUnverified: false})}));
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: W, height: H});
  await page.goto('/personal-trades');
  const kite = page.locator('[data-testid="market-status"] [data-chip="kite"]');
  await expect(kite).toHaveText('Kite logged out', {timeout: 40_000});
  const fit = await page.locator('[data-testid="market-status"]').evaluate(row => {
    const box = (sel: string) => { const e = row.querySelector(sel) as HTMLElement; return {client: e.clientWidth, need: e.scrollWidth}; };
    const s = document.createElement('span');
    s.textContent = 'Data old'; s.className = (row.querySelector('[data-chip="data"]') as HTMLElement).className;
    s.style.cssText = 'position:absolute;visibility:hidden;width:auto;white-space:nowrap';
    row.appendChild(s); const old = s.getBoundingClientRect().width; s.remove();
    return {kite: box('[data-chip="kite"]'), data: box('[data-chip="data"]'), old};
  });
  expect(fit.kite.need, '"Kite logged out" is whole').toBeLessThanOrEqual(fit.kite.client + 1);
  expect(fit.data.need, 'the data word is whole').toBeLessThanOrEqual(fit.data.client + 1);
  expect(fit.data.client, '"Data old" fits the narrow data slot').toBeGreaterThanOrEqual(Math.ceil(fit.old));
});
