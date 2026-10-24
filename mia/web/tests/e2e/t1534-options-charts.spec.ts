import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {mockShell} from './support/shell-fixtures';
import * as F from '../market-insight-fixtures.js';

// T-1534 (dataviz review 23 Oct, section 3): the Options charts tell the truth. SIMULATED Insight payloads on the shell
// fixtures, fixed clock. Behaviour, not pixels. Fails on the old page:
// - IV smile: its scale came from the whole chain, so one deep-ITM 61.3 % quote flattened the 10-15 % smile into a line;
//   no y ticks, one x label.
// - Change in OI: a cut (negative) bar grew the same way as an added one; build-up was the glyph code "▼1 ◆2".
// - OI ladder: the legend said "■ largest" while the largest call strike sat outside the ±10 rows, so the hatched runner-up
//   looked like the largest; the value label was an absolutely placed overlay that could sit on the bar or be cut.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

const LEG = F.CHAIN.strikes[0];
// a smile 10-15 % over ATM ±10 plus one deep-ITM outlier outside it (24050, as 21650 was live) and one inside it (24600)
const CHAIN = {...F.CHAIN, strikes: Array.from({length: 33}, (_, i) => 24200 + i * 50).map(k => {
  const d = Math.abs(k - 25000) / 50;
  const iv = (base: number) => (k === 24050 ? 61.3 : k === 24600 ? 48 : base + d * 0.5);
  return {strikePrice: k, CE: {...LEG.CE, impliedVolatility: iv(10)}, PE: {...LEG.PE, impliedVolatility: iv(10.5)}};
}).concat([{strikePrice: 24050, CE: {...LEG.CE, impliedVolatility: 61.3}, PE: {...LEG.PE, impliedVolatility: 30}}]).sort((a, b) => a.strikePrice - b.strikePrice)};

// the largest call OI 25700 lies above the ±10 rows (24500-25500); 189 L at 25100 is the widest value label
const OI = {...F.OI, walls: {...F.OI.walls, resistance_strike: 25700, resistance_oi: 21000000, resistance_runner_up_strike: 25100},
  strike_comparison: F.OI.strike_comparison.map((r: {strike: number}) => (r.strike === 25100 ? {...r, ce_oi: 18900000} : r))};

// one put strike is cut (short covering, OI down) so the change-in-OI chart has a negative bar
const ATM = {...F.ATM, data: F.ATM.data.map((e: any, i: number) => (i ? e : {...e, strikes_matrix: e.strikes_matrix.map((r: any) => (r.strike === 25050
  ? {...r, put: {...r.put, oi_chg: -73000, oi_chg_formatted: '-0.73 L', buildup: 'SHORT_COVERING'}} : r))}))};

async function openOptions(page: Page, w = 1366, h = 768) {
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: w, height: h});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
}

test('T-1534 IV smile: scaled to the ATM ±10 smile, outliers on the edge, 3+ y ticks and 3 strike labels', async ({page}) => {
  await openOptions(page);
  await page.locator('[data-card="liquidity"] .ui-card-title').click();
  const smile = page.locator('.ui-drawer[data-open="true"] [data-question="q3"] [data-viz="iv-smile"]');
  await expect(smile).toBeVisible();
  const g = await smile.evaluate(el => {
    const plot = el.querySelector('[role="img"]')!.getBoundingClientRect();
    const dots = [...el.querySelectorAll<HTMLElement>('[data-side]:not([data-clip])')].map(d => d.getBoundingClientRect()).map(r => r.top + r.height / 2);
    return {h: plot.height, spread: Math.max(...dots) - Math.min(...dots), cols: el.querySelectorAll('[data-strike]').length,
      clipped: [...el.querySelectorAll<HTMLElement>('[data-clip]')].map(d => `${d.closest('[data-strike]')!.getAttribute('data-strike')}:${d.dataset.clip}`),
      yTicks: el.querySelectorAll('[data-tick]').length, xLabels: [...el.querySelectorAll('[class*="smileX"] > span')].map(s => s.textContent)};
  });
  expect(g.cols, 'ATM ±10 strikes drawn').toBe(21);
  expect(g.spread / g.h, 'the smile fills at least 60 % of the plot height').toBeGreaterThanOrEqual(0.6);
  expect(g.clipped, 'the in-window outlier sits on the top edge as a caret').toEqual(['24600:top', '24600:top']);
  expect(g.yTicks).toBeGreaterThanOrEqual(3);
  expect(g.xLabels).toEqual(['24500', '25000', '25500']);
  await expect(smile).toContainText('61.3% at 24050 not drawn');
  await expect(smile.locator('[data-strike="24600"]')).toHaveAttribute('title', /calls 48\.0%/);   // the value is in the hover
});

// the user's two screens: the card columns differ, so words and legends must stay whole at both
const SIZES = [[1366, 768], [1673, 908]] as const;

