import {test, expect, type Page} from './support/test';
import {FORBIDDEN_SOURCE} from '../../lib/ui-core/plain-words.js';
import {expectInside, viewport} from './support/layout-relations';
import {type DeskFixture, T0, caseCard, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1607 (10): more of the old Desk's browser suites (tests/e2e/desk-*-ui.cjs) ported check by check to the React Desk
// on the SAME SIMULATED fixture (tests/e2e/desk-fixture.cjs) and fixed clock (11:30 IST). Each test names its source.
// The old suites stay until the switch-over (t1574-react-desk-suites.spec.ts has the first ones).

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

// ── desk-chase-warning-ui (T-1337) ─────────────────────────────────────────────────────────────────────────────────
// [state, price, entry, moved, per_lot, pct, share_of_t1, rr_t1, rr_t2, tone, basis, age_s] (ideas/chase.py compact)
const CH: Record<string, unknown[]> = {
  PAST: ['PAST_ENTRY', 134, 121.15, 12.85, 642.5, 10.6, 60, 0.25, 0.76, 'act', 'live buy price', 3],
  STALE: ['STALE', null, 121.15, null, null, null, null, null, null, 'info', 'live buy price', 40],
};
const MINE = {state: 'PAST_ENTRY', price: 10.6, entry: 10, moved: 0.6, per_lot: 60, pct: 6, share_of_t1: 60, rr_t1: 0.15, rr_t2: null,
  tone: 'act', basis: 'your average fill', age_s: null, advisory: 'Advisory - nothing is blocked', idea_id: 'i-sim'};
async function withChase(page: Page, mode: string | null) {
  const s = JSON.parse(JSON.stringify(fx.snapshot)) as {queue: {items: Record<string, unknown>[]}; active: Record<string, unknown>[]};
  if (mode) {
    s.queue.items = s.queue.items.map(i => (i.event_id === '25100' ? {...i, plain: {...((i.plain as object) || {}), ch: CH[mode]}} : i));
    s.active = s.active.map(p => (p.key === 'p2' ? {...p, chase: MINE} : p));
  }
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? s : undefined)});
  await readyNew(page);
}
const chip = (page: Page) => page.locator('[data-testid="desk-case"] [data-testid="chase-warning"]');
const note = (page: Page) => page.locator('[data-testid="desk-case"] [data-testid="chase-note"]');

test('desk-chase-warning: an entry card shows the chase in rupees per lot, the share of the way to T1 and reward:risk from here', async ({page}) => {
  await withChase(page, 'PAST');
  await selectNew(page, 'q:25100');
  const extraWarnings = page.getByTestId('desk-case').getByTestId('more-warnings');
  await expect.poll(async () => await chip(page).count() + await extraWarnings.count()).toBeGreaterThan(0);
  if (!await chip(page).count()) {
    await extraWarnings.click();
    await expect(extraWarnings).toHaveAttribute('aria-expanded', 'true');
  }
  await expect(chip(page)).toHaveText('Chased ₹643/lot');
  await expect(chip(page)).toHaveAttribute('data-tone', 'act');
  for (const want of ['Live buy price ₹134.00 is ₹12.85 past MIA\'s entry ₹121.15', '₹643 per lot', '60% of the way to T1',
    'reward:risk from here 0.25 to T1, 0.76 to T2 (MIA\'s stop)', 'Advisory — nothing is blocked']) await expect(note(page)).toContainText(want);
  expect(await note(page).textContent()).not.toMatch(/points?\b/i);   // rupees, not points
  // a label only: the decision is still offered (never a gate, D-006)
  await expect(page.locator('[data-testid="case-decision"] button', {hasText: /^(Monitor this idea|Approve)$/})).toHaveCount(1);
  await expectInside(note(page), viewport(page), 'the note is on screen', 'y');
});

test('desk-chase-warning: a stale quote says "Price 1 min old", never a fresh-looking chase figure; not amber', async ({page}) => {
  await withChase(page, 'STALE');
  await selectNew(page, 'q:25100');
  const extraWarnings = page.getByTestId('desk-case').getByTestId('more-warnings');
  await expect.poll(async () => await chip(page).count() + await extraWarnings.count()).toBeGreaterThan(0);
  if (!await chip(page).count()) {
    await extraWarnings.click();
    await expect(extraWarnings).toHaveAttribute('aria-expanded', 'true');
  }
  await expect(chip(page)).toHaveText('Price 1 min old');
  await expect(chip(page)).not.toHaveAttribute('data-tone', 'act');
  await expect(note(page)).toContainText('Price 1 min old: how far it is past MIA\'s entry ₹121.15 is not worked out from an old price');
  expect(await note(page).textContent()).not.toMatch(/per lot|reward:risk/);
  await expect(note(page)).toHaveAttribute('data-tone', 'info');
});

test('desk-chase-warning: your own trade says how far your fill is past MIA\'s entry; a position without the fact shows none', async ({page}) => {
  await withChase(page, 'PAST');
  await selectNew(page, 'pos:p2');
  await expect(chip(page)).toHaveText('Chased ₹60/lot');
  await expect(note(page)).toContainText('Your average fill ₹10.60 is ₹0.60 past MIA\'s entry ₹10.00 · ₹60 per lot · 60% of the way to T1 · reward:risk from your fill 0.15 to T1');
  await selectNew(page, 'pos:p1');
  await expect(chip(page)).toHaveCount(0);
});

test('desk-chase-warning: no chase fact from the server, no chip and no note', async ({page}) => {
  await withChase(page, null);
  await selectNew(page, 'q:25100');
  await expect(page.locator('[data-testid="desk-case"] [data-testid="chase-warning"], [data-testid="desk-case"] [data-testid="chase-note"]')).toHaveCount(0);
});

// ── desk-sizing-facts-ui (T-1120) ──────────────────────────────────────────────────────────────────────────────────
const LINE = '1 lot costs ₹6,500 (premium ₹100.00 × lot size 65) · loss at stop ₹1,300 per lot · your Kite cash ₹2,85,000 covers 43 lots · charges per lot ₹62.70 · worst case per lot ₹6,512';
const FACTS = {unit: 'lot', lot_size: 65, one_lot_cost: 6500, loss_at_stop_per_lot: 1300, kite_cash: 285000, lots_cash_covers: 43,
  charges_per_lot: 62.7, worst_case_per_lot: 6512.4, unknown: {}, information_only: true, text: LINE};
