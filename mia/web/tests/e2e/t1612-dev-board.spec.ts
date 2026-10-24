import {test, expect, type Page} from './support/test';
import {internalTokens} from '../../lib/ui-core/plain-words.js';

// T-1612 (owner 24 Oct 2026: "see if you can redesign the dev board to make it more meaningful than to just look like
// jira"): the Development page leads with what the work means for the owner. Behaviour on a SIMULATED board with a fixed
// clock (24 Oct 2026 12:00 IST): waiting on you (with the lead's recommendation), what changed for you by area, the next
// release, what is being built (stuck first), the flow Idea -> Building -> Built -> Live-checked with counts and ages,
// tickets by goal, the full searchable list, the Architecture view with its slot, one-click ticket links, plain words,
// no sideways scroll at the phone and the laptop sizes.
// T-1625: ages use the status dates the task database recorded (`dates` on each item); the ticket text is only the
// fallback when a date is unknown, and an undated ticket says "date unknown". Fails on the old page (a Jira-style column per status: none of
// these panels, views or flow exist there).
const NOW = new Date('2026-10-24T12:00:00+05:30');
const t = (id: string, state: string, title: string, extra: Record<string, unknown> = {}) => ({id, state, title, category: 'TASK', owner: 'Claude',
  reviewer: 'Codex', priority: 'P1', section: 'SIMULATED board', reported_status: state, scope: '', ...extra});
const ITEMS = [
  t('T-9001', 'DONE', 'Desk cards stopped shuffling on every quote', {reported_status: 'DONE; verified 23 Oct live'}),
  t('T-9002', 'DONE', 'Chart candles load from the cache', {reported_status: 'DONE; verified 22 Oct live'}),
  // the text mentions 23 Oct, but the recorded live-check day is 2 Oct: not "changed for you" (T-1625)
  t('T-9003', 'DONE', 'Old option strike fix', {reported_status: 'DONE; verified 23 Oct again', dates: {created: '2026-09-28', done: '2026-10-02'}}),
  t('T-9004', 'IN REVIEW', 'Options strike list opens faster', {reported_status: 'IN REVIEW; merged 22 Oct (next release)'}),
  t('T-9005', 'IN REVIEW', 'Trades journal import keeps the fees', {reported_status: 'IN REVIEW; deployed 23 Oct, live check pending'}),
  // started 15 Oct by the record although the text's latest date is 22 Oct: stuck for 9 days (T-1625)
  t('T-9006', 'IN PROGRESS', 'Desk alert evidence for every approvable idea', {scope: 'Owner 22 Oct asked again', dates: {created: '2026-10-14', started: '2026-10-15'}}),
  t('T-9007', 'IN PROGRESS', 'Backtest replay runs twice as fast', {reported_status: 'IN PROGRESS 24 Oct'}),
  t('T-9008', 'TODO', 'Delete the duplicate news copies (T-1451)', {scope: 'Raised by the lead'}),   // no date anywhere
  t('T-9009', 'TODO', 'Decide: raise the paper-cost spread to the measured value', {owner: 'User', scope: 'Raised 23 Oct. Recommend: raise it, the paper ledger looks too good'}),
  {id: 'D-90', state: 'UNKNOWN', category: 'DECISION', title: 'Renew Kite Connect. Recommend: renew now', owner: 'User', reviewer: '', section: 'Decisions', reported_status: 'PENDING since 18 Oct', scope: ''},
];
const BOARD = {items: ITEMS, task_count: 9, done_count: 3, source: 'SIMULATED board', updated_at: '2026-10-24T06:00:00Z', completion_basis: 'fixture'};

async function open(page: Page, path = '/development', board: object = BOARD) {
  await page.clock.setFixedTime(NOW);
  await page.route('**/development/board', route => route.fulfill({json: board}));
  await page.goto(path);
  await expect(page.getByRole('heading', {name: 'Development board', level: 1})).toBeAttached();
  return page.locator('main[data-development-board]');
}

