import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {mockShell} from './support/shell-fixtures';

// T-1594 (owner 24 Oct 2026: "keep the previous day contract till next morning so we can analyze all alerts post market
// hours; user can also provide input on which worked and which failed"). Research › Day review on SIMULATED data with a
// fixed clock (Research › Paper › Day review, /research?tab=paper&view=day-review). Fails on the old page: there was no Day review, a lapsed or held card was gone after the close and
// nothing took the owner's verdict. FUNCTIONAL: every card of the session (approved, held, expired, take with care,
// watch only) with its paper outcome after costs; a mark is sent through the write proxy and stays after a reload; the
// details and a note are in the drawer. UX: the cards you have not marked come first, the review is open from the close
// until the next session's 09:00 and in history after, nothing scrolls the page and no card scrolls inside.
const SESSION = '2026-10-23';                                   // Fri; the next session is Mon 26 Oct
const AFTER_CLOSE = new Date('2026-10-23T16:10:00+05:30');
const NEXT_0830 = new Date('2026-10-26T08:30:00+05:30');
const NEXT_0915 = new Date('2026-10-26T09:15:00+05:30');
const TAGS = {entry_too_late: 'Entry too late', stop_too_tight: 'Stop too tight', target_too_far: 'Target too far', hard_to_exit: 'Hard to exit',
  against_trend: 'Against the trend', news: 'News', other: 'Other'};
const VERDICTS = {worked: 'Worked', did_not_work: 'Did not work', right_to_skip: 'Right to skip'};
const GROUPS = {target: 'Reached target 1', stop: 'Stopped out', other_exit: 'Closed without target or stop', open: 'Still open (carried)', not_triggered: 'Entry price never reached'};
const gate = (name: string, verdict: string, words: string) => ({gate: name.toLowerCase(), name, verdict, words});
const outcome = (group: string, net: number | null, extra = {}) => ({group, words: (GROUPS as any)[group], code: group, target_reached: group === 'target', stop_reached: group === 'stop',
  entry: group === 'not_triggered' ? null : 120, entry_basis: 'ALERT_QUOTE', exit: net === null ? null : 120 + net / 75, exit_basis: 'CANDLE',
  max_favourable_r: 1.4, max_adverse_r: -0.6, max_favourable_points: 16.8, max_adverse_points: -7.2,
  net_rupees_1_lot: net, costs_rupees_1_lot: net === null ? null : 62, basis: 'PAPER_LEDGER', basis_words: 'nightly paper ledger (1 lot, net after costs)', label: 'PAPER / SIMULATED', ...extra});
const card = (id: string, contract: string, state: string, words: string, time: string, out: object, family = 'STAGED_BREAKOUT') => ({
  idea_id: id, contract, symbol: contract.slice(0, 5), direction: contract.endsWith('PE') ? 'PE (down)' : 'CE (up)', family, time: `${SESSION}T${time}:00+05:30`,
  state, state_words: words, levels: {entry: 120, stop: 108, targets: [140, 150]}, outcome: out, own_trade: null, feedback: null,
  gates: [gate('Backtest', 'HOLD', 'this family lost money after costs in testing'), gate('Live quote when shown', 'OK', 'OK · spread 1.2 %')]});
const CARDS = [
  card('WIN', 'NIFTY26OCT25200CE', 'approved', 'You approved', '10:15', outcome('target', 1210)),
  card('HELD', 'AXISBANK26OCT1200PE', 'held', 'Watch only: backtest says this loses', '11:05', outcome('stop', -840), 'INTRADAY_BREAKDOWN'),
  card('LAPSE', 'RELIANCE26OCT1400CE', 'expired', 'Expired before you decided', '12:40', outcome('other_exit', -95)),
  card('THIN', 'IEX26OCT107PE', 'take_with_care', 'Watch only: hard to exit', '13:20', outcome('stop', -410), 'INTRADAY_BREAKDOWN'),
  card('WATCH', 'TCS26OCT4100CE', 'watch_only', 'Watch only', '14:05', outcome('not_triggered', null, {basis: 'NONE', basis_words: 'never entered: no trade to price'})),
];