async function openHeld(page: Page, detail: (item: Record<string, unknown>) => Record<string, unknown>) {
  const s = JSON.parse(JSON.stringify(fx.snapshot)) as {queue: {held?: Record<string, unknown>[]}};
  for (const i of s.queue.held || []) i.status = 'HELD_BACKTEST';
  const item = await (await fetch(`${fx.base}/api/orchestrator/inbox/25250?mode=live`)).json();
  const full = detail({...(item.item || item), status: 'HELD_BACKTEST'});
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? s
    : /\/inbox\/25250$/.test(u.pathname) ? {mode: 'LIVE', view: 'full', item: full} : undefined)});
  await readyNew(page);
  await selectNew(page, 'q:25250');
  const card = await caseCard(page, 'risk');
  // the old suite read every sizing row, the ones behind "Show details" too: open the whole card in the drawer
  const details = card.locator('[data-card-details], [data-card-more]');
  if (await details.count()) {
    await details.first().click();
    const drawer = page.locator('.ui-drawer[data-open="true"]');
    if (await drawer.count()) return drawer;
  }
  return card;
}
const factRows = (card: import('@playwright/test').Locator) => card.locator('.ui-fact').evaluateAll(ns => ns.map(n => ({
  k: n.querySelector('dt')?.textContent || '', v: n.querySelector('dd')?.textContent || '', tone: (n.querySelector('dd') as HTMLElement | null)?.dataset.tone || '', title: n.querySelector('dd')?.getAttribute('title') || ''})));

test('desk-sizing-facts: a held option card shows the server facts, one row each (cost, loss at stop, cash covers N lots, charges, worst case)', async ({page}) => {
  const card = await openHeld(page, item => ({...item, sizing: {...((item.sizing as object) || {}), entry_facts: FACTS}}));
  await expect(card.locator('.ui-fact').first()).toBeAttached();
  // the sizing facts rows carry the server's whole line as their hint (the old suite's title check); one row per fact
  const rows = (await factRows(card)).filter(r => r.title === LINE);
  expect(rows.map(r => `${r.k} | ${r.v}`), JSON.stringify(rows)).toEqual(['Cost of 1 lot | ₹6,500 (premium ₹100.00 × lot size 65)', 'Loss at stop | ₹1,300 per lot',
    'Kite cash | ₹2,85,000 covers 43 lots', 'Charges per lot | ₹62.70', 'Worst case per lot | ₹6,512']);
  expect(rows.every(r => r.tone === 'calm')).toBe(true);   // every fact known: no warning tone
  expect(await card.textContent()).not.toMatch(/no server sizing|suggest|recommend|you should/i);   // facts, never a size to take
});

test('desk-sizing-facts: no sizing block from the server is one "unknown: <reason>" fact in the warning tone, no invented figures', async ({page}) => {
  const card = await openHeld(page, item => { const out = {...item}; delete out.sizing; return out; });
  await expect(card.locator('.ui-fact').first()).toBeAttached();
  const rows = await factRows(card);
  const unknown = rows.find(r => /^unknown: the server sent no sizing facts/i.test(r.title || r.v) || /no sizing facts/i.test(r.v));
  expect(unknown, JSON.stringify(rows)).toBeTruthy();
  expect(unknown!.tone).toBe('act');
  expect(rows.some(r => /covers \d+ lots/.test(r.v))).toBe(false);
});

// ── desk-ctx-close-ui (T-1280): the NIFTY context closes on Esc and on a click on a Desk row ─────────────────────────
test('desk-ctx-close: Esc closes the NIFTY context and gives focus back to its KPI; a row click closes it; a click inside keeps it', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  const kpi = page.locator('[data-testid="react-desk"] [data-kpi="nifty"]');
  const drawer = page.locator('.ui-drawer[data-open="true"] [data-testid="nifty-context"]');
  await kpi.click();
  await expect(drawer).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => (document.activeElement as HTMLElement | null)?.closest('[data-kpi]')?.getAttribute('data-kpi'))).toBe('nifty');
  await kpi.click();
  await page.getByTestId('nifty-context-line').click();   // a click inside keeps it open
  await expect(drawer).toBeVisible();
  await page.locator('[data-testid="react-desk"] [data-testid="desk-row"]').first().click();
  await expect(drawer).toHaveCount(0);
});

