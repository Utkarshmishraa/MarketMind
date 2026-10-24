import {mkdir} from 'node:fs/promises';
import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1609 (left by T-1534's no-inner-scroll rule): on Options at 1366 the 'Change in open interest today' card cut its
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
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(atm)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: w, height: h});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

for (const [w, h] of SIZES) {
  for (const [label, atm, n] of [['three', F.ATM, 3], ['five', FIVE, 5]] as const) {
    test(`T-1609 Options ${w}x${h}: the change-in-OI card shows all ${label} strike rows whole`, async ({page}) => {
      await openOptions(page, atm, w, h);
      const card = page.locator('[data-card="change"]');
      await expect(card.locator('[data-viz="doi-mirror"] [data-strike]')).toHaveCount(n);
      const fit = await card.evaluate(c => {
        const body = c.querySelector('.ui-card-body')!.getBoundingClientRect();
        return [...c.querySelectorAll('[data-viz="doi-mirror"] [data-strike]')].map(r => {
          const b = r.getBoundingClientRect();
          const parts = [...r.children].map(x => x.getBoundingClientRect());
          return {strike: r.getAttribute('data-strike'), inside: b.top >= body.top - 0.5 && b.bottom <= body.bottom + 0.5,
            // the strike and both values are each one whole line (not squeezed under their text height)
            whole: parts.every(p => p.height >= 12), text: (r as HTMLElement).innerText.replace(/\s+/g, ' ').trim()};
        });
      });
      for (const r of fit) {
        expect(r.inside, `row ${r.strike} inside the card body (${w}x${h})`).toBe(true);
        expect(r.whole, `row ${r.strike} drawn at full height`).toBe(true);
        expect(r.text, `row ${r.strike}: CE value, strike, PE value`).toMatch(new RegExp(`^\\S+ ${r.strike} \\S+$`));
      }
      // the colour key is one whole line, inside the card
      const key = await card.locator('[data-viz="doi-mirror"] > :last-child').evaluate(k => {
        const b = k.getBoundingClientRect(), body = k.closest('.ui-card-body')!.getBoundingClientRect();
        return {oneLine: b.height <= 20, inside: b.bottom <= body.bottom + 0.5 && k.scrollWidth <= k.clientWidth + 1};
      });
      expect(key, 'ΔOI colour key').toEqual({oneLine: true, inside: true});
      // no inner scroll: the card body holds its content
      expect(await card.locator('.ui-card-body').evaluate(b => b.scrollHeight <= b.clientHeight + 1), 'card body does not overflow').toBe(true);
      await expect(card).not.toHaveAttribute('data-clipped', /.*/);
      await mkdir('test-results/t1609', {recursive: true});
      await card.screenshot({path: `test-results/t1609/change-${label}-${w}.png`});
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
    await mkdir('test-results/t1609', {recursive: true});
    await ladder.screenshot({path: `test-results/t1609/ladder-${w}.png`});
  });
}