test('T-1612 first view: waiting on you, what changed, next release and being built, above the flow', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const root = await open(page);
  await expect(root.getByRole('tab', {name: /For you/})).toHaveAttribute('aria-selected', 'true');

  const waiting = root.locator('[data-panel="waiting"]');
  await expect(waiting.getByRole('heading', {name: 'Waiting on you'})).toBeVisible();
  // decisions first, oldest first; the lead's recommendation is under each; "Decide:" and ticket codes are not shown
  await expect(waiting.locator('[data-ticket]')).toHaveCount(2);
  await expect(waiting.locator('[data-ticket]').first()).toHaveAttribute('data-ticket', 'D-90');
  await expect(waiting.locator('[data-ticket="D-90"]')).toContainText('Recommended: Renew now');
  await expect(waiting.locator('[data-ticket="T-9009"]')).toContainText('Raise the paper-cost spread to the measured value');
  await expect(waiting.locator('[data-ticket="T-9009"]')).toContainText('Recommended: Raise it, the paper ledger looks too good');
  await expect(waiting.locator('[data-ticket="T-9009"]')).not.toContainText('Decide:');

  // what changed for you: only this week's live checks, grouped by area (the 2 Oct one is not "changed for you")
  const changed = root.locator('[data-panel="changed"]');
  await expect(changed.locator('[data-group]')).toHaveCount(2);
  await expect(changed.locator('[data-group="Desk"]')).toContainText('Desk cards stopped shuffling on every quote');
  await expect(changed.locator('[data-group="Charts"]')).toContainText('Chart candles load from the cache');
  await expect(changed).not.toContainText('Old option strike fix');

  const release = root.locator('[data-panel="release"]');
  await expect(release).toContainText('1 of them say they are already deployed');
  await expect(release.locator('[data-ticket]')).toHaveCount(2);

  // being built: the stuck one (no progress noted for 9 days) first, said in words
  const building = root.locator('[data-panel="building"] [data-ticket]');
  await expect(building).toHaveCount(2);
  await expect(building.first()).toHaveAttribute('data-ticket', 'T-9006');
  await expect(building.first().locator('[data-stuck-tag]')).toHaveText('Stuck');
  await expect(building.first()).toContainText('9 days');
  await expect(building.first().locator('[data-date-source="recorded"]')).toHaveAttribute('title', 'Building since 15 Oct');

  // the flow with counts and the oldest age per stage
  const flow = root.getByTestId('dev-flow');
  await expect(flow.locator('li')).toHaveText([/Idea\s*2/, /Building\s*2[\s\S]*1 stuck/, /Built\s*2/, /Live-checked\s*3/]);
  await expect(flow.locator('[data-stage="live"]')).toContainText('oldest 22 days');

  // plain words everywhere on the view; ticket ids only as small links
  expect(internalTokens(await root.innerText())).toEqual([]);
  await expect(root).not.toContainText('T-1451');
  await expect(root.getByRole('link', {name: 'Ticket T-9006'})).toHaveText('T-9006');
});

test('T-1612 one click opens a ticket, and a ticket link reopens it', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const root = await open(page);
  await root.locator('[data-panel="waiting"]').getByRole('button', {name: /Raise the paper-cost spread/}).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(/raise the paper-cost spread to the measured value/i);
  await expect(dialog).toContainText('ticket T-9009');
  await expect(page).toHaveURL(/[?&]ticket=T-9009/);
  await dialog.locator('[data-drawer-close]').click();   // T-1666: the task is in the app's one drawer
  await expect(dialog).toHaveCount(0);
  await expect(page).not.toHaveURL(/ticket=/);
  await page.goto('/development?ticket=D-90');
  await expect(page.getByRole('dialog')).toContainText('Renew Kite Connect');
});

test('T-1612 a flow stage opens the full list on that stage; the list is searchable', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const root = await open(page);
  await root.getByTestId('dev-flow').locator('[data-stage="building"] button').click();
  const list = root.getByTestId('dev-list');
  await expect(root.getByRole('tab', {name: 'All tickets'})).toHaveAttribute('aria-selected', 'true');
  await expect(list.locator('[data-ticket]')).toHaveCount(2);
  await list.getByLabel('Stage').selectOption('All');
  await expect(list.locator('[data-ticket]')).toHaveCount(9);
  await list.getByLabel('Search tasks').fill('journal');
  await expect(list.locator('[data-ticket]')).toHaveCount(1);
  await expect(list.locator('[data-ticket]')).toContainText('Trades journal import keeps the fees');
  await list.getByLabel('Search tasks').fill('T-9008');
  await expect(list.locator('[data-ticket="T-9008"]')).toContainText('Delete the duplicate news copies');
  // T-1625: a ticket with no recorded date and none in its text says so in words
  await expect(list.locator('[data-ticket="T-9008"]')).toContainText('date unknown');
});