// ── desk-lanehead-contrast-ui (owner 22 Oct): the section titles read clearly, >= 9:1 in both themes, >= 12 px ────────
for (const scheme of ['dark', 'light'] as const) {
  test(`desk-lanehead-contrast: every section title is readable in the ${scheme} theme`, async ({page}) => {
    await page.emulateMedia({colorScheme: scheme});
    await openNew(page, fx);
    await readyNew(page);
    const heads = await page.locator('[data-testid="desk-list"] section[data-lane] > [class*="lanehead"]').evaluateAll(nodes => nodes.filter(n => (n as HTMLElement).offsetParent).map(n => {
      const lum = (c: string) => { const v = (c.match(/\d+(\.\d+)?/g) || ['0', '0', '0']).slice(0, 3).map(Number).map(x => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
      let bgNode: Element = n; let bg = getComputedStyle(n).backgroundColor;
      while ((bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent') && bgNode.parentElement) { bgNode = bgNode.parentElement; bg = getComputedStyle(bgNode).backgroundColor; }
      const a = lum(getComputedStyle(n).color), b = lum(bg);
      return {text: (n.textContent || '').trim().slice(0, 24), ratio: (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), size: parseFloat(getComputedStyle(n).fontSize)};
    }));
    expect(heads.length).toBeGreaterThanOrEqual(3);
    for (const h of heads) {
      expect(h.ratio, `${scheme}: "${h.text}" contrast`).toBeGreaterThanOrEqual(9);
      expect(h.size, `${scheme}: "${h.text}" size`).toBeGreaterThanOrEqual(12);
    }
  });
}

// ── desk-list-below-ui (owner 23 Oct, "cards are disappearing"): a section says how many cards wait below ─────────────
test('desk-list-below: "Showing N of M · K more below" under a section whose cards run past the list\'s edge; gone at the end', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 420});   // a short window: the list overflows
  await openNew(page, fx);
  await readyNew(page);
  const line = page.locator('[data-testid="desk-list"] [data-testid="list-below"]').first();
  await expect(line).toBeVisible();
  const text = (await line.textContent()) || '';
  const m = /^Showing (\d+) of (\d+) · (\d+) more below ↓$/.exec(text);
  expect(m, text).toBeTruthy();
  expect(Number(m![1]) + Number(m![3])).toBe(Number(m![2]));
  expect(Number(m![3])).toBeGreaterThan(0);
  // scrolled to the end: nothing waits below, the lines go away
  await page.getByTestId('desk-list').evaluate(l => {
    let s: HTMLElement | null = l as HTMLElement;
    while (s && !/(auto|scroll)/.test(getComputedStyle(s).overflowY)) s = s.parentElement;
    if (s) { s.scrollTop = s.scrollHeight; s.dispatchEvent(new Event('scroll')); }
  });
  await expect(page.locator('[data-testid="desk-list"] [data-testid="list-below"]')).toHaveCount(0);
});

// ── desk-card-format-ui (T-1512, owner 23 Oct: "data in the card details seems like a dump") ─────────────────────────
const AI_MD = '**Why it fired:** the SIMULATED price broke the opening range.\n\n- **What to check:** the stop at 80\n- Data quality: *SIMULATED fixture*\n\n1. first point\n2. second point';
const STATUS_CAPS = /\b(UNAVAILABLE|UNPROVEN|MODELLED|HOLD|HELD|PASS|FAIL|BLOCKED|INCOMPLETE|NONE SHOWN|LOSES MONEY|UNKNOWN|NOT ENTERED)\b/;
const plainBlock = {questions: [
  {id: 'made_money', question: 'Has this kind of setup made money before?', answer_text: 'No: STAGED_BREAKDOWN loses ₹355 per lot (MODELLED)', colour: 'RED', basis: 'backtest'},
  {id: 'gain_vs_loss', question: 'Is the possible gain bigger than the possible loss?', answer_text: 'Yes: 1.5 times', colour: 'GREEN'},
  {id: 'exit_easily', question: 'Can you get out easily?', answer_text: 'Yes: spread 0.5%', colour: 'GREEN'},
  {id: 'on_time', question: 'Is it still on time?', answer_text: 'UNAVAILABLE (no live quote)', colour: 'GREY'}],
  next_text: 'If you take it: buy above 100.00, stop 80.00', rupees: {at_stop: -1300, at_t1: 1950, at_t2: 3250, lots_cash_allows: 43}, label: 'Facts in plain words - not advice'};
const liveShape = (it: Record<string, any>) => ({...it, plain: plainBlock,
  payload: {...it.payload, backtest_gate: {verdict: 'HOLD', reason: 'STAGED_BREAKDOWN is UNPROVEN', mode: 'enforce_negative', family: 'STAGED_BREAKOUT'}},
  backtest: {primary: 'MODELLED|5minute', family: 'STAGED_BREAKDOWN', side: 'PE', layers: {'MODELLED|5minute': {universe: {development: {n: 29279, t1_rate: 0.55, expectancy_rupees: -355}}}}}});
async function openCardFormat(page: Page) {
  const s = JSON.parse(JSON.stringify(fx.snapshot)) as {queue: {items: Record<string, any>[]}};
  s.queue.items = s.queue.items.map(it => (it.event_id === '25100' ? liveShape(it) : it));
  const detail = await (await fetch(`${fx.base}/api/orchestrator/inbox/25100?mode=live`)).json();
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? s
    : /\/inbox\/25100$/.test(u.pathname) ? {...detail, item: liveShape(detail.item || detail)}
      : u.pathname.endsWith('/desk/ai/explain') ? {available: true, ai: true, provider: 'SIMULATED model via AIAD (local model)', label: 'AI-written - please verify.', text: AI_MD} : undefined)});
  await readyNew(page);
  await selectNew(page, 'q:25100');
  await expect(page.locator('[data-testid="react-desk"] article.ui-card[data-card="evidence"], .ui-drawer [data-more-item="evidence"]').first()).toBeAttached();
}
const gridCards = (page: Page) => page.locator('[data-testid="react-desk"] .ui-grid article.ui-card[data-card]').evaluateAll(ns => ns.map(n => ({
  key: (n as HTMLElement).dataset.card || '', text: (n as HTMLElement).innerText,
  face: [...n.querySelectorAll('.ui-card-body dl.ui-facts > .ui-fact')].map(r => {
    const dt = r.querySelector('dt') as HTMLElement, dd = r.querySelector('dd') as HTMLElement;
    return {label: dt.textContent || '', value: dd.textContent || '', font: getComputedStyle(dd).fontFamily,
      dtX: Math.round(dt.getBoundingClientRect().left), ddX: Math.round(dd.getBoundingClientRect().left)};
  })})));