async function open(page: Page, now: Date, {size = LAYOUT.viewports.laptop, path = '/research?tab=paper&view=day-review', holdSave = false} = {}) {
  const marks = new Map<string, any>();
  const posts: any[] = [];
  let releaseHeldSave: (() => void) | null = null;
  const heldSave = holdSave ? new Promise<void>(resolve => { releaseHeldSave = resolve; }) : null;
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(now);
  await mockShell(page, {session: {mode: 'LIVE', session: 'CLOSED', trading_day: true, label: 'Closed'}});
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});
  const body = () => {
    const cards = CARDS.map(c => ({...c, feedback: marks.get(c.idea_id) || null}));
    cards[0].bar_source = 'RECORDED_LIVE';
    return {status: 'OK', schema: 'day_review/1', label: 'PAPER / SIMULATED outcomes · your own review', note: 'PAPER / SIMULATED (fixture)', session: SESSION,
      as_of: now.toISOString(), verdicts: VERDICTS, tags: TAGS, groups: GROUPS, outcome_basis: 'the nightly paper ledger (1 lot each, net after costs)', ledger_built_at: '2026-10-23T16:45:00+05:30',
      period: {opens_at: `${SESSION}T15:40:00+05:30`, closes_at: '2026-10-26T09:00:00+05:30', next_session: '2026-10-26'},
      period_state: 'OPEN', previous_session: '2026-10-22', later_session: null,
      counts: {cards: cards.length, paper_net_rupees_1_lot: -135, paper_priced: 4}, cards,
      bar_sources: {symbols: {NIFTY: {source: 'RECORDED_LIVE', words: 'recorded live, not exchange history'}}}};
  };
  await page.route(u => u.pathname.endsWith('/api/ideas/day-review'), route => route.fulfill(json(body())));
  await page.route(u => u.pathname.endsWith('/day-review/feedback'), async route => {
    const sent = route.request().postDataJSON();
    posts.push({url: route.request().url(), method: route.request().method(), body: sent});
    const saved = {...sent, by: 'owner', at: now.toISOString(), revision: (marks.get(sent.idea_id)?.revision || 0) + 1};
    marks.set(sent.idea_id, saved);
    if (heldSave && sent.note) await heldSave;
    return route.fulfill(json({ok: true, feedback: saved}));
  });
  await page.route(u => u.pathname.endsWith('/api/ideas/paper-ledger'), route => route.fulfill(json({status: 'OK', kind: 'LIVE', live_rows: 4, min_n: 30, cells: [], runs: [], sessions: [SESSION]})));
  await page.goto(path);
  if (path.includes('day-review')) await expect(page.locator('[data-review-card]')).toHaveCount(CARDS.length, {timeout: 30_000});
  return {posts, releaseHeldSave: () => releaseHeldSave?.()};
}

const order = (page: Page) => page.locator('[data-review-card]').evaluateAll(els => els.map(e => (e as HTMLElement).dataset.reviewCard));
const facts = (page: Page) => page.evaluate(() => ({
  pageScrolls: document.scrollingElement!.scrollHeight > innerHeight + 1,
  cardScrolls: [...document.querySelectorAll<HTMLElement>('[data-review-card]')].filter(e => e.scrollHeight > e.clientHeight + 1).map(e => e.dataset.reviewCard),
}));

