import {test, expect, type Page} from './support/test';
import {FORBIDDEN_SOURCE} from '../../lib/ui-core/plain-words.js';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture} from './support/react-desk';

// T-1607 (10): more of the old Desk's browser suites (tests/e2e/desk-*-ui.cjs) ported check by check to the React Desk
// on the SAME SIMULATED fixture (tests/e2e/desk-fixture.cjs) and fixed clock (11:30 IST). Each test names its source.
// The old suites stay until the switch-over (t1574-react-desk-suites.spec.ts has the first ones).

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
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
  await expect(chip(page)).toHaveText('Chased ₹643/lot');
  await expect(chip(page)).toHaveAttribute('data-tone', 'act');
  for (const want of ['Live buy price ₹134.00 is ₹12.85 past MIA\'s entry ₹121.15', '₹643 per lot', '60% of the way to T1',
    'reward:risk from here 0.25 to T1, 0.76 to T2 (MIA\'s stop)', 'Advisory — nothing is blocked']) await expect(note(page)).toContainText(want);
  expect(await note(page).textContent()).not.toMatch(/points?\b/i);   // rupees, not points
  // a label only: the decision is still offered (never a gate, D-006)
  await expect(page.locator('[data-testid="case-decision"] button', {hasText: /^(Track this trade|Approve)$/})).toHaveCount(1);
  const r = await note(page).boundingBox();
  expect(r && r.y >= 0 && r.y + r.height <= 768, `note on screen: ${JSON.stringify(r)}`).toBe(true);
});

test('desk-chase-warning: a stale quote says "Price 1 min old", never a fresh-looking chase figure; not amber', async ({page}) => {
  await withChase(page, 'STALE');
  await selectNew(page, 'q:25100');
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