test('desk-card-format: every case card in words (no code, no markdown, no "·" dump, no status word in capitals), Evidence as sentences', async ({page}) => {
  await openCardFormat(page);
  const list = await gridCards(page);
  expect(list.length).toBeGreaterThanOrEqual(4);
  const rx = new RegExp(FORBIDDEN_SOURCE, 'g');
  for (const c of list) {
    expect(c.text.match(rx) || [], `${c.key}: internal codes`).toEqual([]);
    expect(c.text, `${c.key}: markdown`).not.toMatch(/\*\*|__|^#+ /m);
    for (const r of c.face) {
      expect(r.value, `${c.key} ${r.label}: a '·' dump`).not.toMatch(/·/);
      expect(r.value, `${c.key} ${r.label}: a status word in capitals`).not.toMatch(STATUS_CAPS);
      expect(r.label, `${c.key}: label`).not.toMatch(/_/);
    }
  }
  const ev = await caseCard(page, 'evidence');
  const by = Object.fromEntries(await ev.locator('dl.ui-facts > .ui-fact').evaluateAll(ns => ns.map(n => [n.querySelector('dt')?.textContent || '', n.querySelector('dd')?.textContent || ''])));
  expect(by.Backtest || '', JSON.stringify(by)).toMatch(/^Staged breakdown PE: 29,279 trades, T1 first 55%, −₹355 per lot/);
  expect(by.Checks || '', JSON.stringify(by)).toMatch(/^Passed: 1 of 2 checks ran/);
});

test('desk-card-format: facts in the proportional font, labels and values in aligned columns, at most 4 on a card face', async ({page}) => {
  await openCardFormat(page);
  for (const c of (await gridCards(page)).filter(x => x.face.length > 1)) {
    for (const r of c.face) expect(r.font, `${c.key} ${r.label}`).not.toMatch(/Mono|monospace|Consolas/i);
    expect(new Set(c.face.map(r => r.dtX)).size, `${c.key}: labels in one column`).toBe(1);
    expect(new Set(c.face.map(r => r.ddX)).size, `${c.key}: values in one column`).toBe(1);
    if (c.key !== 'levels') expect(c.face.length, `${c.key}: facts on the face`).toBeLessThanOrEqual(4);
  }
});

test('desk-card-format: a card\'s details open the rest under small headings, in words', async ({page}) => {
  await openCardFormat(page);
  const ev = await caseCard(page, 'evidence');
  const more = ev.locator('[data-card-more], [data-card-details]');
  if (await more.count()) await more.first().click();
  const scope = (await page.locator('.ui-drawer[data-open="true"]').count()) ? page.locator('.ui-drawer[data-open="true"]') : ev;
  const full = scope.getByTestId('card-more-facts').first();
  await expect(full).toBeVisible();
  const heads = await full.locator('h4').allTextContents();
  expect(heads).toEqual(expect.arrayContaining(['Checks', 'Price and liquidity']));
  const text = await full.innerText();
  expect(text).toMatch(/Held back: staged breakdown is not proven/);
  expect(text).not.toMatch(/·|enforce_negative|STAGED_|UNPROVEN|MODELLED|UNAVAILABLE/);
});

test('desk-card-format: Four questions and Money read in words and rupees; the AI note renders bold and lists, never markdown', async ({page}) => {
  await openCardFormat(page);
  const t = `${await (await caseCard(page, 'plain')).innerText()}\n${await (await caseCard(page, 'money')).innerText()}`;
  expect(t).toMatch(/[Ss]taged breakdown/);
  expect(t).toMatch(/Not available: no live quote/);
  expect(t).not.toMatch(/STAGED_|MODELLED|UNAVAILABLE/);
  expect(t).toMatch(/−₹1,300 per lot/);
  const ai = await caseCard(page, 'ai');
  const text = ai.locator('[data-testid="ai-block"]').first();
  await expect(text.locator('strong', {hasText: 'Why it fired:'}), await ai.innerText().catch(() => 'no ai card')).toBeAttached({timeout: 30_000});
  await expect(text.locator('strong', {hasText: 'What to check:'})).toBeAttached();
  await expect(text.locator('ul > li')).toHaveCount(2);
  await expect(text.locator('ol > li')).toHaveCount(2);
  expect(await text.innerText()).not.toMatch(/\*|__|^- /m);
});

test('desk-card-format: a KPI drawer lists its basis as label | value rows (no "Source: … · …" line)', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await page.locator('[data-testid="react-desk"] [data-kpi="open"]').click();
  const rows = await page.locator('.ui-drawer[data-open="true"] [data-kpi-basis] .ui-fact').evaluateAll(ns => ns.map(n => [n.querySelector('dt')?.textContent || '', n.querySelector('dd')?.textContent || '']));
  const by = Object.fromEntries(rows);
  expect(by.Source && by['As of'], JSON.stringify(rows)).toBeTruthy();
  expect(rows.every(([, v]) => !/·/.test(v) && !/_/.test(v)), JSON.stringify(rows)).toBe(true);
});

// ── desk-left-column-ui (T-1348 / T-1357 / T-1359 / T-2111): the list sections, phases, plain words, Watch only ───────
const isoAgo = (minAgo: number) => new Date(T0 - minAgo * 60000).toISOString();
const PLAIN = {q: [['GREEN', 'Yes: 58 of 100 past setups reached T1 (SIMULATED)'], ['AMBER', 'About the same: gain Rs 1,950 vs loss Rs 1,433'],
  ['RED', 'No: the spread is wide (2.1%)'], ['GREY', 'Unknown: no live quote']], next: 'Waiting for the option to reach Rs 112.00 (0.8% away).', rs: [-1433, 1950, 3120, 3]};
function leftColumnSnapshot() {
  const body = JSON.parse(JSON.stringify(fx.snapshot)) as Record<string, any>;
  const b = body.queue.items[1];
  const thin = {...b, event_id: 'thin1348', title: 'SIMULATED THIN', event_at: isoAgo(4),
    payload: {...b.payload, idea_id: 'i-thin1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT24900CE', display_name: 'NIFTY OCT 24900 CE'}},
    hard_to_exit: {code: 'LIQUIDITY_THIN', verdict: 'THIN', line: 'hard to exit: volume 2 lots below minimum 100', entry_alert: true},
    risk_gate: {verdict: 'BLOCK', checks: [{name: 'option_volume', label: 'Option volume', status: 'FAIL', limit: 100, unit: 'lots'}], reasons: ['Option volume: volume 2 lots vs minimum 100']},
    approval: {state: 'OVERRIDE', never: [], min_override_chars: 10}, desk_action: 'WATCH', watch_reason: 'Too little volume: 2 lots (min 100)',
    liquidity: {verdict: 'THIN', bid: 99.5, ask: 100.5, as_of: isoAgo(0.05), lot_size: 65, spread_pct: 1, volume_lots: 2, oi_lots: 900, reasons: ['volume 2 lots below minimum 100']}};
  const held = {...b, event_id: 'held1348', title: 'SIMULATED HELD', event_at: isoAgo(6), status: 'HELD_BACKTEST', desk_action: 'WATCH', watch_reason: 'Backtest loses: −₹211/lot after costs',
    payload: {...b.payload, idea_id: 'i-held1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT24800CE', display_name: 'NIFTY OCT 24800 CE'},
      backtest_hold: {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', reason: 'expectancy below the minimum', family: 'STAGED_BREAKOUT', n: 406, t1_rate: 0.41, break_even_rate: 0.49,
        expectancy_after_costs: -211, stressed: -298, sessions: 120, as_of: '2026-10-21'}}};
  const past = {...b, event_id: 'pastsl1348', title: 'SIMULATED PAST SL', event_at: isoAgo(2), desk_action: 'WATCH', watch_reason: 'Price is through the stop 80.00: the setup failed',
    payload: {...b.payload, idea_id: 'i-past1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT25350CE', display_name: 'NIFTY OCT 25350 CE'}},
    liquidity: {verdict: 'OK', bid: 77, ask: 78, as_of: isoAgo(0.05), lot_size: 65, spread_pct: 1.2, volume_lots: 400, oi_lots: 5200}};
  const watchC = {event_id: 'wc1348', category: 'OPTION_IDEA', status: 'PENDING_APPROVAL', event_at: isoAgo(90), title: 'SIMULATED WATCH',
    payload: {symbol: 'NIFTY', event_type: 'WATCHLIST', idea_id: 'i-wc1348', contract: {...b.payload.contract, tradingsymbol: 'NIFTY26OCT25450CE', display_name: 'NIFTY OCT 25450 CE'},
      detail: {level: 25300, spot: 25184.3}},
    quote_display: {display_only: true, state: 'LIVE', ltp: 41.2, ask: 41.5, bid: 41, as_of: isoAgo(20 / 60), source: 'ws'}};
  body.queue.watch = [...(body.queue.watch || []), watchC];
  for (const it of body.queue.items) it.plain = PLAIN;
  body.queue.items = [...body.queue.items, past];
  body.queue.hard_to_exit = [thin];
  body.queue.held = [...(body.queue.held || []), held];
  return body;
}
async function openLeftColumn(page: Page) {
  const mon = leftColumnSnapshot();
  const config = await (await fetch(`${fx.base}/api/orchestrator/ideas/config`)).json();
  config.parameters = {staged: {earliest: '09:45', latest_watch: '14:30', idea_expiry: '15:00'}};
  config.backtest_gate = {mode: 'enforce_negative', allow_override: true};   // T-1578: risk.yaml as on the live machine
  const riskDay = await (await fetch(`${fx.base}/api/orchestrator/risk-day`)).json();
  riskDay.pattern = {enabled: true, status: 'WARN', facts: {losses_in_a_row: 3, realised_net: -2400}, checks: [], warnings: []};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? mon
    : u.pathname.endsWith('/ideas/config') ? config : u.pathname.endsWith('/risk-day') ? riskDay : undefined)});
  await readyNew(page);
}
const laneRowKeys = (page: Page, lane: string) => page.locator(`[data-testid="desk-list"] section[data-lane="${lane}"] [data-testid="desk-row"]`).evaluateAll(ns => ns.map(n => n.getAttribute('data-key')));