test('T-1594 after the close: every card of the session with its outcome after costs; a mark is saved and stays', async ({page}) => {
  const {posts} = await open(page, AFTER_CLOSE);
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Paper', exact: true})).toHaveAttribute('aria-current', 'page');
  const period = page.getByTestId('day-review-period');
  await expect(period).toHaveAttribute('data-period', 'open');
  await expect(period).toContainText('OPEN FOR REVIEW');
  await expect(period).toContainText('09:00');
  // every kind of card is there, in words
  await expect(page.locator('[data-review-card="HELD"]')).toContainText('Watch only: backtest says this loses');
  await expect(page.locator('[data-review-card="THIN"]')).toContainText('Watch only: hard to exit');
  await expect(page.locator('[data-review-card="LAPSE"]')).toContainText('Expired before you decided');
  await expect(page.locator('[data-review-card="WATCH"]')).toContainText('Watch only');
  await expect(page.locator('[data-review-card="WATCH"]')).toContainText('Entry price never reached · no trade to price');
  // T-2491: the marks by family are a small table (family | cards | worked | did not | right to skip)
  await expect(page.getByTestId('day-review-families').locator('tr', {hasText: 'Intraday breakdown'}).locator('td').first()).toHaveText('2');
  await expect(page.locator('[data-review-card="HELD"]')).toContainText('−₹840 per lot after costs');
  await expect(page.locator('[data-review-card="WIN"]')).toContainText('+₹1,210 per lot after costs');
  await expect(page.locator('[data-kpi="review"]')).toContainText('5');
  await expect(page.locator('[data-kpi="net"]')).toContainText('−₹135');
  // the group's section (T-2491: the result bar and the day's story carry data-group too)
  await expect(page.locator('section[data-group="stop"]')).toContainText('Stopped out');
  // Stopped out: HELD (11:05) then THIN (13:20); marking HELD moves it after THIN (the ones you have not marked first)
  expect((await order(page)).filter(id => id === 'HELD' || id === 'THIN')).toEqual(['HELD', 'THIN']);
  const held = page.locator('[data-review-card="HELD"]');
  await held.getByRole('button', {name: 'Stop too tight'}).click();       // a tag before the verdict is kept until it
  expect(posts).toHaveLength(0);
  await held.getByRole('button', {name: 'Did not work'}).click();
  await expect(held).toHaveAttribute('data-reviewed', 'yes');
  await expect(held.getByTestId('review-saved')).toContainText('Marked: Did not work · Stop too tight');
  expect(posts).toHaveLength(1);
  expect(posts[0].method).toBe('POST');
  expect(posts[0].body).toEqual({session: SESSION, idea_id: 'HELD', verdict: 'did_not_work', tags: ['stop_too_tight'], note: null});
  await expect(page.locator('[data-kpi="review"]')).toContainText('4');
  await expect(page.locator('[data-kpi="failed"]')).toContainText('1');
  expect((await order(page)).filter(id => id === 'HELD' || id === 'THIN')).toEqual(['THIN', 'HELD']);
  // a mark is editable: another tag on a marked card is saved at once
  await held.getByRole('button', {name: 'Against the trend'}).click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1].body.tags).toEqual(['stop_too_tight', 'against_trend']);
  await page.reload();
  await expect(page.locator('[data-review-card="HELD"]')).toHaveAttribute('data-reviewed', 'yes', {timeout: 30_000});
  await expect(page.locator('[data-review-card="HELD"] [data-tag="against_trend"]')).toHaveAttribute('aria-pressed', 'true');
  const f = await facts(page);
  expect(f.pageScrolls, 'nothing scrolls the page').toBe(false);
  expect(f.cardScrolls, 'no card scrolls inside').toEqual([]);
});

test('T-1907 Day Review names our live recording clearly and separates it from Kite exchange history', async ({page}) => {
  await open(page, AFTER_CLOSE);
  await page.locator('[data-review-card="WIN"] > button').click();
  await expect(page.getByTestId('day-review-facts')).toContainText("MarketMind's own recording from a live session · not Kite exchange history");
  await expect(page.getByTestId('day-review-facts')).not.toContainText('RECORDED_LIVE');
});

