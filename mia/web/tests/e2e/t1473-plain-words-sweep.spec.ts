import {test, expect, type Page} from './support/test';
import * as P from '../../lib/ui-core/plain-words.js';
import {PAGES} from './support/sweep-pages';

// T-1473 (owner 23 Oct 21:00: "on UI we still have no understandable text, can we get them removed and put meaningful
// context instead"): every page and view at 1366x768 on SIMULATED data with a fixed clock, then every KPI drawer and every
// card drawer of it, must show no internal code in its visible text: no SCREAMING_CASE or snake_case word
// (NO_RECORDED_REPORTS, KITE_LIVE, time_facts, risk.yaml option_quality.min_option_oi ...), no UNCALIBRATED /
// UNVALIDATED, no "name match", "not measured" or "unversioned". The words come from lib/ui-core/plain-words.js; the raw
// code may stay in a title tooltip. Tickers, CE/PE, GTT, LTP, P&L, IST, SHADOW, OI, VIX and F&O have no underscore, so
// they pass. Fails on the old build (System › Jobs read NO_RECORDED_REPORTS, News "RELIANCE · name match", Options
// "score neutral · not measured", the shell "Version unversioned", ...). Live 24 Oct (387f5b60) the Dashboard read
// "Bias TREND_DOWN" and the System service cards "SIGNAL_ENGINE" / "BATCH_SCHEDULER": the sweep's mocks now carry those
// server values (support/sweep-pages.ts DASH_PLAN; ops-board-fixture cards without latency, as live), so any
// UPPER_SNAKE token on those pages fails here.
const FORBIDDEN = P.FORBIDDEN_SOURCE as string;

type Finding = {token: string; where: string; text: string};

/** Forbidden tokens in the visible text of the page (text nodes of rendered elements; CSS text-transform ignored). */
async function scan(page: Page, where: string, root = 'body'): Promise<Finding[]> {
  const rows = await page.evaluate(([src, sel]) => {
    const rx = new RegExp(src, 'g');
    const out: {token: string; text: string; el: string}[] = [];
    const walk = document.createTreeWalker(document.querySelector(sel) || document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const text = n.textContent || '';
      if (!text.trim()) continue;
      const el = n.parentElement;
      if (!el || el.closest('script,style,noscript,template')) continue;
      if (el.getClientRects().length === 0) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') continue;
      for (const m of text.matchAll(rx)) out.push({token: m[0], text: text.trim().slice(0, 140), el: `${el.tagName.toLowerCase()}.${String(el.className).slice(0, 40)}`});
    }
    return out;
  }, [FORBIDDEN, root] as const);
  return rows.map(r => ({token: r.token, where: `${where} <${r.el}>`, text: r.text}));
}

/** The page, then each visible KPI and each card title drawer one by one (opened, scanned, closed with Esc). */
async function sweep(page: Page, label: string): Promise<Finding[]> {
  const found = await scan(page, label);
  const targets = [
    ...(await page.locator('.ui-kpi:not([data-kpi-hidden])').all()).map((l, i) => ({l, name: `KPI ${i + 1}`})),
    ...(await page.locator('.ui-card-title').all()).map((l, i) => ({l, name: `card ${i + 1}`})),
  ];
  for (const t of targets) {
    if (!(await t.l.isVisible())) continue;
    await t.l.click({timeout: 5000}).catch(() => undefined);
    const drawer = page.locator('.ui-drawer[data-open="true"]');
    if (await drawer.count()) {
      await expect(drawer).toBeVisible();
      found.push(...(await scan(page, `${label} › ${t.name} drawer`, '.ui-drawer[data-open="true"]')));
      await page.keyboard.press('Escape');
      await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
    }
  }
  return found;
}

async function settle(page: Page) {
  await expect(page.locator('[data-shell="app"]')).toBeAttached({timeout: 40_000});
  await page.waitForLoadState('networkidle');
  const kpis = page.locator('.ui-kpis');
  if (await kpis.count()) await expect(kpis.first()).toHaveAttribute('data-kpi-ready', 'true', {timeout: 40_000});
}

const report = (rows: Finding[]) => [...new Map(rows.map(r => [`${r.token}|${r.text}`, `${r.token}  @ ${r.where}: "${r.text}"`])).values()];

async function at(page: Page, when: Date | string | number) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(when));
}

for (const p of PAGES) {
  test(`T-1473 ${p.name} at 1366x768: no internal code in the visible text, page and drawers`, async ({page}) => {
    test.setTimeout(120_000);
    await at(page, p.when);
    await p.mock(page);
    await page.goto(p.path);
    await settle(page);
    expect(report(await sweep(page, p.name)), `${p.name}: internal codes on screen`).toEqual([]);
  });
}

test('T-1473 the shared map: a code reads in words and keeps the raw code for the tooltip', () => {
  expect(P.plain('NO_RECORDED_REPORTS')).toEqual({text: 'no report yet', title: 'NO_RECORDED_REPORTS'});
  expect(P.plainText('enforcement unknown risk.yaml option_quality.min_option_oi')).toBe('enforcement unknown risk settings: minimum option OI');
  expect(P.plainText('Pinned NIFTY')).toBe('Pinned NIFTY');
  expect(P.internalTokens('NIFTY 25200 CE · GTT · LTP · P&L · IST · SHADOW · OI · VIX · F&O')).toEqual([]);
  expect(P.internalTokens('WORKER_RUNNING · time_facts · UNCALIBRATED')).toEqual(['WORKER_RUNNING', 'time_facts', 'UNCALIBRATED']);
  // live 24 Oct: the regime code and the service names the System cards fell back to
  expect(['TREND_DOWN', 'SIGNAL_ENGINE', 'BATCH_SCHEDULER'].map(P.plainText)).toEqual(['trend down', 'live signal recorder', 'nightly job scheduler']);
});
