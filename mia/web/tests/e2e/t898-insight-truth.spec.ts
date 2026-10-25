import {test, expect, type Page} from './support/test';
import {mockInsightContext} from './support/config-context';
import {BASE_URL} from './support/env';
import * as F from '../market-insight-fixtures.js';

// T-898 Market Insight correctness (audit docs/reviews/2026-10/insight-audit-and-redesign-2026-10-17.md Part A), in a real
// browser on SIMULATED payloads (tests/market-insight-fixtures.js) with the clock fixed to 10:05 IST on a trading day.
// Every backend request is mocked here; anything unmocked fails closed (support/test.ts), so no live data is read.
// Fails on the old page: band / Q2 said "vs previous session" for same-day build-up counts (M18), Q4 read "BUY CE 25000"
// (M25b), Reference showed the iron condor with POP, target and stop (M25b), no cut-off said UNCALIBRATED (M4 / M25a),
// and the PE short build-up pill was painted bearish while the service reads it bullish (M20).
//   PLAYWRIGHT_BASE_URL=http://127.0.0.1:<port> npx playwright test t898-insight-truth
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const ADVICE = /\b(BUY|SELL)\b (CE|PE)/;
// one PE short build-up at ATM+1 (the fixture has a PE short covering there), to see its colour on screen
const ATM_PE_SB = {...F.ATM, data: [{...F.ATM.data[0], strikes_matrix: F.ATM.data[0].strikes_matrix.map((r: any) => r.strike === 25050
  ? {...r, put: {...r.put, buildup: 'SHORT_BUILDUP', reading: 'Consistent with put writing'}} : r)}, F.ATM.data[1]]};