test('desk-left-column: the sections in order (T-2111), Finished folded at the bottom, Watch only holding the thin and held cards', async ({page}) => {
  await openLeftColumn(page);
  // T-2009: each section (Options, Stocks (equity)) holds the same lanes in the same order
  for (const asset of ['option', 'stock']) {
    const lanes = page.locator(`[data-testid="desk-list"] [data-asset="${asset}"] > section[data-lane]`);
    expect(await lanes.evaluateAll(ns => ns.map(n => n.getAttribute('data-lane')))).toEqual(['active', 'decide', 'watch', 'done']);
    const titles = await lanes.evaluateAll(ns => ns.map(n => (n.querySelector('[class*="lanehead"] > span[title]')?.textContent || '')));
    expect(titles, JSON.stringify(titles)).toEqual(['My trades', 'Ready to take', 'Watch only', 'Finished']);
    await expect(page.locator(`[data-testid="desk-list"] [data-asset="${asset}"] > section[data-lane="done"]`)).toHaveAttribute('data-folded', 'true');
  }
  const more = page.locator('[data-testid="desk-list"] [data-asset="option"] > section[data-lane="watch"] [data-testid="watch-more"]');
  if (await more.count() && (await more.getAttribute('aria-expanded')) === 'false') await more.click();
  expect(await laneRowKeys(page, 'watch')).toEqual(expect.arrayContaining(['q:thin1348', 'q:held1348']));
  expect((await laneRowKeys(page, 'decide')).filter(k => /thin1348|held1348/.test(String(k)))).toEqual([]);
});

test('desk-left-column: a card past its stop says PAST SL in red and is Watch only with that reason', async ({page}) => {
  await openLeftColumn(page);
  expect(await laneRowKeys(page, 'decide')).toContain('q:25100');
  const past = page.locator('[data-testid="desk-list"] section[data-lane="watch"] [data-testid="desk-row"][data-key="q:pastsl1348"]');
  await expect(past.getByTestId('watch-only')).toHaveText('Watch only — do not trade · Price is through the stop 80.00: the setup failed');
  const chipEl = past.locator('[data-field="chip"]', {hasText: 'PAST SL before entry'});
  await expect(chipEl).toHaveAttribute('data-tone', 'crit');
  await expect(page.locator('[data-testid="desk-row"][data-key="q:25100"]')).toContainText(/(WAITING [\d.]+% away|ENTRY REACHED|CHASE [\d.]+% past)/);
});

test('desk-left-column: waiting for entry shows the live premium, the event spot with its time and age (never as live), the entry window in the case', async ({page}) => {
  await openLeftColumn(page);
  for (const near of await page.getByTestId('watch-more').all()) if ((await near.getAttribute('aria-expanded')) === 'false') await near.click();
  const card = page.locator('[data-testid="desk-row"][data-key="watch:wc1348"]');
  const t = await card.innerText();
  expect(t).toMatch(/premium 41\.50 · ask/);
  expect(t).toMatch(/NIFTY 25,184\.30 at 10:00 \(event spot, 1 h 30 min old\)/);
  expect(t).toMatch(/% to trigger \(from the 10:00 spot\)/);
  expect(t).not.toMatch(/NIFTY 25,184\.30 · watching since/);
  await selectNew(page, 'watch:wc1348');
  // the old suite read the case column's whole text, its cards' details too: open the Idea card's details here
  const idea = await caseCard(page, 'idea');
  if (await idea.locator('[data-card-more]').count()) await idea.locator('[data-card-more]').first().click();
  await expect.poll(async () => `${await page.getByTestId('react-desk').textContent()} ${(await page.locator('.ui-drawer[data-open="true"]').allTextContents()).join(' ')}`).toMatch(/Entry window\s*09:45–15:00 IST/);
});

test('desk-left-column: the Decide KPI drawer has the counts of today and points to Watching on the Desk; Losses in a row warns (advisory)', async ({page}) => {
  await openLeftColumn(page);
  await page.locator('[data-testid="react-desk"] [data-kpi="decide"]').click();
  const d = page.locator('.ui-drawer[data-open="true"]');
  await expect(d).toContainText(/\d+ open · \d+ to decide · (\d+ alerts today|alerts —)[\s\S]*open Watching on the Desk/);
  await page.keyboard.press('Escape');
  const loss = page.locator('[data-testid="react-desk"] [data-kpi="losses"]');
  await expect(loss).toHaveAttribute('data-state', 'act');
  await expect(loss.locator('.ui-kpi-value')).toHaveText('3');
});

