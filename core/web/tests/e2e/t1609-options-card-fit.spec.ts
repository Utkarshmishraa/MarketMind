import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1609 (left by T-1534's no-inner-scroll rule): on Options at 1366 the 'Change in open interest today' card (T-2507: 'Change in positions today') cut its
// third strike row (the ΔOI mirror rows sat below the card body, which hides overflow), and on the OI ladder the dashed
// spot line's 'spot' label covered the CE OI value of the row it crossed. SIMULATED Insight payloads, fixed clock, the
// owner's screen sizes. FUNCTIONAL: every ATM ±2 strike row of the change card (three in the fixture, five as live) is
// drawn whole inside its card, with its strike and both values. UX: the spot label never covers a ladder value or strike.
const SIZES = [[1366, 768], [1673, 908], [1920, 1080]] as const;
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const nifty = F.ATM.data[0];
// live shape: ATM ±2 = five strikes (the fixture has three)
const FIVE = {...F.ATM, data: [{...nifty, strikes_matrix: [...nifty.strikes_matrix,
  {...nifty.strikes_matrix[1], strike: 25100, step_tag: 'ATM+2'}, {...nifty.strikes_matrix[2], strike: 24900, step_tag: 'ATM-2'}]}, ...F.ATM.data.slice(1)]};

async function openOptions(page: Page, atm: unknown, w: number, h: number) {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-data/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-data/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-data/signals/atm-signals*', r => r.fulfill(json(atm)));
  await page.route('**/api/market-data/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-data/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-data/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: w, height: h});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

for (const [w, h] of SIZES) {
  for (const [label, atm] of [['three', F.ATM], ['five', FIVE]] as const) {
    // T-3218: the card's face is its one lead line (the strike rows are its drawer): the line is drawn whole in the body
    test(`T-1609 Options ${w}x${h}: the change-in-positions card's lead line fits its card (${label} strikes read)`, async ({page}) => {
      await openOptions(page, atm, w, h);
      const card = page.locator('[data-card="change"]');
      const lead = card.locator('[data-lead="change"]');
      await expect(lead).toBeVisible();
      const inside = await lead.evaluate(p => {
        const b = p.getBoundingClientRect(), body = p.closest('.ui-card-body')!.getBoundingClientRect();
        return b.top >= body.top - 0.5 && b.bottom <= body.bottom + 0.5 && p.scrollWidth <= p.clientWidth + 1;
      });
      expect(inside, `lead line inside the card body (${w}x${h})`).toBe(true);
      await expect(card.locator('[data-viz="doi-mirror"]')).toHaveCount(0);   // the raw rows are the drawer's
      // no inner scroll: the card body holds its content
      expect(await card.locator('.ui-card-body').evaluate(b => b.scrollHeight <= b.clientHeight + 1), 'card body does not overflow').toBe(true);
      await expect(card).not.toHaveAttribute('data-clipped', /.*/);
    });
  }

  test(`T-1609 Options ${w}x${h}: the ladder's spot label covers no OI value or strike`, async ({page}) => {
    await openOptions(page, F.ATM, w, h);
    const ladder = page.getByTestId('mi-ladder');
    await expect(ladder.locator('[data-spot-line] > span')).toHaveText('spot');
    const hits = await ladder.evaluate(l => {
      const tag = l.querySelector('[data-spot-line] > span')!.getBoundingClientRect();
      return [...l.querySelectorAll('[data-strike] em, [data-strike] > b')].filter(e => {
        const b = e.getBoundingClientRect();
        // the text's own box (an em spans its column; measure the glyphs)
        const range = document.createRange(); range.selectNodeContents(e);
        const t = range.getBoundingClientRect();
        const box = t.width ? t : b;
        return box.left < tag.right && box.right > tag.left && box.top < tag.bottom && box.bottom > tag.top;
      }).map(e => `${e.closest('[data-strike]')!.getAttribute('data-strike')}:${e.textContent}`);
    });
    expect(hits, 'values under the spot label').toEqual([]);
  });
}
