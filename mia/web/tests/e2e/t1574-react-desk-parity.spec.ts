import {test, expect, type Page} from './support/test';
import {type DeskFixture, openNew as openNewWith, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
// T-1645: the old Desk's facts for this fixture and clock, captured from the old Desk page (mia/orchestrator/dashboard, desk-v2.js)
// on 24 Oct 2026 just before it was deleted: the KPI strip, the list lines and every card of KEYS. Never regenerated from the
// React Desk; a deliberate change of a fact updates this file with its reason in the commit.
import OLD from '../fixtures/t1645-old-desk-facts.json';

// T-1574 (owner 24 Oct 2026: merge the Desk into the web app, staged): the React Desk (/orchestrator, T-1645) shows the
// SAME facts as the old Desk (mia/orchestrator/dashboard, the framed /orchestrator-ui) on the SAME SIMULATED fixture
// (tests/e2e/desk-fixture.cjs, the old Desk's 21 browser suites' backend), with the same fixed clock (11:30 IST). For each
// card of a selected row (case header, Levels, Four questions, Money, Alert, Idea, Evidence, Risk and size, Decision,
// My trade, Outcome, this row's events), the KPI strip and the list, the words and figures are compared with the old Desk's
// (T-1645: captured from it before it was deleted, tests/fixtures/t1645-old-desk-facts.json). Then the React Desk's own
// behaviour: Track / Reject / Acknowledge post to the old Desk's endpoints (recorded only), the quick view opens the shell's
// one drawer; T-1645: /orchestrator is the React Desk, no frame.
// Fails on the old app: /orchestrator?desk=new showed the framed Desk only (no [data-testid="react-desk"]).

let fx: DeskFixture;
const SERVER_GAIN = ['AMBER', 'Risk Rs 1,300 to make Rs 3,250 (second target)'];
const PLAIN = {q: [['GREEN', 'Yes: made Rs 120 per lot on average (SIMULATED)'], SERVER_GAIN, ['GREEN', 'Yes: the spread is narrow'], ['GREEN', 'Yes: on time']],
  next: 'Waiting for your decision.', rs: [-1300, 1950, 3250, 3]};
test.beforeAll(async () => {
  fx = await startDeskFixture();
  // the server's plain block in its list form (plain_facts.compact, as desk-act-now-ui.cjs sends it) on idea 25100, so
  // the Four questions and Money cards are compared too
  (fx.snapshot.queue.items.find(i => i.event_id === '25100') as Record<string, unknown>).plain = PLAIN;
});
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});

const openNew = (page: Page, query = '') => openNewWith(page, fx, {query});

