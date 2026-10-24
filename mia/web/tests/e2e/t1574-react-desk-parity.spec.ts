import {test, expect, type Page} from './support/test';
import {BASE_URL} from './support/env';
import {type DeskFixture, openNew as openNewWith, openOld as openOldWith, readyNew, selectNew, selectOld, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1574 (owner 24 Oct 2026: merge the Desk into the web app, staged): the React Desk (/orchestrator?desk=new) shows the
// SAME facts as the old Desk (mia/orchestrator/dashboard, the framed /orchestrator-ui) on the SAME SIMULATED fixture
// (tests/e2e/desk-fixture.cjs, the old Desk's 21 browser suites' backend), with the same fixed clock (11:30 IST). For each
// card of a selected row (case header, Levels, Four questions, Money, Alert, Idea, Evidence, Risk and size, Decision,
// My trade, Outcome, this row's events), the KPI strip and the list, the words and figures are read from both pages and
// compared. Then the React Desk's own behaviour: Track / Reject / Acknowledge post to the old Desk's endpoints (recorded
// only), the quick view opens the shell's one drawer, the switch keeps the framed Desk the default.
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

const norm = (s: string | null | undefined) => String(s ?? '').replace(/\s+/g, ' ').trim();
const openOld = (page: Page) => openOldWith(page, fx);
const openNew = (page: Page, query = '?desk=new') => openNewWith(page, fx, {query});

type Facts = Record<string, string[]>;
/** Every card's facts of the old Desk's open case. */
async function oldCase(page: Page): Promise<Facts> {
  return page.evaluate(() => {
    const t = (n: Element | null) => (n?.textContent || '').replace(/\s+/g, ' ').trim();
    const all = (sel: string, f: (n: Element) => string) => Array.from(document.querySelectorAll(sel)).map(f);
    const out: Record<string, string[]> = {
      head: [t(document.querySelector('.dv-ticket h2[data-field="instrument"]')), t(document.querySelector('.dv-ticket [data-field="status"]'))],
      ticketLevels: all('.dv-ticket .dv-levels .dv-lvl', n => n.getAttribute('aria-label') || ''),
      levels: all('[data-testid="levels-card"] li', n => `${t(n.querySelector('.dv-moneyk'))} | ${t(n.querySelector('.dv-moneyv'))}`),
      plain: all('[data-testid="plain-card"] li', n => `${t(n.querySelector('.dv-plainqq'))} | ${t(n.querySelector('.dv-plaina'))}`),
      money: all('[data-testid="money-card"] li', n => t(n)),
      events: all('.dv-eventscard li', n => Array.from(n.children).map(t).filter(Boolean).join(' ')),
    };
    for (const card of Array.from(document.querySelectorAll('.dv-flow .dv-factcard[data-step]'))) {
      const id = (card as HTMLElement).dataset.step as string;
      if (['levels', 'plain', 'money'].includes(id)) continue;
      out[`step:${id}`] = [t(card.querySelector('.dv-fchead h3')), ...Array.from(card.querySelectorAll(':scope > dl.dv-frows > .dv-frow')).map(r => `${t(r.querySelector('dt'))} | ${t(r.querySelector('dd'))}`)];
    }
    return out;
  });
}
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
async function listOld(page: Page) {
  return page.evaluate(() => Array.from(document.querySelectorAll('.dv-lane')).filter(l => !(l as HTMLElement).hidden && (l as HTMLElement).dataset.lane && ['active', 'decide', 'care', 'entry', 'watch'].includes((l as HTMLElement).dataset.lane as string))
    .map(l => `${(l as HTMLElement).dataset.lane}: ${Array.from(l.querySelectorAll('.dv-row')).map(r => [r.querySelector('.dv-rname'), r.querySelector('.dv-rsub'), r.querySelector('.dv-rlvl')].map(x => (x?.textContent || '').replace(/\s+/g, ' ').trim()).join(' / ')).join(' ; ')}`));
}
async function listNew(page: Page) {
  return page.evaluate(() => Array.from(document.querySelectorAll('[data-testid="desk-list"] section[data-lane]')).filter(l => ['active', 'decide', 'care', 'entry', 'watch'].includes((l as HTMLElement).dataset.lane as string))
    .map(l => `${(l as HTMLElement).dataset.lane}: ${Array.from(l.querySelectorAll('[data-testid="desk-row"]')).map(r => [r.querySelector('[data-field="name"]'), r.querySelector('[data-field="line2"]'), r.querySelector('[data-field="line3"]')].map(x => (x?.textContent || '').replace(/\s+/g, ' ').trim()).join(' / ')).join(' ; ')}`));
}

// the rows a trader opens most: an open trade at its stop (the default selection), two ideas to decide, the tracked idea
// waiting for your buy and the index watch row
const KEYS = ['pos:p3', 'q:25100', 'q:25200', 'wait:w1', 'watch:W1'];

test('T-1574 parity: the React Desk shows the old Desk\'s facts on every card, the KPI strip and the list (same fixture, same clock)', async ({browser}) => {
  test.setTimeout(240_000);
  const oldCtx = await browser.newContext({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});
  const oldPage = await oldCtx.newPage();
  await openOld(oldPage);
  // a second context (not the `page` fixture): mockShell answers every backend read the app makes (503 when not mocked)
  const newCtx = await browser.newContext({baseURL: BASE_URL, viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});
  const newPage = await newCtx.newPage();
  await openNew(newPage);
  await readyNew(newPage);
  try {
    expect(await kpis(newPage, '[data-testid="react-desk"]'), 'KPI strip: same six facts').toEqual(await kpis(oldPage, 'body'));
    expect(await listNew(newPage), 'list: same lanes, rows and row lines').toEqual(await listOld(oldPage));
    for (const key of KEYS) {
      await selectOld(oldPage, key);
      await selectNew(newPage, key);
      const [o, n] = [await oldCase(oldPage), await newCase(newPage)];
      expect(Object.keys(o).length, `${key}: the old Desk drew its cards`).toBeGreaterThan(4);
      for (const card of Object.keys(o)) expect(n[card], `${key} › ${card}`).toEqual(o[card]);
      expect(Object.keys(n).sort(), `${key}: no card the old Desk lacks`).toEqual(Object.keys(o).sort());
    }
  } finally { await oldCtx.close(); await newCtx.close(); }
});

test('T-1574 the React Desk records decisions through the old Desk\'s endpoints: Track this trade, Reject, Acknowledge (nothing ordered)', async ({page}) => {
  await openNew(page);
  await readyNew(page);
  const before = fx.posts.length;
  await selectNew(page, 'q:25100');
  const bar = page.getByTestId('case-decision');
  await expect(bar.getByRole('button', {name: 'Track this trade'})).toBeVisible();
  await bar.getByRole('button', {name: 'Track this trade'}).click();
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

test('T-1574 switch: /orchestrator keeps the framed Desk by default; ?desk=new shows the React Desk; the saved choice and "Back" switch it', async ({page}) => {
  await openNew(page, '');
  await expect(page.getByTestId('orchestrator-frame-page')).toBeVisible();
  await expect(page.getByTestId('react-desk')).toHaveCount(0);
  await page.goto('/orchestrator?desk=new');
  await readyNew(page);
  await page.getByTestId('desk-new-default').check();
  await page.goto('/orchestrator');
  await readyNew(page);   // saved: the React Desk without ?desk=new
  await page.getByRole('button', {name: 'Back to the current Desk'}).click();
  await expect(page.locator('iframe[title="Market Orchestrator dashboard"]')).toBeAttached();
  await page.goto('/orchestrator');
  await expect(page.getByTestId('react-desk')).toHaveCount(0);
  expect(norm(await page.evaluate(() => localStorage.getItem('mm.desk.layout')))).toBe('old');
});
