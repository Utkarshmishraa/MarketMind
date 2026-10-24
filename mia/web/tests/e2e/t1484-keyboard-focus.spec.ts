import {test, expect, type Page} from './support/test';
import {AT, MONITOR, PREMARKET_PLAN, mockBackends} from './support/dashboard-fixtures';
import {NOW, mockTrades} from './support/trades-fixtures';
import {mockShell} from './support/shell-fixtures';
import {mockInsightContext} from './support/config-context';
import * as F from '../market-insight-fixtures.js';

// T-1484 (design review 23 Oct #12/#13, WCAG 2.4.3 / 2.4.7): every card took two tab stops under the same name (its title,
// then its body), the alert rail (the most urgent area) came last in tab order with no way to jump there, and some
// controls showed no focus ring. Now a card is one tab stop (a list card's body only while it scrolls), "Skip to alerts"
// moves focus into the rail, and every focused control draws a ring that no clipping box hides.
// SIMULATED fixtures, fixed clocks, behaviour only (tab order, focus, geometry). Fails on the old code.

type Stop = {card: string | null; name: string; ring: boolean; clipped: string | null; tag: string; status: boolean};

/** Tab through the page and describe each focused element: its card, its name, whether it draws a ring and whether a
 *  clipping ancestor hides that ring. */
async function tabStops(page: Page, n: number): Promise<Stop[]> {
  const out: Stop[] = [];
  for (let i = 0; i < n; i++) {
    await page.keyboard.press('Tab');
    out.push(await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return {card: null, name: '', ring: true, clipped: null, tag: 'body', status: false};
      const cs = getComputedStyle(el);
      const w = parseFloat(cs.outlineWidth) || 0, off = parseFloat(cs.outlineOffset) || 0;
      const ring = (cs.outlineStyle !== 'none' && w > 0) || (cs.boxShadow !== 'none' && cs.boxShadow !== '');
      const r = el.getBoundingClientRect(), grow = Math.max(0, w + off) - 0.5;
      let clipped: string | null = null;
      for (let a = el.parentElement; a && a !== document.body && cs.outlineStyle !== 'none'; a = a.parentElement) {
        const s = getComputedStyle(a);
        if (!/(hidden|clip|auto|scroll)/.test(s.overflowX + s.overflowY)) continue;
        const b = a.getBoundingClientRect();
        if (r.left - grow < b.left - 0.5 || r.right + grow > b.right + 0.5 || r.top - grow < b.top - 0.5 || r.bottom + grow > b.bottom + 0.5) {
          clipped = `${a.className || a.tagName} (ring ${w}px at ${off}px; box ${Math.round(r.left)},${Math.round(r.top)}-${Math.round(r.right)},${Math.round(r.bottom)} in ${Math.round(b.left)},${Math.round(b.top)}-${Math.round(b.right)},${Math.round(b.bottom)})`; break;
        }
      }
      const name = (el.getAttribute('aria-label') || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 50);
      return {card: el.closest('article.ui-card')?.getAttribute('data-card') || null, name, ring, clipped, tag: el.tagName,
        status: !!el.closest('[data-testid="pt-status"]')};
    }));
  }
  return out;
}

test('T-1484 Dashboard: one tab stop per card name, rings drawn and not clipped, Skip to alerts reaches the rail', async ({page}) => {
  await page.clock.setFixedTime(new Date(AT));
  await mockBackends(page, MONITOR, PREMARKET_PLAN, AT);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/dashboard');
  await expect(page.locator('[data-card="n50"] .ui-card-title')).toBeVisible({timeout: 40_000});
  // skip links first: content, then alerts
  await page.keyboard.press('Tab');
  await expect(page.locator(':focus')).toHaveText('Skip to content');
  await page.keyboard.press('Tab');
  await expect(page.locator(':focus')).toHaveText('Skip to alerts');
  await page.keyboard.press('Enter');
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest('[aria-label="Alerts"]'))).toBe(true);
  await page.keyboard.press('Tab');   // the next stop is inside the rail, not back at the first card
  expect(await page.evaluate(() => !!document.activeElement?.closest('[data-testid="shell-rail"]'))).toBe(true);

  await page.goto('/dashboard');
  await expect(page.locator('[data-card="n50"] .ui-card-title')).toBeVisible({timeout: 40_000});
  const stops = await tabStops(page, 45);
  const twice = Object.entries(stops.filter(s => s.card).reduce<Record<string, number>>((m, s) => { const k = `${s.card}|${s.name}`; m[k] = (m[k] || 0) + 1; return m; }, {}))
    .filter(([, n]) => n > 1).map(([k]) => k);
  expect(twice, 'a card name reached twice by Tab (title, then body)').toEqual([]);
  expect(stops.filter(s => !s.ring).map(s => `${s.tag} "${s.name}"`), 'focused controls with no ring').toEqual([]);
  expect(stops.filter(s => s.clipped).map(s => `"${s.name}" ring hidden by ${s.clipped}`), 'focus rings hidden by a clipping box').toEqual([]);
});

test('T-1484 Trades: rings drawn and not clipped on the KPI strip, list and cards', async ({page}) => {
  await mockTrades(page);
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const stops = await tabStops(page, 40);
  expect(stops.filter(s => !s.ring).map(s => `${s.tag} "${s.name}"`), 'focused controls with no ring').toEqual([]);
  expect(stops.filter(s => s.clipped).map(s => `"${s.name}" ring hidden by ${s.clipped}`), 'focus rings hidden by a clipping box').toEqual([]);
  expect(stops.some(s => s.status), 'the status line was reached').toBe(true);
  // T-1816: the list's status lines (Sync now, the red chips, the status pills) keep their own 22 px height in comfort
  // density: globals.css gave every button min-height 36 px, so they stuck out of the list's top
  expect(await page.evaluate(() => document.documentElement.dataset.density)).toBe('comfort');
  const out = await page.locator('[data-testid="pt-status"] button').evaluateAll(els => els.map(el => {
    const line = (el.parentElement as HTMLElement).getBoundingClientRect(), r = el.getBoundingClientRect();
    return {name: (el.textContent || '').trim(), h: Math.round(r.height), fits: r.top >= line.top - 0.5 && r.bottom <= line.bottom + 0.5};
  }));
  expect(out.length).toBeGreaterThan(1);
  expect(out.filter(b => !b.fits || b.h > 22), 'status-line buttons taller than their line').toEqual([]);
});

test('T-1484 Options: the toggles and cards draw a ring no clipping box hides', async ({page}) => {
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.clock.install({time: new Date(F.NOW)});
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-insight/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/market-insight');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 40_000});
  const stops = await tabStops(page, 50);
  expect(stops.filter(s => !s.ring).map(s => `${s.tag} "${s.name}"`), 'focused controls with no ring').toEqual([]);
  expect(stops.filter(s => s.clipped).map(s => `"${s.name}" ring hidden by ${s.clipped}`), 'focus rings hidden by a clipping box').toEqual([]);
});