type Facts = Record<string, string[]>;
/** The same facts of the React Desk's open case (a card behind "More (n)" is read from the More drawer). */
async function newCase(page: Page): Promise<Facts> {
  const more = page.locator('[data-testid="react-desk"] .ui-card-more');
  const inGrid = await page.evaluate(() => Array.from(document.querySelectorAll('[data-testid="react-desk"] article.ui-card[data-card]')).map(n => (n as HTMLElement).dataset.card));
  if (await more.count()) await more.click();
  const facts = await page.evaluate((grid) => {
    const t = (n: Element | null) => (n?.textContent || '').replace(/\s+/g, ' ').trim();
    const scopeOf = (id: string) => (grid.includes(id) ? document.querySelector(`[data-testid="react-desk"] article.ui-card[data-card="${id}"]`) : document.querySelector(`.ui-drawer [data-more-item="${id}"]`));
    const all = (root: Element | null | Document, sel: string, f: (n: Element) => string) => (root ? Array.from(root.querySelectorAll(sel)).map(f) : []);
    const out: Record<string, string[]> = {
      head: [t(document.querySelector('[data-testid="desk-case"] h2[data-field="instrument"]')), t(document.querySelector('[data-testid="desk-case"] [data-field="status"]'))],
      ticketLevels: all(document, '[data-testid="case-levels"] li', n => n.getAttribute('aria-label') || ''),
      levels: all(scopeOf('levels'), '[data-testid="levels-card"] li', n => `${t(n.children[0])} | ${t(n.children[1])}`),
      plain: all(scopeOf('plain'), '[data-testid="plain-card"] li', n => `${t(n.children[1])} | ${t(n.children[2])}`),
      money: all(scopeOf('money'), '[data-testid="money-card"] li', n => t(n)),
      events: all(scopeOf('events'), 'ol li', n => Array.from(n.children).map(t).filter(Boolean).join(' ')),
    };
    for (const id of ['alert', 'idea', 'evidence', 'risk', 'decision', 'trade', 'outcome']) {
      const root = scopeOf(id);
      const step = root?.querySelector(`[data-testid="step-${id}"]`);
      if (!root || !step) continue;
      const title = root.matches('article') ? t(root.querySelector('.ui-card-title')) : t(root.querySelector('h3'));
      out[`step:${id}`] = [title, ...Array.from(step.querySelectorAll(':scope > dl.ui-facts > .ui-fact')).map(r => `${t(r.querySelector('dt'))} | ${t(r.querySelector('dd'))}`)];
    }
    return out;
  }, inGrid as string[]);
  if (await more.count()) await page.keyboard.press('Escape');
  return facts;
}
async function kpis(page: Page, scope: string) {
  return page.evaluate(sc => Array.from(document.querySelectorAll(`${sc} .ui-kpis [data-kpi]`)).map(n => {
    const t = (x: Element | null) => (x?.textContent || '').replace(/\s+/g, ' ').trim();
    return `${(n as HTMLElement).dataset.kpi} | ${t(n.querySelector('.ui-kpi-label'))} | ${t(n.querySelector('.ui-kpi-value'))} | ${t(n.querySelector('.ui-kpi-change'))}`;
  }), scope);
}
// T-2009 (owner 26 Oct): the list is two sections (the fixture is all options: the Options section), every lane newest
// trigger first and Take with care folded at the bottom, so the lanes are compared in the old order, each lane's lines as
// a set (the order of the cards is the owner's new rule, not a fact of a card)
const LIST_LANES = ['active', 'decide', 'care', 'entry', 'watch'];
const asSet = (line: string) => { const [lane, rows] = [line.slice(0, line.indexOf(': ')), line.slice(line.indexOf(': ') + 2)]; return `${lane}: ${rows.split(' ; ').sort().join(' ; ')}`; };
async function listNew(page: Page) {
  const folded = page.locator('[data-testid="desk-list"] [data-asset="option"] section[data-lane="care"][data-folded] > button');
  if (await folded.count()) await folded.click();
  const lines = await page.evaluate(() => Array.from(document.querySelectorAll('[data-testid="desk-list"] [data-asset="option"] section[data-lane]'))
    .map(l => `${(l as HTMLElement).dataset.lane}: ${Array.from(l.querySelectorAll('[data-testid="desk-row"]')).map(r => [r.querySelector('[data-field="name"]'), r.querySelector('[data-field="line2"]'), r.querySelector('[data-field="line3"]')].map(x => (x?.textContent || '').replace(/\s+/g, ' ').trim()).join(' / ')).join(' ; ')}`));
  return LIST_LANES.map(id => lines.find(l => l.startsWith(`${id}: `)) || `${id}: `).map(asSet);
}

// the rows a trader opens most: an open trade at its stop (the default selection), two ideas to decide, the tracked idea
// waiting for your buy and the index watch row
const KEYS = ['pos:p3', 'q:25100', 'q:25200', 'wait:w1', 'watch:W1'];

test('T-1574 parity: the React Desk shows the old Desk\'s facts on every card, the KPI strip and the list (same fixture, same clock)', async ({browser}) => {
  test.setTimeout(240_000);
  // a second context (not the `page` fixture): mockShell answers every backend read the app makes (503 when not mocked)
  const newCtx = await browser.newContext({baseURL: process.env.PLAYWRIGHT_BASE_URL, viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});
  const newPage = await newCtx.newPage();
  await openNew(newPage);
  await readyNew(newPage);
  const old = OLD as {kpis: string[]; list: string[]; cases: Record<string, Facts>};
  try {
    expect(await kpis(newPage, '[data-testid="react-desk"]'), 'KPI strip: same six facts').toEqual(old.kpis);
    expect(await listNew(newPage), 'list: same lanes, rows and row lines').toEqual(old.list.map(asSet));
    for (const key of KEYS) {
      await selectNew(newPage, key);
      const [o, n] = [old.cases[key], await newCase(newPage)];
      expect(Object.keys(o).length, `${key}: the old Desk drew its cards`).toBeGreaterThan(4);
      for (const card of Object.keys(o)) expect(n[card], `${key} › ${card}`).toEqual(o[card]);
      expect(Object.keys(n).sort(), `${key}: no card the old Desk lacks`).toEqual(Object.keys(o).sort());
    }
  } finally { await newCtx.close(); }
});

