import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';

// T-977: the Trades page trade review shows how the owner's own orders met the book (placement to fill, the limit against
// the best bid / ask at placement, a cancelled attempt) and the Tracker's lesson line, plus the range's exit-wait pattern.
// Every backend body is a SIMULATED fixture in the Tracker's closed-trades shape (trade_tracker/order_history.py), shaped
// like the IEX OCT 107 PE exit of Fri 16 Oct 2026; the clock is fixed to that Friday after the close. The catch-all
// refuses anything unmocked. On the old page every test fails: no execution block, no lesson, no pattern line.
test.use({channel: process.platform === 'win32' ? 'msedge' : undefined});

const NOW = new Date('2026-10-16T16:10:00+05:30');
const at = (hms: string) => `2026-10-16T${hms}+05:30`;
const LESSON = 'Your sell sat ₹0.06 above the best buyer in a contract that traded 13 lots all day; it waited 58 s. '
  + 'It followed 1 cancelled attempt; 3 min 46 s from the first placement to the fill.';
const ENTRY_LESSON = 'Your buy sat ₹0.14 below the best seller in a contract that traded 13 lots all day; it waited 3 min 37 s.';
const liquidity = {day_lots: 13, final: true, band: 'THIN', thin_below_lots: 100, as_of: at('15:29:50'), band_basis: 'fixture'};
const EXECUTION = {
  status: 'AVAILABLE', reason: null, lesson: LESSON, entry_lesson: ENTRY_LESSON,
  basis: 'Kite order history (read-only) + the Orchestrator\'s recorded quote tape at placement; no depth is recorded. Facts about execution, not advice.',
  entries: [{side: 'BUY', order_type: 'LIMIT', product: 'NRML', placed_at: at('11:18:57'), filled_at: at('11:22:34'), wait_s: 217,
    limit_price: 2.31, final_price: 2.31, modifications: 0, book_at_placement: {bid: 2.39, ask: 2.45, recorded_at: at('11:18:40')},
    book_status: 'OK', vs_touch: {against: 'best ask', best: 2.45, gap: 0.14, resting: true, words: 'below the best seller'},
    cancelled_attempts: [], liquidity, lesson: ENTRY_LESSON}],
  exits: [{side: 'SELL', order_type: 'LIMIT', product: 'NRML', placed_at: at('12:06:58'), filled_at: at('12:07:56'), wait_s: 58,
    limit_price: 2.05, final_price: 2.05, modifications: 0, book_at_placement: {bid: 1.99, ask: 2.05, recorded_at: at('12:06:30')},
    book_status: 'OK', vs_touch: {against: 'best bid', best: 1.99, gap: 0.06, resting: true, words: 'above the best buyer'},
    cancelled_attempts: [{status: 'CANCELLED', placed_at: at('12:04:10'), ended_at: at('12:06:50'), price: 2.08, quantity: 4350}],
    wait_from_first_attempt_s: 226, liquidity, lesson: LESSON}],
};
const LEG = {
  id: 'T977-IEX', status: 'CLOSED', tradingsymbol: 'IEX26OCT107PE', name: 'IEX OCT 107 PE (fixture)', display_name: 'IEX OCT 107 PE (fixture)',
  underlying: 'IEX', option_type: 'PE', kind: 'OPTION', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 4350, lots: 1, lot_size: 4350,
  entry_at: at('11:22:34'), exit_at: at('12:07:56'), entry_price: 2.31, exit_price: 2.05, gross_pnl: -1131, net_pnl: -1180,
  gross_since_entry: -1131, net_since_entry: -1180, charges_since_entry: 49, outcome: 'NO_STOP_RECORDED', events: [], hold_minutes: 45.4,
  fills: [{time: at('11:22:34'), side: 'BUY', qty: 4350, price: 2.31, trade_id: 'f1', order_id: '1001', effect: 'OPEN'},
          {time: at('12:07:56'), side: 'SELL', qty: 4350, price: 2.05, trade_id: 'f2', order_id: '1003', effect: 'CLOSE'}],
  fill_count: 2, execution: EXECUTION,
};
const SUMMARY = {cut_s: 30, cut_basis: 'more than 30 s from placement to fill (a display count, not a rule)', exits: 4, waited_over_cut: 2,
  bands: [], legs_without_order_record: 0,
  text: 'Exits that waited more than 30 s: 2 of 4 (thin contracts 1 of 1, median 58 s; liquid contracts 1 of 3, median 12 s).'};
const POSITIONS = {as_of: at('16:05:00'), items: [], day: {realised: -1131, closed_gross: -1131, costs: 49, unrealised: 0, open_legs: 0, entries_today: 1},
  sync: {last_ok_sync_at: at('16:05:00'), last_sync_at: at('16:05:00'), last_sync_status: 'OK', market: 'OUTSIDE_SESSION_HOURS'}};