test('desk-left-column: plain words — four coloured answers on the card dots and the Four questions card; money in rupees', async ({page}) => {
  await openLeftColumn(page);
  const dots = page.locator('[data-testid="desk-row"][data-key="q:25100"] [data-testid="plain-dots"] i');
  expect(await dots.evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.tone))).toEqual(['ok', 'act', 'crit', 'unk']);
  // T-2009 (owner 26 Oct: "none of the legends is showing green or orange"): green, orange and red are three colours, none
  // the grey of an unknown answer (the old tone words matched no CSS rule: all four drew grey)
  const fills = await dots.evaluateAll(ns => ns.map(n => getComputedStyle(n).backgroundColor));
  expect(new Set(fills).size, JSON.stringify(fills)).toBe(4);
  await selectNew(page, 'q:25100');
  const card = page.locator('[data-testid="plain-card"]').first();
  await expect(card).toBeAttached();
  expect(await card.locator('li[data-q]').evaluateAll(ns => ns.map(n => (n as HTMLElement).dataset.tone))).toEqual(['ok', 'act', 'crit', 'unk']);
  expect(await (await caseCard(page, 'plain')).innerText()).toMatch(/Waiting for the option to reach Rs 112\.00/);
  expect(await (await caseCard(page, 'money')).innerText()).toMatch(/Lose at the stop\s+−₹1,433 per lot[\s\S]*your cash allows 3 lots/);
});

test('desk-left-column (T-2111): the thin and held cards are Watch only with their chip and reason; no Approve, no reason box', async ({page}) => {
  await openLeftColumn(page);
  for (const more of await page.getByTestId('watch-more').all()) if ((await more.getAttribute('aria-expanded')) === 'false') await more.click();
  for (const [key, chipRx, why] of [['q:thin1348', /HARD TO EXIT/, /Too little volume: 2 lots \(min 100\)/],
    ['q:held1348', /BACKTEST SAYS THIS LOSES/, /Backtest loses: −₹211\/lot after costs/]] as const) {
    const row = page.locator(`[data-testid="desk-list"] section[data-lane="watch"] [data-testid="desk-row"][data-key="${key}"]`);
    await expect(row).toContainText(chipRx);
    if (key === 'q:held1348') await expect(row.locator('[data-field="line3"]')).toHaveAttribute('title', /STAGED_BREAKOUT · n 406 · T1 41% vs break-even 49% · expectancy −₹211\/lot after costs \(stressed −₹298\)/);
    await selectNew(page, key);
    await expect(page.locator('[data-testid="desk-case"] button', {hasText: /write a reason|Monitor this idea/})).toHaveCount(0);
    // the old suite read the case's whole text, the cards' details too: open the Decision card's details here
    const dec = await caseCard(page, 'decision');
    if (await dec.locator('[data-card-more]').count()) await dec.locator('[data-card-more]').first().click();
    const text = `${await page.getByTestId('react-desk').textContent()} ${(await page.locator('.ui-drawer[data-open="true"]').allTextContents()).join(' ')}`;
    if (await page.locator('.ui-drawer[data-open="true"]').count()) await page.keyboard.press('Escape');
    expect(text).toMatch(why);
    expect(text).not.toMatch(/allow_override is off|Approve needs a reason/i);
  }
});

// ── desk-reramp-ui (T-886 §8), the checks about what the trader reads: key facts on screen, state lines, formats, safety ─
async function monitorWith(flag: string | null, edit?: (m: Record<string, any>) => void) {
  if (flag) await fetch(`${fx.base}/__fixture/${flag}?on=1`);
  try {
    const m = await (await fetch(`${fx.base}/api/orchestrator/monitor?mode=live&view=desk`)).json();
    if (edit) edit(m);
    return m;
  } finally { if (flag) await fetch(`${fx.base}/__fixture/${flag}?on=0`); }
}
async function openWithMonitor(page: Page, m: unknown) {
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? m : undefined)});
  await readyNew(page);
}

for (const [w, h] of [[1280, 720], [1366, 768], [1920, 1080]] as const) {
  test(`desk-reramp R1: at ${w}x${h} the case header shows the contract, side, status and levels inside the screen, never scrolled away`, async ({page}) => {
    await page.setViewportSize({width: w, height: h});
    await openNew(page, fx);
    await readyNew(page);
    for (const key of ['q:25100', 'pos:p3', 'wait:w1']) {
      await selectNew(page, key);
      const bad = await page.evaluate(names => names.map(name => {
        const n = document.querySelector(`[data-testid="desk-case"] [data-field="${name}"]`);
        if (!n) return `${name} missing`;
        const r = n.getBoundingClientRect();
        if (!(n.textContent || '').trim() || r.width <= 0 || r.height <= 0) return `${name} empty`;
        if (r.left < 0 || r.right > innerWidth + 1 || r.top < 0 || r.bottom > innerHeight) return `${name} outside the screen`;
        return null;
      }).filter(Boolean), ['instrument', 'direction', 'status', 'entry', 'stop', 'target']);
      expect(bad, key).toEqual([]);
    }
    await selectNew(page, 'q:25100');
    const levels = page.getByTestId('case-levels');
    await expect(levels.locator('[data-field="entry"]')).toContainText('100.00');
    await expect(levels.locator('[data-field="stop"]')).toContainText('80.00');
    await expect(levels.locator('[data-field="target"]').first()).toContainText('130.00');
    await expect(levels).toContainText('150.00');
    await expect(page.getByTestId('desk-case')).toContainText('−₹1,300');
  });
}

test('desk-reramp R7: money and percent formats; stale prices say "⏸ Prices STALE 46 min" over the case and on the open trade', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  await expect(await caseCard(page, 'risk')).toContainText('₹1,433');
  // the old suite read the Evidence card's whole text (its details too): open them
  const ev = await caseCard(page, 'evidence');
  if (await ev.locator('[data-card-more]').count()) await ev.locator('[data-card-more]').first().click();
  await expect.poll(async () => `${await ev.textContent()} ${(await page.locator('.ui-drawer[data-open="true"]').allTextContents()).join(' ')}`).toContain('0.5%');
  await page.close();
  const stale = await page.context().newPage();
  await openWithMonitor(stale, await monitorWith('t589'));
  await expect(stale.getByTestId('desk-state-stale')).toContainText(/^⏸ Prices STALE 46 min \(limit [^)]+\) · stop\/target alerts paused$/);
  await expect(stale.getByTestId('desk-state-stale')).toHaveAttribute('title', /stops and targets are not watched/);
  await selectNew(stale, 'pos:p3');
  await expect(stale.locator('[data-testid="desk-case"] [data-field="age"]')).toContainText('STALE · 46 min');
});