async function mockInsight(page: Page, {stale = false}: {stale?: boolean} = {}) {
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    const base = new URL(BASE_URL);
    if (url.origin === base.origin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    if (route.request().method() !== 'GET') return route.abort();
    return route.fulfill(json({detail: 'T-898 fixture: endpoint not mocked'}, 503));
  });
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-insight/market/session*', route => route.fulfill(json(F.OPEN)));
  await page.route('**/api/market-insight/market/indices*', route => route.fulfill(json(F.INDICES)));
  await page.route('**/api/market-insight/fyers/status*', route => route.fulfill(json(F.PROVIDER)));
  await page.route('**/api/market-insight/oi/analytics/NIFTY*', route => route.fulfill(json(stale ? {...F.OI, source: 'KITE_STALE'} : F.OI)));
  await page.route('**/api/market-insight/signals/atm-signals*', route => route.fulfill(json(stale ? {...ATM_PE_SB, source: 'KITE_STALE'} : ATM_PE_SB)));
  await page.route('**/api/market-insight/signals/smart-money/NIFTY*', route => route.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-insight/signals/decision/NIFTY*', route => route.fulfill(json(F.DECISION)));
  await page.route('**/api/market-insight/market/option-chain/NIFTY*', route => route.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-insight/confluence/NIFTY*', route => route.fulfill(json(F.CONFLUENCE)));
}

const screenText = (page: Page) => page.getByTestId('market-insight-screen').innerText();
// T-1394 port (spec 6.4): the question rail is gone; every question is a card on the one screen. q2 = "Change in open
// interest today", q3 = "Liquidity and cost", q5 = "<index> today", ref = "Rules · Reference"; q1 (OI concentration) is
// the detail of "What this means" (its drawer). `ask` returns the question's view where it lives now.
const CARD: Record<string, string> = {q2: 'change', q3: 'liquidity', q5: 'move', ref: 'ref'};
const ask = async (page: Page, q: string) => {
  await page.keyboard.press('Escape');   // a drawer left open closes (it would cover the card titles)
  if (q === 'q1') {
    await page.locator('[data-card="means"] .ui-card-title').click();
    const drawer = page.locator('.ui-drawer[data-open="true"]');
    await expect(drawer.locator('[data-question="q1"]')).toBeVisible();
    return drawer.locator('[data-question="q1"]');
  }
  // card fit (23 Oct): a card shows the answer's facts; the whole view is the card's drawer (opened from the card title)
  await page.keyboard.press('Escape');
  await page.locator(`[data-card="${CARD[q]}"] .ui-card-title`).click();
  const view = page.locator(`.ui-drawer[data-open="true"] [data-question="${q}"]`);
  await expect(view).toBeVisible();
  return view;
};

for (const [width, height] of [[1366, 768], [1673, 908]] as const) {
  test(`T-898 Market Insight says what it compares and gives no advice at ${width}x${height}`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(new Date(F.NOW));
    await mockInsight(page);
    await page.goto('/market-insight');
    await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});

    // M18: the near-the-money card (was the band's build-up card) names the same-day window, never "previous session";
    // its window line is in the card's detail (title click opens the drawer)
    const band = page.locator('[data-card="atm"]');
    await expect(band).not.toContainText('previous session');
    await band.locator('.ui-card-title').click();
    await expect(page.locator('.ui-drawer[data-open="true"]')).toContainText('since 09:15 today');
    // "(not vs the previous session)" is the window's own disclaimer; a claim "vs (the) previous session" is the defect
    await expect(page.locator('.ui-drawer[data-open="true"]')).not.toContainText(/(?<!not )vs (the )?previous session/);
    await page.keyboard.press('Escape');

    // M18: Q2 card title, facts and window line read the same-day window (T-895: facts replace the answer sentence)
    const q2 = await ask(page, 'q2');
    await expect(q2.getByText('Build-up near the money · ATM ±2 · since 09:15 today')).toBeVisible();
    await expect(q2.locator('[data-testid="mi-facts"]')).toContainText('since 09:15 today');
    await expect(q2).toContainText('Δ since 09:15 today');
    expect(await q2.innerText()).not.toContain('vs previous session');
    // M6a / M7a: OI shows no writer
    expect(await q2.innerText()).not.toMatch(/[Ww]riter pressure|[Dd]ominant writer|[Dd]ominant side/);
    await expect(q2).toContainText('Share of open OI');
    await expect(q2).toContainText('calls 47.2 % · puts 52.8 %');
    // M20: on the PE leg a short build-up has the service's reading (bullish), on the CE leg bearish
    const sbPills = q2.locator('[title="Short buildup (backend class)"]');
    await expect(sbPills).toHaveCount(2);
    expect((await sbPills.evaluateAll(els => els.map(e => e.getAttribute('data-tone')))).sort()).toEqual(['bear', 'bull']);
    await expect(q2.locator('[data-cell="PE"][data-strike="25050"] [data-tone]')).toHaveAttribute('data-tone', 'bull');   // PE class
    await expect(q2.locator('[data-cell="CE"][data-strike="25050"] [data-tone]')).toHaveAttribute('data-tone', 'bear');   // CE class

    // M25b + M25a / M27 / M4: the rule readings (T-895: in Reference) read patterns, and the cut-offs sit beside UNCALIBRATED
    const q4 = await ask(page, 'ref');
    await expect(q4.locator('[data-viz="rules"] tr', {hasText: 'CE long build-up pattern'})).toHaveAttribute('title', /pattern: call-side confluence 72 \(not yet tested on past data\) · 25000 CE long build-up/);
    const cut = q4.getByTestId('mi-rule-cutoffs');
    await expect(cut).toBeVisible();
    await cut.locator('[data-info] > button').click();   // the cut-offs open from their ⓘ (T-895; the shared popover since 23 Oct)
    for (const part of ['Cut-offs not yet tested on past data', 'rule score ≥ 65', '≥ 55', 'HIGH ≥ 85', 'MEDIUM ≥ 70', 'direction ≥ 60 / ≤ 40', 'PCR votes ≥ 1.20 / ≤ 0.80']) {
      await expect(cut).toContainText(part);
    }
    await expect(q4.getByText('MEDIUM · not yet tested on past data')).toBeVisible();
    await expect(q4.locator('[data-direction]')).toHaveText('score leans bullish · not yet tested on past data');   // T-895: a small chip, never a large verdict
    await expect(cut).toContainText('Direction ≥ 60 / ≤ 40');
    await page.keyboard.press('Escape');   // the first Esc closes the ⓘ only (shared popover, 23 Oct) ...
    await expect(cut.locator('[data-popover-panel]:not([hidden])')).toHaveCount(0);
    await page.keyboard.press('Escape');   // ... the second closes the Reference drawer it sits in

    // the full matrix drawer: patterns, never BUY / SELL; the corridor PCR words carry UNCALIBRATED
    await page.locator('[data-card="atm"] [data-drawer-launcher="matrix"] button').click();   // the card's footer launcher
    const matrix = page.locator('[data-drawer="matrix"]');
    await expect(matrix).toBeVisible();
    await expect(matrix.getByText('CE long build-up pattern').first()).toBeVisible();
    await expect(matrix).toContainText('Balanced range (cut-offs ≥ 1.20 / ≤ 0.80, not yet tested on past data)');
    expect(await matrix.innerText()).not.toMatch(ADVICE);
    expect(await matrix.innerText()).not.toMatch(/T1:|SL:|Credit:|Tgt:/);
    await page.keyboard.press('Escape');
    await expect(matrix).toBeHidden();

    // Reference: open every fold; no iron condor, no POP / target / stop, no advice verbs
    const ref = await ask(page, 'ref');
    for (const summary of await ref.locator('details:not([data-info]) > summary').all()) await summary.click();   // the folds, not the ⓘ
    await expect(ref.getByText('No strategy suggestion is shown here. MarketMind\'s ideas are long options only.')).toBeVisible();
    const refText = await ref.innerText();
    expect(refText).not.toMatch(/T-895|T-898/);
    const referenceInfo = ref.locator('[data-mi-card="more"] [data-info] > button');
    await referenceInfo.click();
    const referenceInfoText = await ref.locator('[data-mi-card="more"] [data-info] [data-popover-panel]:not([hidden])').innerText();
    expect(referenceInfoText).not.toMatch(/T-895|T-898/);
    await expect(ref).toContainText('Flow agreement index 40 / 100: not a probability');   // T-895: the flow index moved here from the band
    expect(await ref.innerText()).not.toMatch(/iron condor|Model POP|Target 1|Stop loss|\b(Sell|Buy) \d/i);

    // M31: Q3 IV is a labelled model value with the rate note in its tooltip
    const q3 = await ask(page, 'q3');
    const iv = q3.locator('[data-mi-card="iv"] h3 span', {hasText: 'model IV (spot, no dividend)'});
    await expect(iv).toBeVisible();
    await expect(iv).toHaveAttribute('title', /NSE's option-chain IV uses a different rate and will differ/);
    await expect(page.locator('[data-mi-card="iv"] [data-fresh]')).toHaveText('◆ MODEL');

    // the whole visible page (every question is a card now) and the q1 detail: no BUY / SELL CE / PE rule text, no iron condor
    const t = await screenText(page);
    expect(t).not.toMatch(ADVICE);
    expect(t).not.toMatch(/iron condor/i);
    const q1 = await ask(page, 'q1');
    expect(await q1.innerText()).not.toMatch(ADVICE);
    expect(await q1.innerText()).not.toMatch(/iron condor/i);
  });
}

test('T-1780 stale Kite wording stays neutral on the Market Insight signal panel', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(F.NOW));
  await mockInsight(page, {stale: true});
  await page.goto('/market-insight');
  await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
  await page.locator('[data-card="atm"] [data-drawer-launcher="matrix"] button').click();
  const panel = page.locator('.ui-drawer[data-open="true"]');
  await expect(panel.getByRole('status')).toContainText('Not live: last quote is old');
  await expect(panel).not.toContainText(/ATM option quotes older than two minutes|T-1175/);
});