test('T-1612 by goal: tickets grouped by what they are for, stuck goals first', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const root = await open(page);
  await root.getByRole('tab', {name: 'By goal'}).click();
  const goals = root.getByTestId('dev-goals').locator('[data-goal]');
  await expect(goals.first()).toHaveAttribute('data-goal', 'Approvable alerts');
  await expect(goals.first()).toContainText('1 stuck');
  await expect(root.locator('[data-goal="Clean-up"]')).toContainText('Delete the duplicate news copies');
  await expect(root.locator('[data-goal="Faster pages"]')).toContainText('Options strike list opens faster');
});

test('T-1612 Architecture view: target diagrams, then the five current drawings and the plain-words parts list', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const root = await open(page, '/development?view=architecture');
  await expect(root.getByRole('tab', {name: 'Architecture'})).toHaveAttribute('aria-selected', 'true');
  await expect(root.getByTestId('dev-architecture').getByRole('link', {name: '1 System'})).toHaveAttribute('href', '/architecture/01-system-architecture.png');
  // T-1611's view, mounted here: the generated architecture.json the app serves (repository files, not live data)
  const view = root.getByTestId('architecture-view');
  for (const id of ['1-containers', '2-market-data-flow', '3-stores', '4-batches', '5-environments'])
    await expect(view.getByTestId(`arch-${id}`).locator('svg')).toBeVisible();
  const parts = view.getByTestId('arch-parts');
  await expect(parts.getByRole('heading', {name: 'What each part does'})).toBeVisible();
  expect(await parts.locator('[data-testid^="arch-part-"]').count()).toBeGreaterThan(3);
  await expect(parts.locator('[data-testid^="arch-part-"]').first()).toContainText('If it restarts:');
  expect(internalTokens(await parts.innerText())).toEqual([]);
});

test('T-1612 an unavailable board says so and the views still open', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(NOW);
  await page.route('**/development/board', route => route.fulfill({status: 503, json: {detail: 'Shared task sheet unavailable'}}));
  await page.goto('/development');
  const root = page.locator('main[data-development-board]');
  await expect(root.getByRole('alert')).toContainText('Development board unavailable');
  await root.getByRole('tab', {name: 'Architecture'}).click();
  await expect(root.getByTestId('dev-architecture')).toBeVisible();
});

for (const [width, height] of [[390, 844], [1366, 768], [1673, 908]] as const) {
  test(`T-1612 readable at ${width}x${height}: no sideways scroll, cards never scroll inside, the laptop page fits the screen`, async ({page}) => {
    await page.setViewportSize({width, height});
    const many = [...ITEMS, ...Array.from({length: 30}, (_, i) => t(`T-95${String(i).padStart(2, '0')}`, 'IN PROGRESS', `Desk work item ${i + 1}`, {reported_status: 'IN PROGRESS 24 Oct'}))];
    const root = await open(page, '/development', {...BOARD, items: many});
    await expect(root.locator('[data-panel="building"]')).toContainText('Show 27 more');
    const m = await page.evaluate(() => {
      const panels = [...document.querySelectorAll('[data-panel]')] as HTMLElement[];
      return {docW: document.documentElement.scrollWidth, docH: document.documentElement.scrollHeight,
        innerScroll: panels.filter(p => p.scrollHeight > p.clientHeight + 1 && getComputedStyle(p).overflowY !== 'visible').length};
    });
    expect(m.docW, 'no sideways scroll').toBeLessThanOrEqual(width + 1);
    expect(m.innerScroll, 'no card scrolls inside').toBe(0);
    if (width >= 1366) expect(m.docH, 'the laptop page scrolls inside its view, never the document').toBeLessThanOrEqual(height + 1);
    // The header line, About and Refresh share one row at every width (the long phone line wrapped About and dropped
    // the tabs ~31 px on load: CLS 0.51 at 390x844, T-452). The full line stays readable on the phone as a tooltip.
    const head = await root.locator('header').first().evaluate(header => {
      const top = (el: Element | null) => el ? Math.round(el.getBoundingClientRect().top + el.getBoundingClientRect().height / 2) : null;
      const meta = [...header.querySelectorAll('span')].find(s => /stuck/.test(s.textContent || '') && s.getBoundingClientRect().width > 0) || null;
      return {meta: top(meta), about: top(header.querySelector('summary')), refresh: top(header.querySelector('button')), text: meta?.textContent || ''};
    });
    expect(head.text, 'the header line says what waits on you').toMatch(/2 waiting[\s\S]*1 stuck/);
    expect(Math.abs((head.about ?? 0) - (head.meta ?? 999)), 'About sits on the header line').toBeLessThanOrEqual(4);
    expect(Math.abs((head.refresh ?? 0) - (head.meta ?? 999)), 'Refresh sits on the header line').toBeLessThanOrEqual(4);
  });
}