test('desk-reramp: option quotes unavailable and positions unknown are one line each, urgent first, never read as "no positions"', async ({page}) => {
  const m = await monitorWith(null, x => { x.quote_feed = {state: 'UNAVAILABLE', detail: 'SIMULATED Kite quotes down'}; x.active = null; x.active_reason = 'SIMULATED tracker down'; });
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? m : undefined)});
  await page.waitForSelector('[data-testid="react-desk"] [data-testid="desk-row"]', {timeout: 30_000});
  const tracker = page.getByTestId('desk-state-tracker'), quotes = page.getByTestId('desk-state-quotes');
  await expect(tracker).toContainText(/^Positions UNKNOWN since \d\d:\d\d: Trade Tracker unavailable \(SIMULATED tracker down\)\.$/);
  await expect(quotes).toContainText('Option quotes unavailable: SIMULATED Kite quotes down.');
  await expect(quotes).toContainText('nothing is approved or ordered');
  const lines = await page.locator('[data-testid^="desk-state-"], [data-testid="desk-monitor-down"]').evaluateAll(ns => ns.map(n => n.getAttribute('data-testid')));
  expect(lines).toEqual(['desk-state-tracker', 'desk-state-quotes']);
  for (const asset of ['option', 'stock']) {   // T-2009: both sections say positions are unknown, never "no positions"
    await expect(page.locator(`[data-testid="desk-list"] [data-asset="${asset}"] section[data-lane="active"]`)).toContainText('Never read this as "no positions"');
  }
});

test('desk-reramp R11: a decision is recorded only (Monitor this idea posts once); no P&L, R or budget; no order button; a acknowledges', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'q:25100');
  const before = fx.posts.filter(x => x.path.endsWith('/25100/approve')).length;
  await page.locator('[data-testid="case-decision"] button', {hasText: /^Monitor this idea$/}).click();
  await expect.poll(() => fx.posts.filter(x => x.path.endsWith('/25100/approve')).length).toBe(before + 1);
  for (const key of ['q:25200', 'pick:1', 'obs:o1']) {
    const row = page.locator(`[data-testid="desk-row"][data-key="${key}"]`);
    if (!(await row.count())) continue;   // Watching rows live in Review › Watching (T-1348)
    await selectNew(page, key);
    await expect(page.locator('[data-testid="desk-case"] button', {hasText: /^Monitor this idea$|^Reject$/})).toHaveCount(0);
  }
  await selectNew(page, 'pos:p3');
  const text = await page.getByTestId('react-desk').innerText();
  expect(text).not.toMatch(/\b1R\b|1 R =|daily budget|risk percent/i);
  expect(text).not.toMatch(/P&L[^\n]*₹/i);
  const buttons = await page.locator('[data-testid="react-desk"] button').allTextContents();
  expect(buttons.some(t => /^(buy|sell|exit|place|order)\b/i.test(t.trim()))).toBe(false);
  await page.locator('body').press('a');
  await expect.poll(() => fx.posts.some(x => x.path.endsWith('/alerts/ack') && x.key === 'al-crit')).toBe(true);
});

// ── desk-v2-cases.cjs (desk-v2-a/b/c) cases about the list and the case file's words ─────────────────────────────────
test('desk-v2 T-652: a bearish option idea is a long put, "BUY PE · bearish" on its row and case, entry above, T1 a profit; never SELL', async ({page}) => {
  await openWithMonitor(page, await monitorWith('t652'));
  const row = page.locator('[data-testid="desk-row"][data-key="q:PE652"]');
  await expect(row.locator('[data-field="side"]')).toHaveText('BUY PE · bearish');
  await expect(row.locator('[data-field="line2"]')).toHaveAttribute('title', /^BUY PE · bearish · /);
  expect(await row.textContent()).not.toMatch(/SELL/);
  await expect(page.locator('[data-testid="desk-row"][data-key="q:25100"] [data-field="side"]')).toHaveText('BUY CE · bullish');
  await expect(page.locator('[data-testid="desk-row"][data-key="wait:w1"] [data-field="line2"]')).toHaveText(/^BUY CE · bullish · triggered .* · monitoring since /);
  await selectNew(page, 'q:PE652');
  await expect(page.locator('[data-testid="desk-case"] [data-field="direction"]')).toContainText('▼');
  await expect(page.locator('[data-testid="desk-case"] [data-field="direction"]')).toContainText('BUY PE');
  expect(await page.getByTestId('desk-case').textContent()).not.toMatch(/SELL/);
  const idea = await caseCard(page, 'idea');
  if (await idea.locator('[data-card-more]').count()) await idea.locator('[data-card-more]').first().click();
  const ideaText = `${await idea.textContent()} ${(await page.locator('.ui-drawer[data-open="true"]').allTextContents()).join(' ')}`;
  expect(ideaText).toMatch(/BUY PE[ ,·]+bearish/);
  expect(ideaText).not.toMatch(/SELL|premium below|premium trades below/);
  await expect(page.getByTestId('case-levels')).toContainText('+₹1,950');   // Target 1 is a profit per lot ((130 − 100) × 65)
});

test('desk-v2 T-856: two pending events of one idea are one row, on the newest event, which counts the earlier one', async ({page}) => {
  await openWithMonitor(page, await monitorWith('dupidea'));
  await expect(page.locator('[data-testid="desk-row"][data-key="q:25100b"]')).toHaveCount(1);
  await expect(page.locator('[data-testid="desk-row"][data-key="q:25100"]')).toHaveCount(0);
  await expect(page.locator('[data-testid="desk-row"][data-key="q:25100b"]')).toContainText(/\+1 earlier event/);
});

test('desk-v2 T-863: an approaching idea is ONE waiting row naming the level it approaches, never 0.00', async ({page}) => {
  await fetch(`${fx.base}/__fixture/t612?on=1`);   // the /ideas list with the APPROACHING idea i-approach
  try {
    await openNew(page, fx);
    await readyNew(page);
    const near = page.locator('[data-testid="desk-list"] section[data-lane="watch"] [data-testid="watch-more"]');
    for (let i = 0; i < await near.count(); i++) {
      const button = near.nth(i);
      if ((await button.getAttribute('aria-expanded')) === 'false') await button.click();
    }
    const rows = page.locator('[data-testid="desk-list"] section[data-lane="watch"] [data-testid="desk-row"][data-key*="approach"]');
    await expect(rows).toHaveCount(1);
    await expect(rows).toHaveAttribute('data-key', 'appr:i-approach');
    await expect(rows).toContainText('trigger 1,840.00');
    expect(await rows.textContent()).not.toMatch(/(^|[^\d,.])0\.00|E 0\.00|SL 0\.00/);
  } finally { await fetch(`${fx.base}/__fixture/t612?on=0`); }
});