test('T-1574 the React Desk records decisions through the old Desk\'s endpoints: Monitor this idea, Reject, Acknowledge (nothing ordered)', async ({page}) => {
  await openNew(page);
  await readyNew(page);
  const before = fx.posts.length;
  await selectNew(page, 'q:25100');
  const bar = page.getByTestId('case-decision');
  await expect(bar.getByRole('button', {name: 'Monitor this idea'})).toBeVisible();
  await bar.getByRole('button', {name: 'Monitor this idea'}).click();
  await expect(bar.getByTestId('action-state')).toContainText('recorded only, nothing is ordered');
  await selectNew(page, 'q:25150');
  await page.getByTestId('case-decision').getByRole('button', {name: 'Reject'}).click();
  await expect(page.getByTestId('case-decision').getByTestId('action-state')).toContainText(/REJECT|recorded only/);
  await selectNew(page, 'pos:p3');
  await page.locator('article.ui-card[data-card="alert"]').getByRole('button', {name: 'Acknowledge'}).click();
  await expect.poll(() => fx.posts.slice(before).map(p => p.path)).toEqual(expect.arrayContaining([
    expect.stringMatching(/\/api\/orchestrator\/inbox\/25100\/approve$/),
    expect.stringMatching(/\/api\/orchestrator\/inbox\/25150\/reject$/),
    expect.stringMatching(/\/api\/orchestrator\/alerts\/ack$/)]));
  const approve = fx.posts.slice(before).find(p => /25100\/approve/.test(p.path));
  expect([approve?.note, approve?.override_reason]).toEqual(['', '']);
});

test('T-1574 the React Desk: the act-now facts sit in the case header, Quick view opens the shell drawer, the AI note answers', async ({page}) => {
  await openNew(page);
  await readyNew(page);
  await selectNew(page, 'pos:p3');
  const levels = page.getByTestId('case-levels');
  await expect(levels.locator('[data-act="stop"]')).toHaveText('90.00');
  await expect(levels.locator('[data-act="loss"]')).toHaveText('−₹650/lot');
  await expect(levels.locator('[data-act="dist"]')).toHaveText('18.9% above the stop');
  // T-1503 (desk-act-now-ui.cjs): the gain-vs-loss answer is the server's own words, never a figure the Desk works out
  await selectNew(page, 'q:25100');
  const more = page.locator('[data-testid="react-desk"] .ui-card-more');
  if (!(await page.locator('article.ui-card[data-card="plain"]').count())) await more.click();
  await expect(page.locator('[data-testid="plain-card"] li[data-q="gain_vs_loss"]').first()).toContainText(SERVER_GAIN[1]);
  await page.keyboard.press('Escape');
  await selectNew(page, 'pos:p3');
  await page.locator('[data-testid="desk-case"] [data-quick-view="desk"]').click();
  await expect(page.locator('.ui-drawer[data-drawer="quick-view"]')).toBeVisible();
  await page.keyboard.press('Escape');
  await selectNew(page, 'q:25100');
  const ai = page.getByTestId('ai-note');
  if (!(await ai.count())) await page.locator('[data-testid="react-desk"] .ui-card-more').click();
  await expect(page.getByTestId('ai-note').first()).toContainText('SIMULATED', {timeout: 15_000});
});

// T-1645 switch-over. Fails on the old app: /orchestrator showed the framed Desk (an iframe, no [data-testid="react-desk"]),
// and a browser that had pressed "Back to the current Desk" in the trial kept the framed Desk.
test('T-1645 /orchestrator is the React Desk with no frame, also for a browser that chose the old Desk in the trial; ?desk=old too', async ({page}) => {
  await page.addInitScript(() => { try { localStorage.setItem('mm.desk.layout', 'old'); } catch { /* storage blocked */ } });   // the trial's saved "old"
  await openNew(page);
  await readyNew(page);
  await expect(page.getByTestId('orchestrator-desk-page')).toBeVisible();
  await expect(page.locator('iframe')).toHaveCount(0);
  await expect(page.getByTestId('desk-new-default')).toHaveCount(0);   // the trial's "Open the new Desk by default" is gone
  await page.goto('/orchestrator?desk=old');   // an old bookmark of the deleted framed Desk
  await readyNew(page);
  await expect(page.locator('iframe')).toHaveCount(0);
});