// T-1394 port (spec 6.3): the leg closed today is in Today's "Closed today" section; its review (execution facts, lessons,
// orders) is the drawer of the "Result and outcome" card (T-1472: the outcome card merged into the result card), opened
// from its title; the range pattern line is on
// Trades › History (the range lives there).
async function open(page: Page, trades: unknown, path = '/personal-trades') {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const base = new URL(BASE_URL);
  await page.route('**/*', async route => {
    const u = new URL(route.request().url());
    if (u.origin === base.origin && !u.pathname.startsWith('/mia-backend/') && (!u.pathname.startsWith('/api/') || u.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(u)) return route.fallback();
    return route.fulfill(json({detail: 'T-977 fixture: not mocked'}, 503));
  });
  await page.route('**/mia-backend/tracker/api/tracker/personal/positions*', route => route.fulfill(json(POSITIONS)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/trades*', route => route.fulfill(json(trades)));
  await page.route('**/mia-backend/tracker/api/tracker/personal/prices*', route => route.fulfill(json({items: [], quote: {state: 'MARKET_CLOSED', label: 'market closed (simulated)'}})));
  await page.route('**/mia-backend/orchestrator/api/orchestrator/risk-day*', route => route.fulfill(json({enforcement: 'ADVISORY', blocking: false, realised_net: -1180, open_risk: 0, used: 0, legs: []})));
  await page.goto(path);
  await page.getByTestId('trade-row').filter({hasText: 'IEX OCT 107 PE'}).click({timeout: 30_000});
}

const review = (page: Page) => page.locator('.ui-drawer[data-open="true"]');
async function openReview(page: Page) {
  await page.locator('[data-card="now"] .ui-card-title').click({timeout: 30_000});
  await expect(review(page).locator('.ui-drawer-title')).toHaveText('Result and outcome');
}

test('T-977 the trade review shows the exit lesson, the entry lesson and the orders against the book', async ({page}) => {
  await open(page, {items: [LEG], totals: null, execution_summary: SUMMARY});
  await openReview(page);
  const facts = review(page).getByTestId('execution-facts');
  await expect(facts).toBeVisible({timeout: 30_000});
  // FUNCTIONAL: the Tracker's facts, unchanged; UX: the lesson is the first thing in the review, not behind Details
  await expect(review(page).locator('[data-testid="execution-facts"] > *').first()).toHaveAttribute('data-testid', 'execution-lesson');
  await expect(page.getByTestId('execution-lesson')).toHaveText(`Exit: ${LESSON}`);
  await expect(page.getByTestId('execution-entry-lesson')).toHaveText(`Entry: ${ENTRY_LESSON}`);
  await facts.getByText('Details: orders and the book at placement').click();
  const rows = page.getByTestId('execution-table').locator('tbody tr');
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(1)).toContainText('Exit · SELL LIMIT');
  await expect(rows.nth(1)).toContainText('12:06:58');
  await expect(rows.nth(1)).toContainText('12:07:56');
  await expect(rows.nth(1)).toContainText('58 s');
  await expect(rows.nth(1)).toContainText('bid ₹1.99 / ask ₹2.05 · recorded 12:06:30');
  await expect(rows.nth(1)).toContainText('₹0.06 above the best buyer');
  await expect(rows.nth(1)).toContainText('cancelled ₹2.08 placed 12:04:10');
  await expect(rows.nth(1)).toContainText('13 lots all day · thin');
  await expect(rows.nth(0)).toContainText('3 min 37 s');
  const text = await review(page).innerText();
  expect(text).not.toMatch(/\b(you should|we recommend|buy this|sell this)\b/i);
});

test('T-977 the closed list shows the range pattern of exit waits by contract liquidity', async ({page}) => {
  await open(page, {items: [LEG], totals: null, execution_summary: SUMMARY}, '/personal-trades?tab=history');
  const line = page.getByTestId('exec-patterns');
  await expect(line).toHaveText(`Range · ${SUMMARY.text}`, {timeout: 30_000});
  await expect(line).toHaveAttribute('title', /display count, not a rule/);
});

test('T-977 a trade without order records says why instead of inventing facts', async ({page}) => {
  const bare = {...LEG, execution: {status: 'UNAVAILABLE', reason: 'no order record for this leg\'s fills', entries: [], exits: [], lesson: null}};
  await open(page, {items: [bare], totals: null, execution_summary: {...SUMMARY, text: 'No exit in this period has an order record yet.'}});
  await openReview(page);
  await expect(page.getByTestId('execution-unavailable')).toHaveText('Execution facts: not available (no order record for this leg\'s fills).', {timeout: 30_000});
  await expect(page.getByTestId('execution-lesson')).toHaveCount(0);
});