test('T-1594 the details and a note are in the drawer', async ({page}) => {
  const {posts, releaseHeldSave} = await open(page, AFTER_CLOSE, {holdSave: true});
  const lapse = page.locator('[data-review-card="LAPSE"]');
  await lapse.getByRole('button', {name: 'Right to skip'}).click();
  await expect(lapse).toHaveAttribute('data-reviewed', 'yes');
  await lapse.getByRole('button', {name: /RELIANCE26OCT1400CE/}).click();
  const drawer = page.locator('.ui-drawer');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.getByTestId('day-review-gates')).toContainText('this family lost money after costs in testing');
  await expect(drawer.getByTestId('day-review-outcome')).toContainText('Net per lot after costs');
  await expect(drawer.getByTestId('day-review-outcome')).toContainText('+16.80 pts');
  // T-2642 Part 8: the one provenance vocabulary (lib/ui-core/provenance.js PAPER_OUTCOME) replaced "PAPER / SIMULATED"
  await expect(drawer).toContainText('LIVE-DATA PAPER OUTCOME');
  await drawer.getByRole('textbox', {name: /Your note/}).fill('news at 12:30 reversed it');
  const save = drawer.getByRole('button', {name: 'Save note'});
  await save.click();
  await expect(drawer.getByRole('button', {name: 'Saving…'})).toBeDisabled();
  releaseHeldSave();
  await expect(drawer.getByRole('status').last()).toContainText('Note saved.');
  await expect(drawer.getByRole('button', {name: 'Save note'})).toBeEnabled();
  expect(posts.at(-1).body).toEqual({session: SESSION, idea_id: 'LAPSE', verdict: 'right_to_skip', tags: [], note: 'news at 12:30 reversed it'});
});

test('T-1594 next morning 08:30 the session is still open for review; at the next session 09:15 it is in history', async ({page}) => {
  await open(page, NEXT_0830);
  await expect(page.getByTestId('day-review-period')).toHaveAttribute('data-period', 'open');
  await expect(page.locator('[data-review-card="HELD"]')).toBeVisible();
  await page.clock.setFixedTime(NEXT_0915);
  await page.reload();
  await expect(page.locator('[data-review-card]')).toHaveCount(CARDS.length, {timeout: 30_000});
  const period = page.getByTestId('day-review-period');
  await expect(period).toHaveAttribute('data-period', 'history');
  await expect(period).toContainText('HISTORY');
  await expect(period).toContainText('marks can still be changed');
  await expect(page.locator('[data-kpi="review"]')).toContainText('in history');
  await expect(page.getByTestId('day-review-earlier')).toHaveAttribute('href', '/research?tab=paper&view=day-review&session=2026-10-22');
  expect((await facts(page)).pageScrolls).toBe(false);
});

test('T-1594 Research › Paper links to the Day review and back', async ({page}) => {
  await open(page, AFTER_CLOSE, {path: '/research?tab=paper'});
  await page.getByTestId('day-review-link').click();
  await expect(page).toHaveURL(/\/paper-ledger\?view=day-review$/);
  await expect(page.locator('[data-review-card]')).toHaveCount(CARDS.length, {timeout: 30_000});
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Paper', exact: true})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('day-review-scores')).toHaveAttribute('href', '/research?tab=paper');
});

// T-1951: on a phone (touch, 360x780) every control of a review card is a 44 px touch target inside the screen width.
test.describe('T-1951 phone touch targets', () => {
  test.use({hasTouch: true, isMobile: true});
  test('T-1951 review card marks, tags and title are 44 px touch targets at 360x780', async ({page}) => {
    await open(page, AFTER_CLOSE, {size: {w: 360, h: 780}});
    const boxes = await page.locator('[data-review-card] button').evaluateAll(els => els.map(e => {
      const r = e.getBoundingClientRect();
      return {name: (e.textContent || '').trim().slice(0, 30), w: r.width, h: r.height, left: r.left, right: r.right};
    }));
    expect(boxes.length).toBeGreaterThan(CARDS.length * 3);
    expect(boxes.filter(b => b.h < 44 || b.w < 44)).toEqual([]);
    expect(boxes.filter(b => b.left < 0 || b.right > 360)).toEqual([]);
  });
});
