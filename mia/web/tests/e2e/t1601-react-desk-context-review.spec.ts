import {test, expect, type Page} from './support/test';
// T-1645: the old Desk's words for the same fixture, clock and answers, captured from the old Desk page before it was
// deleted (24 Oct 2026): the Market context card per row, the NIFTY bias popover and every Review section's facts
import OLD from '../fixtures/t1645-old-desk-context-review.json';
import {type DeskFixture, T0, caseCard, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1601 part A: the React Desk (/orchestrator; ?desk=new until T-1645) gets the old Desk's (1) Market context (Insight) case card,
// (2) NIFTY side drawer (the bias with the rule's contract and checks, today's NIFTY plan and the last sessions) and
// (3) the Review sections the React Review lacked (Today's summary, Results by day, Why no alert, Alert flaws & tuning,
// Alert history, Watching, Paper ideas, Scanner, Diagnostics' signal engine, Where things moved). Both Desks run on the
// SAME SIMULATED fixture (tests/e2e/desk-fixture.cjs) with the same fixed clock (11:30 IST) and the same answers for
// the reads below; the words and figures are compared with the old Desk's (captured, T-1645), then the React Desk's own behaviour.
// Fails on the old app: the React Desk had no Market context card, its NIFTY drawer had no bias or plan, and its Review
// listed these sections as "Not in the new Desk yet".

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});

const iso = (minAgo: number) => new Date(T0 - minAgo * 60000).toISOString();
// GET /market-context (context-panel.js shape), SIMULATED
const CONTEXT = {available: true, symbol: 'NIFTY', spot: 25184.3, spot_change_pct: 0.42, previous_close: 25079, source: 'Insight (SIMULATED)', as_of: iso(1), age_seconds: 60,
  expiry: '2026-10-13', stale: false, atr: 42.5, atr_timeframe: '5m',
  pcr: {value: 0.92, band: 'NEUTRAL', bias: 'NEUTRAL', bullish_above: 1.2, bearish_below: 0.8}, pcr_atm5: 0.88,
  walls: {support: {strike: 25000, distance_pct: -0.73, distance_atr: -4.3, oi: 1200000}, resistance: {strike: 25300, distance_pct: 0.46, distance_atr: 2.7, oi: 980000}},
  max_pain: {strike: 25100, distance_pct: -0.33, source: 'SIMULATED chain'}, writer_pressure: {dominant: 'PUT_WRITERS', bias: 'BULLISH', call_pct: 41, put_pct: 59},
  position_hint: {status: 'ALIGNED', action: 'BUY', side: 'CE', strike: 25150, direction: 'BULLISH', reasons: ['SIMULATED: put writers support the market'], note: 'information only'}};
// GET /desk/watch (desk_watch_router.py shape), one fixed answer (the fixture's own changes its premium age per read)
const WATCH = {as_of: iso(0), information_only: true, entry_alerts: false,
  bias: {state: 'OK', side: 'CALLS', text: 'NIFTY bias: calls side since 10:05', why: 'Context, not a signal: the staged ideas are the alert source', pending_text: 'watching for no clear side: 1/3 bars',
    constants: {confirm_bars: 3, band_atr: 1, bar_minutes: 5, status: 'UNCALIBRATED'}},
  rule_contract: {available: true, label: 'Rule-based (UNPROVEN), not advice (SIMULATED)', text: "Rule's contract: SIMULATED NIFTY 13 OCT 25100 CE (weekly)", lot_size: 75, premium: {ltp: 118, age_seconds: 3},
    truth: {verified: true, checks: [{name: 'CONTRACT_LISTED', status: 'PASS', detail: 'listed (SIMULATED)'}, {name: 'QUOTE_FRESH', status: 'PASS', detail: '3 s old (SIMULATED)'}]},
    risk: {available: true, lot_size: 75, risk_per_lot: 2100, stop: 90, r: 0.35},
    insight: {label: 'Kite-derived (not independent)', items: [{name: 'PCR', status: 'DISAGREES', value: 'PCR 0.67 call-heavy', why: 'disagrees with calls side'}]}}};
