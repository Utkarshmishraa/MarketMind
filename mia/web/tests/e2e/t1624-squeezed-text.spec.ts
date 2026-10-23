import {test, expect, type Page} from './support/test';
import {NOW, OPEN_A, OPEN_B, POSITIONS, mockTrades} from './support/trades-fixtures';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';

// T-1624 (live sweep 23 Oct, left from T-1562): words cut to nothing. The selected trade's name in the Trades head read
// "BANK…" while "Open now · NRML · expiry", the long "Why am I seeing this?" pill and "<UNDERLYING> chart (F)" kept their
// width; the right rail's data slot (about 60 px at 1366) read "Data: st…" for "Data: stream down". Now the trade's name
// gives way last (where it is shrinks first; "Why?" and "Chart (F)" are short, their full words are the tooltip and the
// button's name) and the rail's data word fits its slot ("No feed"; a non-Kite source by its name). SIMULATED Tracker,
// shell and Dashboard reads, fixed clock. Fails on the old code: the name is drawn at about 134 px at 1366 (needs 260+)
// while "Open now" still shows, and the data slot's text is wider than the slot.
// Also verifies the Dashboard heatmap title at 851 px is whole (T-1562's card title rule).
const BANK = 'BANKNIFTY OCT 52000 CE';
// the selected (only open) trade: one with no stop ("NO STOP" chip) and one with a stop ("OPEN · STOP SET", the longer chip)
const positionsOf = (base: typeof OPEN_A) => ({...POSITIONS,
  items: [{...base, display_name: BANK, tradingsymbol: 'BANKNIFTY26OCT52000CE', underlying: 'BANKNIFTY'}, ...POSITIONS.items.slice(2)]});

const fit = (page: Page, sel: string) => page.locator(sel).first().evaluate(el => ({text: (el.textContent || '').trim(),
  width: Math.round(el.getBoundingClientRect().width), need: el.scrollWidth, client: el.clientWidth}));

for (const [w, h] of [[1366, 768], [1280, 720]] as const) {
  for (const [what, base] of [['no stop', OPEN_B], ['stop set', OPEN_A]] as const) test(`T-1624 Trades head at ${w}px (${what}): the trade's name is whole, the short words keep their full names`, async ({page}) => {
    await mockTrades(page, {positions: positionsOf(base)});
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    const head = page.getByTestId('trade-head');
    await expect(head.locator('h2')).toHaveText(BANK, {timeout: 40_000});
    // exact (sub-pixel) widths: the name's text against the box that draws it; a box even 0.1 px short draws "…"
    const name = await head.locator('h2 button').evaluate(el => {
      const range = document.createRange(); range.selectNodeContents(el);
      return {text: el.textContent, need: range.getBoundingClientRect().width, box: el.getBoundingClientRect().width,
        h2: el.parentElement!.getBoundingClientRect().width};
    });
    expect(name.box, `"${name.text}" is drawn whole (box ${name.box} px, text ${name.need} px)`).toBeGreaterThanOrEqual(name.need);
    expect(name.h2, 'the heading is as wide as its name').toBeGreaterThanOrEqual(name.need);
    // the order of giving way: while "where it is" still shows, the state chip keeps its whole word
    const order = await head.evaluate(el => {
      const exact = (box: Element) => { const r = document.createRange(); r.selectNodeContents(box); return {box: box.getBoundingClientRect().width, need: r.getBoundingClientRect().width}; };
      const chip = el.querySelector(':scope > [data-tier]')!;
      return {where: (el.children[1] as HTMLElement).getBoundingClientRect().width, chip: exact(chip), word: chip.textContent};
    });
    if (order.where > 1) expect(order.chip.box, `chip "${order.word}" is whole while where-it-is shows (${order.where} px)`).toBeGreaterThanOrEqual(order.chip.need);
    // the full words are still there for the reader and for assistive tech
    await expect(head.getByRole('button', {name: 'Why am I seeing this?'})).toHaveText('Why?');
    await expect(head.locator('[data-chart-link="true"]')).toHaveText('Chart (F)');
    await expect(head.locator('[data-chart-link="true"]')).toHaveAttribute('title', /BANKNIFTY Live chart/);
    // nothing in the head runs past its right edge
    const over = await head.evaluate(el => [...el.children].some(c => c.getBoundingClientRect().right > el.getBoundingClientRect().right + 1));
    expect(over, 'every part of the head stays inside it').toBe(false);
  });

  test(`T-1624 rail at ${w}px: a stopped Kite stream reads "No feed", whole, with the full words in the tooltip`, async ({page}) => {
    await mockTrades(page);
    await page.route('**/api/shell/stream', r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({state: 'down', connected: false})}));
    await page.clock.setFixedTime(NOW);
    await page.setViewportSize({width: w, height: h});
    await page.goto('/personal-trades');
    const data = page.locator('[data-testid="market-status"] [data-chip="data"]');
    await expect(data).toHaveText('No feed', {timeout: 40_000});
    await expect(data).toHaveAttribute('title', /Kite stream down/);
    const slot = await fit(page, '[data-testid="market-status"] [data-chip="data"]');
    expect(slot.need, `"${slot.text}" fits its slot (${slot.client} px)`).toBeLessThanOrEqual(slot.client + 1);
  });
}

test('T-1624 Dashboard at 851 px: the heatmap card title is whole (T-1562 card title rule)', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width: 851, height: 900});
  await page.goto('/dashboard');
  const title = page.locator('[data-card="heat"] .ui-card-title');
  await expect(title).toContainText('heatmap', {timeout: 40_000});
  const t = await fit(page, '[data-card="heat"] .ui-card-title');
  expect(t.client, `"${t.text}" is drawn whole`).toBeGreaterThanOrEqual(t.need - 1);
});
