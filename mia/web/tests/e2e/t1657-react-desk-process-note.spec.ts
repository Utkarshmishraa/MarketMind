import {test, expect, type Page} from './support/test';
import {type DeskFixture, PROXY, caseCard, noFramedDeskPaths, openNew, readyNew, selectNew, startDeskFixture} from './support/react-desk';
import {FORBIDDEN_SOURCE} from '../../lib/ui-core/plain-words.js';

// T-1657: the React Desk's case file has a "Your process note" card for the selected idea. It reads the idea's saved
// notes and the allowed failure reasons from GET /ideas/{idea_id}/process (the fixture's list is shorter than the
// server's, so a copied list would show), saves through the app's orchestrator proxy (POST /ideas/{idea_id}/process,
// the service-write proxy), shows the server's refusal in words and the saved note back, also after a reload. A phone
// only reads. Fails on the old React Desk: there was no process card (caseCard 'process' missing), so no note could be
// written from the Desk. SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({timezoneId: 'Asia/Kolkata'});

const ROW = 'q:25100', IDEA = 'i-25100';
async function openCard(page: Page) {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, ROW);
  const card = await caseCard(page, 'process');
  await expect(card.getByTestId('process-note')).toBeVisible();
  return card;
}

test.describe('desk PC', () => {
  test.use({viewport: {width: 1920, height: 1080}});

  test('a process note is saved through the proxy, a refusal is shown in words, the note is there after a reload', async ({page}) => {
    const writes: string[] = [];
    page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/process')) writes.push(new URL(r.url()).pathname); });
    let card = await openCard(page);
    await expect(card.getByText('No note on this idea yet.')).toBeVisible();

    // the failure reasons are the server's (the fixture lists three; the real list has eleven)
    const reasons = card.getByLabel('What went wrong?');
    await expect(reasons.locator('option')).toHaveText(['Nothing / not sure', 'No follow through', 'Late entry chase', 'IV crush']);

    // the server refuses "did not follow the plan" without the rule: its reason is shown, nothing is listed
    await card.getByLabel('Did you follow the plan?').selectOption('no');
    await card.getByRole('button', {name: 'Save note'}).click();
    const status = card.getByTestId('process-status');
    await expect(status).toHaveText('Not saved: say which rule was broken when the plan was not followed');
    await expect(card.getByTestId('process-saved')).toHaveCount(0);
    expect(await status.textContent()).not.toMatch(new RegExp(FORBIDDEN_SOURCE));

    await card.getByLabel('Which rule did you break?').fill('entered after the cut-off');
    await reasons.selectOption('LATE_ENTRY_CHASE');
    await card.getByLabel('Note', {exact: true}).fill('SIMULATED waited for a second candle');
    await card.getByRole('button', {name: 'Save note'}).click();
    await expect(status).toHaveText('✓ Saved. Recorded only, nothing is ordered.');
    const saved = card.getByTestId('process-saved');
    await expect(saved).toHaveCount(1);
    await expect(saved).toContainText('Did not follow the plan; rule broken: entered after the cut-off; what went wrong: Late entry chase; SIMULATED waited for a second candle');
    await expect(saved).toContainText('11:30');
    await expect(card.getByLabel('Note', {exact: true})).toHaveValue('');

    // both writes went through the app's orchestrator proxy, with the body the server checks
    expect(writes).toEqual([`${PROXY}/api/orchestrator/ideas/${IDEA}/process`, `${PROXY}/api/orchestrator/ideas/${IDEA}/process`]);
    const sent = fx.posts.filter(p => p.path === `/api/orchestrator/ideas/${IDEA}/process`);
    expect(sent.at(-1)).toMatchObject({followed_plan: false, rule_broken: 'entered after the cut-off', failure_code: 'LATE_ENTRY_CHASE', note: 'SIMULATED waited for a second candle'});

    await page.reload();
    await readyNew(page);
    await selectNew(page, ROW);
    card = await caseCard(page, 'process');
    await expect(card.getByTestId('process-saved')).toHaveCount(1);
    await expect(card.getByTestId('process-saved')).toContainText('SIMULATED waited for a second candle');
  });

  test('an ended linked trade shows its projected close kind and records one lesson once', async ({page}) => {
    const id = 'i-ended-lesson';
    const override = (u: URL) => {
      if (u.pathname.endsWith('/api/orchestrator/ideas')) return {items: [{idea_id: id, status: 'CLOSED', symbol: 'NIFTY', kind: 'OPTION',
        entry_at: '2026-10-25T05:00:00Z', events: [{type: 'NEW_IDEA', at: '2026-10-25T05:01:00Z'}],
        approval: {approved: true, inbox_status: 'APPROVED', link_state: 'CLOSED', close_kind: 'PLAN_STOP'}}]};
      if (u.pathname.endsWith('/api/orchestrator/inbox') && u.searchParams.get('view') !== 'queue') return {items: [{event_id: 'ended-event', status: 'APPROVED', category: 'OPTION_IDEA', segment: 'FNO',
        title: 'NIFTY', event_at: '2026-10-25T05:01:00Z', decided_at: '2026-10-25T05:02:00Z', payload: {idea_id: id}}]};
      return undefined;
    };
    await openNew(page, fx, {override});
    await readyNew(page);
    await selectNew(page, `end:${id}`);
    const card = await caseCard(page, 'process');
    await expect(card.getByTestId('close-kind')).toHaveText('Trade result: Plan stop');
    await card.getByRole('button', {name: 'I followed the plan'}).click();
    await expect(card.getByTestId('lesson-recorded')).toHaveText('Lesson recorded once.');
    await expect(card.getByTestId('process-saved')).toContainText('Followed the plan');
    await expect(card.getByRole('button', {name: 'I followed the plan'})).toHaveCount(0);
    const sent = fx.posts.filter(p => p.path === `/api/orchestrator/ideas/${id}/process`);
    expect(sent).toEqual([{path: `/api/orchestrator/ideas/${id}/process`, followed_plan: true}]);
  });

  test('the no lesson action requires the server accepted rule reason before saving', async ({page}) => {
    const id = 'i-ended-lesson-no';
    const override = (u: URL) => {
      if (u.pathname.endsWith('/api/orchestrator/ideas')) return {items: [{idea_id: id, status: 'CLOSED', symbol: 'NIFTY', kind: 'OPTION', entry_at: '2026-10-25T05:00:00Z',
        events: [{type: 'NEW_IDEA', at: '2026-10-25T05:01:00Z'}], approval: {approved: true, inbox_status: 'APPROVED', link_state: 'CLOSED', close_kind: 'EARLY_EXIT'}}]};
      if (u.pathname.endsWith('/api/orchestrator/inbox') && u.searchParams.get('view') !== 'queue') return {items: [{event_id: 'ended-event-no', status: 'APPROVED', category: 'OPTION_IDEA', segment: 'FNO', title: 'NIFTY',
        event_at: '2026-10-25T05:01:00Z', decided_at: '2026-10-25T05:02:00Z', payload: {idea_id: id}}]};
      return undefined;
    };
    await openNew(page, fx, {override});
    await readyNew(page);
    await selectNew(page, `end:${id}`);
    const card = await caseCard(page, 'process');
    await card.getByRole('button', {name: 'I did not follow it'}).click();
    await expect(card.getByRole('button', {name: 'Save lesson'})).toBeDisabled();
    await card.getByLabel('Which rule did you break?').fill('entered after the cut-off');
    await card.getByRole('button', {name: 'Save lesson'}).click();
    await expect(card.getByTestId('lesson-recorded')).toHaveText('Lesson recorded once.');
    await expect(card.getByTestId('process-saved')).toContainText('Did not follow the plan; rule broken: entered after the cut-off');
    expect(fx.posts.filter(p => p.path === `/api/orchestrator/ideas/${id}/process`)).toEqual([
      {path: `/api/orchestrator/ideas/${id}/process`, followed_plan: false, rule_broken: 'entered after the cut-off'}]);
  });
});

test.describe('phone', () => {
  test.use({viewport: {width: 390, height: 844}});

  test('a phone shows the saved notes and the note form (owner 25 Oct: the phone can write through the Tailscale link)', async ({page}) => {
    const before = fx.posts.length;
    await openNew(page, fx);
    await readyNew(page);
    await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas \d+$/}).click();
    await page.locator(`[data-testid="desk-row"][data-key="${ROW}"]`).click();
    await expect(page.getByTestId('desk-case')).toHaveAttribute('data-case', ROW);
    const card = await caseCard(page, 'process');
    await expect(card.getByText('Read-only screen: write your note on the desk PC.')).toHaveCount(0);
    await expect(card.getByRole('button', {name: 'Save note'})).toBeVisible();
    expect(fx.posts.length, 'opening the case posts nothing').toBe(before);
  });
});