const QUIET = {session: '2026-10-16', state: 'OK', as_of: iso(5), basis: 'SIMULATED basis',
  families: [{family: 'PULLBACK', ideas: 4, alerted: 1, held: 3, gate: {verdict: 'HOLD', code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', mode: 'enforce_negative'}, verdict: 'held by the backtest (SIMULATED)'},
    {family: 'ORB', ideas: 2, alerted: 2, held: 0, gate_text: 'pass (SIMULATED)', verdict: 'alerted'}]};
const few = (n: number) => ({status: 'INSUFFICIENT_SAMPLE', n, min_n: 30, hits: 0, stops: n, expired: 0, hit_rate: null, hit_rate_ci: null, ci_level: 0.95, net_rupees_1_lot: null});
const BOARD = {status: 'OK', label: 'PAPER / SIMULATED', sessions: ['2026-10-21', '2026-10-22'], chains: 5, multiple_comparisons: 'intervals are not adjusted for multiple comparisons (SIMULATED)',
  note: 'PAPER / SIMULATED outcomes', candidates: {note: 'phase 2: not built yet (SIMULATED)'},
  tags: [{tag: 'WICK_ACTIVATION', kind: 'TUNABLE', meaning: 'meaning of WICK_ACTIVATION (SIMULATED)', chains: {TAGGED: 1, CLEAR: 1, UNAVAILABLE: 3}, unavailable_reasons: [], tagged: few(1), untagged: few(2)},
    {tag: 'STALE_INPUT', kind: 'DEFECT', meaning: 'meaning of STALE_INPUT (SIMULATED)', chains: {TAGGED: 0, CLEAR: 2, UNAVAILABLE: 3}, unavailable_reasons: [{reason: 'snapshot never written (SIMULATED)', n: 5}], tagged: few(0), untagged: few(2)}]};
const ANSWERS: Record<string, unknown> = {'/market-context': CONTEXT, '/desk/watch': WATCH, '/ideas/why-quiet': QUIET, '/alert-review/board': BOARD,
  '/ui-prefs/alert-cap': {value: 10, choices: [1, 5, 10, 20]}, '/ideas/stock-profiles': {profiles: {}}};
const answerOf = (u: URL, extra?: Record<string, unknown>) => {
  const all = {...ANSWERS, ...(extra || {})};
  const hit = Object.keys(all).find(k => u.pathname.endsWith(`/api/orchestrator${k}`));
  return hit ? all[hit] : undefined;
};
const readsOf: string[] = [];

async function openNewDesk(page: Page, extra?: Record<string, unknown>) {
  await openNew(page, fx, {override: u => { readsOf.push(`${u.pathname}${u.search}`); const a = answerOf(u, extra); return a === null ? undefined : a; }});
  await readyNew(page);
}
type OldFacts = {context: Record<string, {chips: string[]; hint: string[]; meta: string}>; bias: {want: string[]; checks: string[]}; review: Record<string, Facts>};
const old = OLD as unknown as OldFacts;

test('T-1601 Market context (Insight) card: the same chips, hint and source line as the old Desk for the same row', async ({page: newPage}) => {
  test.setTimeout(120_000);
  await openNewDesk(newPage);
  {
    for (const key of ['q:25100', 'watch:W1']) {
      const want = old.context[key];
      await selectNew(newPage, key);
      const card = await caseCard(newPage, 'context');
      await expect(card.getByTestId('market-context')).toBeVisible({timeout: 10_000});
      expect(want.chips.length, `${key}: the old Desk drew chips`).toBeGreaterThan(3);
      expect(await card.locator('[data-testid="market-context"] li').allTextContents(), `${key}: chips`).toEqual(want.chips);
      const hint = card.getByTestId('ctx-hint');
      expect([await hint.locator('[data-field="hint-status"]').textContent(), await hint.locator('[data-field="hint-text"]').textContent()], `${key}: hint`).toEqual(want.hint);
      expect(await card.getByTestId('ctx-meta').textContent(), `${key}: source and age`).toBe(want.meta);
      await expect(card.locator('a', {hasText: 'Open Market insights'})).toHaveAttribute('href', '/market-insight');
      if (await newPage.locator('.ui-drawer[data-open="true"]').count()) await newPage.keyboard.press('Escape');
    }
    // what was asked for: the idea's underlying with its side and strike, the index watch row's NIFTY
    expect(readsOf.some(r => /market-context\?symbol=NIFTY&side=CE&action=BUY&strike=\d+/.test(r)), 'the idea asks for its contract').toBe(true);
    expect(readsOf.some(r => /market-context\?symbol=NIFTY$/.test(r)), 'the watch row asks for NIFTY').toBe(true);
  }
});

test('T-1601 Market context card says "Context: not available" (the reason as its tooltip) when Insight has no answer', async ({page}) => {
  await openNewDesk(page, {'/market-context': {available: false, reason: 'no options (SIMULATED)'}});
  await selectNew(page, 'q:25100');
  const card = await caseCard(page, 'context');
  const msg = card.getByTestId('ctx-msg');
  // T-1559: the answer ends the wait (well inside CONTEXT_WAIT_MS 6 s) and its own reason is the tooltip, as on the old Desk
  await expect(msg).toHaveText('Context: not available', {timeout: 2_500});
  await expect(msg).toHaveAttribute('title', 'Market context unavailable: Insight returned no context for NIFTY: no options (SIMULATED). Nothing is inferred.');
});

test('T-1474 Desk market context shows the last read as of its time after the shell confirms close', async ({page}) => {
  await openNewDesk(page, {
    '/market-context': {...CONTEXT, stale: true, stale_reason: '7 h'},
    '/session/mode': {mode: 'CLOSED', session: 'CLOSED', calendar_verified: true, label: 'Closed'},
  });
  await selectNew(page, 'q:25100');
  const context = await caseCard(page, 'context');
  const age = context.getByTestId('ctx-stale');
  await expect(age).toHaveText('as of 11:29');
  await expect(age).not.toHaveClass(/stale/);
});

test('T-1601 NIFTY side drawer: the bias with the rule\'s contract and checks, as the old Desk shows it', async ({page: newPage}) => {
  test.setTimeout(120_000);
  await openNewDesk(newPage);
  await newPage.locator('[data-testid="react-desk"] [data-kpi="nifty"]').click();
  const bias = newPage.locator('.ui-drawer[data-open="true"] [data-testid="nifty-bias"]');
  await expect(bias).toBeVisible();
  await expect(bias).toHaveAttribute('data-state', 'OK');
  const text = (await bias.textContent()) || '';
  for (const w of old.bias.want) expect(text, 'same words as the old popover').toContain(String(w).trim());
  expect(await bias.locator('dt').allTextContents()).toEqual(old.bias.checks);
  expect(old.bias.checks).toEqual(['CONTRACT_LISTED PASS', 'QUOTE_FRESH PASS', 'PCR DISAGREES']);
  await expect(bias).toContainText('1 lot (75) risks ₹2,100.00 at the rule\'s stop ₹90.00 = 0.35 R');
});

test('T-1874 NIFTY side stays a closed-market context label when watch has no side', async ({page}) => {
  const lastSession = {...CONTEXT, as_of: new Date(T0 - 2 * 86400000).toISOString(), age_seconds: 3600,
    summary: {bias: 'BULLISH', text: 'Bullish'}};
  await fetch(`${fx.base}/__fixture/session?mode=CLOSED`);
  await openNewDesk(page, {
    '/desk/watch': {as_of: iso(30), bias: {state: 'UNAVAILABLE', reason: 'no current bias'}},
    '/nifty-context': lastSession,
  });
  const nifty = page.locator('[data-testid="react-desk"] [data-kpi="nifty"]');
  await expect(nifty.locator('.ui-kpi-value')).toHaveText('Closed');
  await expect(nifty).toContainText('closed · last');
  await expect(nifty).not.toContainText('Not available');
});

// desk-nifty-plan-ui.cjs, ported: the plan set 09:30, its window, levels, contract and history; after the window it stays
// with "window closed 15:40" and a stale bias says its age; no plan yet says UNAVAILABLE with the service reason
test('T-1601 NIFTY side drawer: today\'s NIFTY plan and the last sessions (desk-nifty-plan-ui)', async ({page}) => {
  test.setTimeout(120_000);
  const state = (s: string) => fetch(`${fx.base}/__fixture/sessionplan?state=${s}`);
  const plan = async () => {
    await page.locator('[data-testid="react-desk"] [data-kpi="nifty"]').click();
    return page.locator('.ui-drawer[data-open="true"] [data-testid="desk-nifty-plan"]');
  };
  try {
    await state('PENDING');
    await openNewDesk(page);
    let box = await plan();
    await expect(box.getByTestId('desk-nifty-plan-set')).toHaveText('09:30 IST');
    await expect(box.getByTestId('desk-nifty-plan-status')).toHaveText('window open until 15:40');
    await expect(box).toContainText('Bullish above25,210.5 → 25,260 → 25,300');
    await expect(box).toContainText('Bearish below25,080 → 25,030 → 24,990');
    await expect(box).toContainText('SIMULATED NIFTY 25200 CE (lot 65)');
    await expect(box).not.toContainText('STALE');
    await expect(box.getByTestId('desk-nifty-plan-history')).toContainText('2026-10-01 · set 09:30 · above 25,120 · below 24,990 · closed 15:40');
    await state('LAPSED');
    await page.clock.setFixedTime(new Date(T0 + (4 * 60 + 20) * 60000));   // 15:50 IST
    await page.reload();
    await readyNew(page);
    box = await plan();
    await expect(box.getByTestId('desk-nifty-plan-status')).toHaveText('window closed 15:40');
    await expect(box).toContainText('TREND_UP · as of 13:50 · STALE · 2 h');
    await state('UNAVAILABLE');
    await page.reload();
    await readyNew(page);
    box = await plan();
    await expect(box).toContainText('Not available: no NIFTY plan recorded today yet (SIMULATED)');
    await expect(box).not.toContainText('UNAVAILABLE');
  } finally { await state('PENDING'); }
});

type Facts = {heads: string[]; kv: string[]; rows: string[]; sums: string[]; status: string[]};
/** The facts of one Review section: its headings, label | value pairs, table rows, folded item lines and status lines. */
const factsIn = (root: string, skip?: string) => ({root, skip});
async function sectionFacts(page: Page, sel: {root: string; skip?: string}): Promise<Facts> {
  return page.evaluate(({root, skip}) => {
    const t = (n: Element | null) => (n?.textContent || '').replace(/\s+/g, ' ').trim();
    const box = document.querySelector(root);
    if (!box) return {heads: [], kv: [], rows: [], sums: [], status: []};
    const inScope = (n: Element) => !skip || !n.closest(skip);
    const all = (s: string) => Array.from(box.querySelectorAll(s)).filter(inScope);
    return {
      heads: all('h3').map(n => Array.from(n.childNodes).map(c => (c.textContent || '').trim()).filter(Boolean).join(' ')),
      kv: all('dl dt').map(dt => `${t(dt)} | ${t(dt.nextElementSibling)}`),
      rows: all('table tr').map(tr => Array.from(tr.children).map(t).join(' | ')),
      sums: all('details > summary').map(s => (s.children.length ? Array.from(s.children).map(t) : [t(s)]).filter(Boolean).join(' ')),
      status: all('[role="status"]').map(t).filter(Boolean),
    };
  }, sel);
}
const filled = (f: Facts) => f.kv.length + f.rows.length + f.sums.length + f.heads.length > 0 || f.status.some(s => s.length > 3);

// T-1607: Operations too (one view each with the old Desk); Day replay and Markets: t1607-react-desk-review.spec.ts. T-1392: TEST runs
// became Test a day (new behaviour, no old-Desk twin): t1392-desk-test-a-day.spec.ts
const SECTIONS = ['summary', 'outcomes', 'quiet', 'flaws', 'alerts', 'watching', 'paper', 'scanner', 'diagnostics', 'operations', 'map'];
test('T-1601 Review: every ported section shows the old Desk\'s headings, facts, table rows and status (same fixture, same clock)', async ({page: newPage}) => {
  test.setTimeout(300_000);
  await openNewDesk(newPage);
  await newPage.getByTestId('desk-review-open').click();
  for (const id of SECTIONS) {
    expect(filled(old.review[id]), `the old Desk drew ${id}`).toBe(true);
    await newPage.locator(`[data-testid="desk-review"] nav button[data-section="${id}"]`).click();
    const newSel = factsIn(`[data-testid="desk-review"] section[data-review="${id}"]`);
    await expect.poll(async () => sectionFacts(newPage, newSel), {timeout: 15_000, message: `Review › ${id}`}).toEqual(old.review[id]);
  }
});

test('T-1601 Review behaviour: one section at a time and remembered; Watching opens the row; the flaw span re-reads; nothing is "not in the new Desk" for a ported section', async ({page}) => {
  await openNewDesk(page);
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await expect(review.locator('section[data-review]')).toHaveCount(1);
  await expect(review.locator('section[data-review]')).toHaveAttribute('data-review', 'outcomes');   // the old Desk's first section
  await review.locator('nav button[data-section="flaws"]').click();
  await expect(review.getByTestId('flaw-cards').locator('[data-testid="flaw-WICK_ACTIVATION"]')).toContainText('Wick entry');
  await expect(review.getByTestId('flaw-STALE_INPUT-unavailable')).toContainText('5 × snapshot never written (SIMULATED)');
  const before = readsOf.filter(r => /alert-review\/board\?weeks=2$/.test(r)).length;
  await review.locator('button[data-weeks="2"]').click();
  await expect.poll(() => readsOf.filter(r => /alert-review\/board\?weeks=2$/.test(r)).length).toBe(before + 1);
  await expect(review.locator('button[data-weeks="2"]')).toHaveAttribute('aria-pressed', 'true');
  for (const id of SECTIONS) {
    await review.locator(`nav button[data-section="${id}"]`).click();
    await expect(review.locator(`section[data-review="${id}"]`)).not.toContainText('Not in the new Desk yet: open the current Desk › Review.');
  }
  await review.locator('nav button[data-section="watching"]').click();
  const pick = review.locator('section[data-review="watching"] button[data-key="pick:1"]');
  await expect(pick).toBeVisible();
  await pick.click();
  await expect(page.locator('.ui-drawer[data-open="true"]')).toHaveCount(0);
  await expect(page.getByTestId('react-desk')).toHaveAttribute('data-case', 'pick:1');
  await page.getByTestId('desk-review-open').click();
  await expect(page.getByTestId('desk-review').locator('section[data-review]')).toHaveAttribute('data-review', 'watching');   // remembered
});

test('T-1864 Review explains a failed closed-trades read in plain words', async ({page}) => {
  await page.clock.setFixedTime(new Date(T0));
  await openNewDesk(page, {'/personal/closed': {__fulfill: {status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'fixture read failed'})}}});
  await page.getByTestId('desk-review-open').click();
  const review = page.getByTestId('desk-review');
  await review.locator('nav button[data-section="closed"]').click();
  const state = review.locator('section[data-review="closed"] p').filter({hasText: 'Could not load your closed trades:'});
  await expect(state).toContainText('Could not load your closed trades:');
  await expect(state).not.toContainText('UNAVAILABLE');
});