test('desk-v2 T-590: snooze, acknowledge and skip show at once (a failed acknowledge rolls back); Monitor this idea waits for the server', async ({page}) => {
  await fetch(`${fx.base}/__fixture/acks`);   // the fixture's default acks: another test on this worker may have acknowledged al-crit (the old case's resetAcks)
  await openNew(page, fx);
  await readyNew(page);
  const hold = () => { let release!: () => void; const p = new Promise<void>(r => { release = r; }); let seen!: () => void; const arrived = new Promise<void>(r => { seen = r; }); return {p, release, seen, arrived}; };
  const ack = hold(), bad = hold(), snooze = hold(), skip = hold(), approve = hold();
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/ack', async route => {
    const key = route.request().postDataJSON()?.key;
    if (key === 'al-act') { ack.seen(); await ack.p; return route.fulfill(json({ok: true})); }
    if (key === 'al-crit') { bad.seen(); await bad.p; return route.fulfill(json({detail: 'SIMULATED unavailable'}, 500)); }
    return route.fallback();
  });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/alerts/snooze', async route => { snooze.seen(); await snooze.p; return route.fulfill(json({ok: true})); });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/links/L1/skip**', async route => { skip.seen(); await skip.p; return route.fulfill(json({state: 'SKIPPED'})); });
  await page.route('**/mia-backend/orchestrator/api/orchestrator/inbox/25100/approve**', async route => { approve.seen(); await approve.p; return route.fulfill(json({status: 'APPROVED', link: null})); });
  const frame = () => page.evaluate(() => new Promise(requestAnimationFrame));
  try {
    await selectNew(page, 'pos:p5');
    const alert = await caseCard(page, 'alert');
    await alert.getByRole('button', {name: /^Snooze 5 min$/}).click();
    await snooze.arrived; await frame();
    await expect(alert).toContainText('Snoozed 5 min');   // before the server answers
    snooze.release();
    await alert.getByRole('button', {name: /^Acknowledge$/}).click();
    await ack.arrived; await frame();
    await expect(alert).toContainText('ACKNOWLEDGED');   // before the server answers
    ack.release();

    await selectNew(page, 'pos:p3');
    const crit = page.getByTestId('react-desk');   // the CRITICAL alert's Acknowledge is wherever the case shows it
    await crit.getByRole('button', {name: /^Acknowledge$/}).first().click();
    await bad.arrived; await frame();
    await expect(crit).toContainText(/ACKNOWLEDGED|Acknowledged/);   // shown at once ...
    bad.release();
    await expect(crit).toContainText('Acknowledge failed: SIMULATED unavailable');   // ... and rolled back on the server's error
    await expect(crit.getByRole('button', {name: /^Acknowledge$/}).first()).toBeVisible();
    await expect(page.locator('[data-testid="desk-row"][data-key="pos:p3"] [data-tier]').first()).not.toHaveAttribute('data-tier', 'acked');

    await selectNew(page, 'wait:w1');
    page.once('dialog', d => d.accept());
    const trade = await caseCard(page, 'trade');
    await trade.getByRole('button', {name: /^Skip$/}).click();
    await skip.arrived; await frame();
    await expect(trade).toContainText(/Skip · bookkeeping only/i);
    skip.release();

    await selectNew(page, 'q:25100');
    await page.locator('[data-testid="case-decision"] button', {hasText: /^Monitor this idea$/}).click();
    await approve.arrived; await frame();
    expect(await page.getByTestId('case-decision').textContent()).not.toMatch(/✓|APPROVED/);   // a decision waits for the server
    approve.release();
    await expect(page.getByTestId('case-decision')).toContainText('✓ APPROVED');
  } finally { ack.release(); bad.release(); snooze.release(); skip.release(); approve.release(); }
});

test('desk-v2 T-1061: an idea with a stored setup score shows it and one bar per part, an ordering aid (UNCALIBRATED weights named)', async ({page}) => {
  const parts = {total: 72.3, basis: 'ideas.yaml equity.setup_score (UNCALIBRATED weights)', parts: [
    {id: 'volume', label: 'Volume pace', points: 20, max: 30}, {id: 'trend', label: 'EMA20 > 50 > 200 in the trade direction', points: 25, max: 25},
    {id: 'rsi', label: 'RSI near its centre', points: 11.3, max: 15}, {id: 'proximity', label: 'Close to the trigger', points: 12, max: 20},
    {id: 'extreme', label: 'Near the long high', points: 4, max: 10}]};
  const ideas = await (await fetch(`${fx.base}/api/orchestrator/ideas?mode=live&limit=400&notified_only=true`)).json().catch(() => ({items: []}));
  const base = (ideas.items || []).length ? ideas.items : ['i-w1', 'i-25100', 'i-25150', 'i-25200', 'i-25250'].map(id => ({idea_id: id, status: 'ACTIVE', symbol: 'NIFTY', kind: 'OPTION', events: []}));
  const body = {...ideas, items: base.map((i: Record<string, unknown>) => ({...i, score: 72.3, score_parts: parts}))};
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/api/orchestrator/ideas') && u.searchParams.get('carry') === 'true' ? body : undefined)});
  await readyNew(page);
  let card: import('@playwright/test').Locator | null = null;
  for (const key of await page.locator('[data-testid="desk-list"] :is(section[data-lane="decide"], section[data-lane="watch"]) [data-testid="desk-row"]').evaluateAll(ns => ns.map(n => n.getAttribute('data-key') || '').slice(0, 12))) {
    await selectNew(page, key);
    if (await page.locator('[data-testid="react-desk"] article.ui-card[data-card="score"], [data-testid="react-desk"] .ui-card-more').count()) {
      const c = await caseCard(page, 'score');
      if (await c.count() && await c.getByTestId('score-card').count()) { card = c.getByTestId('score-card'); break; }
      if (await page.locator('.ui-drawer[data-open="true"]').count()) await page.keyboard.press('Escape');
    }
  }
  expect(card, 'an idea case shows the score card').not.toBeNull();
  await expect(card!).toContainText(/Ranking points 72\.3 of 100: an ordering aid, not a rating[\s\S]*Volume pace[\s\S]*20\.0 \/ 30[\s\S]*UNCALIBRATED/);
  await expect(card!.locator('[data-part]')).toHaveCount(5);
});