for (const [w, h] of SIZES) test(`T-1534 at ${w}x${h}: Change in OI, a cut bar points toward the strike, an added bar away; build-up in words`, async ({page}) => {
  await openOptions(page, w, h);
  const card = page.locator('[data-card="change"]');
  const bars = await card.locator('[data-viz="doi-mirror"]').evaluate(el => [...el.querySelectorAll<HTMLElement>('[data-strike]')].map(row => {
    const track = (side: string) => {
      const t = row.querySelector<HTMLElement>(`[data-side="${side}"]`)!, b = t.querySelector<HTMLElement>('[data-bar]');
      if (!b) return null;
      const tr = t.getBoundingClientRect(), br = b.getBoundingClientRect(), mid = tr.left + tr.width / 2;
      return {dir: b.dataset.dir, leftOfZero: br.right <= mid + 1, rightOfZero: br.left >= mid - 1};
    };
    return {strike: row.getAttribute('data-strike'), ce: track('CE'), pe: track('PE'), text: row.textContent};
  }));
  const row = (k: string) => bars.find(b => b.strike === k)!;
  // calls sit left of the strike: added grows left (away), cut grows right (toward it); puts the mirror image
  expect(row('25050').ce).toMatchObject({dir: 'added', leftOfZero: true});
  expect(row('25050').pe).toMatchObject({dir: 'cut', leftOfZero: true, rightOfZero: false});
  expect(row('25000').pe).toMatchObject({dir: 'added', rightOfZero: true});
  expect(row('25050').text).toContain('−0.73');
  // UX: build-up without a key
  await expect(card.locator('[data-addcut]').first()).toHaveText('3 adding');
  await expect(card.locator('[data-addcut]').nth(1)).toHaveText('1 adding, 1 cutting, 1 other');
  await expect(card).not.toContainText(/[▼◆◇△]\d/);
  const cut = await card.locator('[data-addcut]').evaluateAll(els => els.filter(e => e.getBoundingClientRect().right > e.closest('dd')!.getBoundingClientRect().right + 0.5).map(e => e.textContent));
  expect(cut, 'the build-up words are whole in the card').toEqual([]);
});

for (const [w, h] of SIZES) test(`T-1534 at ${w}x${h}: OI ladder, the legend names only drawn marks, an off-ladder largest strike is named at the edge, values never cut`, async ({page}) => {
  await openOptions(page, w, h);
  const ladder = page.getByTestId('mi-ladder');
  await expect(ladder.locator('[data-off-ladder="CE"]')).toHaveText('▲ Largest call OI 25700 · 210 L, above these rows');
  await expect(ladder.locator('[data-off-ladder="PE"]')).toHaveCount(0);   // the largest put 24900 is drawn
  await expect(ladder.locator('[data-largest="PE"]')).toHaveAttribute('data-strike', '24900');
  await expect(ladder.locator('[data-runner-up="CE"]')).toHaveAttribute('data-strike', '25100');
  // the legend's swatches are styled like the bars they name: outlined = largest, hatched = runner-up
  const style = await ladder.evaluate(el => {
    const css = (q: string) => { const n = el.querySelector(q); return n ? getComputedStyle(n) : null; };
    return {keyLargest: css('[class*="ladderKey"][data-largest]')?.boxShadow, barLargest: css('i[data-bar][data-largest]')?.boxShadow,
      keyRunner: css('[class*="ladderKey"][data-runner]')?.backgroundImage, barRunner: css('i[data-bar][data-runner]')?.backgroundImage};
  });
  expect(style.keyLargest).toBe(style.barLargest);
  expect(style.keyRunner).toBe(style.barRunner);
  expect(style.barLargest).not.toBe('none');
  // calls and puts are identities: their bars never wear the price-direction colours (up / down)
  const colours = await ladder.evaluate(el => {
    const probe = (v: string) => { const d = document.createElement('i'); d.style.color = `var(${v})`; el.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
    const bar = (side: string) => getComputedStyle(el.querySelector(`[data-side="${side}"] i[data-bar]`)!).backgroundColor;
    return {ce: bar('CE'), pe: bar('PE'), up: probe('--up'), down: probe('--down')};
  });
  expect([colours.up, colours.down]).not.toContain(colours.ce);
  expect([colours.up, colours.down]).not.toContain(colours.pe);
  expect(colours.ce).not.toBe(colours.pe);
  // every value label is whole and beside its bar (never on it)
  const labels = await ladder.evaluate(el => [...el.querySelectorAll<HTMLElement>('[data-bar]')].map(bar => {
    const track = bar.closest('[data-side]')!, em = track.querySelector('em')!;
    const b = bar.getBoundingClientRect(), e = em.getBoundingClientRect();
    return {text: em.textContent, cut: em.scrollWidth > em.clientWidth + 1, overlaps: e.left < b.right - 1 && e.right > b.left + 1};
  }));
  expect(labels.find(l => l.text === '189'), 'the 189 L value is whole').toBeTruthy();
  expect(labels.filter(l => l.cut || l.overlaps)).toEqual([]);
  // the edge line costs no rows: the lowest strike and the legend still sit inside the card
  const fit = await page.locator('[data-card="ladder"]').evaluate(card => {
    const box = card.getBoundingClientRect(), legend = card.querySelector('[class*="ladderLegend"]')!.getBoundingClientRect();
    const last = card.querySelector('[data-strike="24500"]')!.getBoundingClientRect();
    const keys = [...card.querySelectorAll('[class*="ladderLegend"] > span')].filter(k => k.getBoundingClientRect().right > legend.right + 0.5).map(k => k.textContent);
    return {legend: legend.bottom <= box.bottom + 0.5, last: last.bottom <= box.bottom + 0.5, cutKeys: keys};
  });
  expect(fit).toEqual({legend: true, last: true, cutKeys: []});
});
