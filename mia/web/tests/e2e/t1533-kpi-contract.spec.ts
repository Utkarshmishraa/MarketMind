import {test, expect, type Page} from './support/test';
import {settle} from './support/visible-text';
import {PAGES} from './support/sweep-pages';

// T-1533 (dataviz review 23 Oct, sections 7 and 9): every KPI tile follows one contract. Old pages: labels cut with an
// ellipsis ('Stocks up / down…', 'NIFTY range toda…'), a latency read 'p95 3990.42 ms ... baseline (100.868 ms)', and at
// 1366 the 6th KPI folded away with no hint that it existed. Now: the full label shows (labels are short enough), the
// value is never cut, and a strip that folds KPIs says '+N' on the last visible tile (the folded ones are in its drawer).
// SIMULATED fixtures (support/sweep-pages.ts), fixed clock, at 1366x768 and 1673x908. Behaviour only: no pixels.
const SIZES = [[1366, 768], [1673, 908]] as const;
const STRIPS = PAGES.filter(p => ['Dashboard', 'Trades › Today', 'Holdings', 'System /system'].includes(p.name));

async function tiles(page: Page) {
  return page.locator('.ui-kpis').first().evaluate(strip => {
    const cut = (el: Element | null) => !!el && (el as HTMLElement).scrollWidth > (el as HTMLElement).clientWidth + 1;
    const all = Array.from(strip.querySelectorAll<HTMLElement>('.ui-kpi'));
    const shown = all.filter(k => k.dataset.kpiHidden !== 'true');
    return {
      count: all.length, visible: shown.length,
      cut: shown.flatMap(k => [k.querySelector('.ui-kpi-label'), k.querySelector('.ui-kpi-value')].filter(cut)
        .map(el => `${k.dataset.kpi}: "${(el as HTMLElement).textContent}"`)),
      more: shown.map(k => k.querySelector('[data-kpi-more]')?.textContent || '').filter(Boolean),
      moreOn: shown.filter(k => k.querySelector('[data-kpi-more]')).map(k => k.dataset.kpi),
      last: shown[shown.length - 1]?.dataset.kpi,
    };
  });
}

for (const [w, h] of SIZES) {
  for (const p of STRIPS) {
    test(`T-1533 ${p.name} at ${w}x${h}: full labels and values, a '+N' hint when KPIs fold`, async ({page}) => {
      test.setTimeout(90_000);
      await page.setViewportSize({width: w, height: h});
      await page.clock.setFixedTime(new Date(p.when));
      await p.mock(page);
      await page.goto(p.path);
      await settle(page);
      const t = await tiles(page);
      expect(t.count).toBeGreaterThan(0);
      expect(t.cut, 'KPI labels or values cut with an ellipsis').toEqual([]);
      const folded = t.count - t.visible;
      if (p.name === 'Dashboard' && w === 1366) expect(folded, 'the Dashboard has 6 KPIs and 1366 shows 5').toBeGreaterThan(0);
      if (folded > 0) {
        expect(t.moreOn).toEqual([t.last]);
        expect(t.more).toEqual([`+${folded}`]);
      } else {
        expect(t.more).toEqual([]);
      }
    });
  }
}

// old: the service cards printed 'Running' in the ok green; a status word reads in the text colour, its tone is the mark
test('T-1533 System service cards: the status word is in the text colour, the tone is the mark beside it', async ({page}) => {
  const sys = PAGES.find(p => p.name === 'System /system?view=services')!;   // T-2445: the service cards
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(sys.when));
  await sys.mock(page);
  await page.goto(sys.path);
  await settle(page);
  const leads = await page.locator('[data-testid^="system-card-"] > p:first-child').evaluateAll(els => {
    const probe = document.createElement('span');
    probe.style.color = 'var(--text)';
    els[0]?.parentElement?.appendChild(probe);
    const text = getComputedStyle(probe).color;
    probe.remove();
    return els.map(el => ({word: el.textContent, tone: el.getAttribute('data-tone'), same: getComputedStyle(el).color === text,
      mark: getComputedStyle(el, '::before').content !== 'none'}));
  });
  expect(leads.length).toBeGreaterThan(0);
  expect(leads.filter(l => !l.same || !l.mark)).toEqual([]);
});
