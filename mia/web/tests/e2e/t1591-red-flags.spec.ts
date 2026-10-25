import {test, expect} from './support/test';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1591: a positional stock idea's case file lists its dated red-flag facts (results in the window, F&O ban) with
// what is unknown and what is not collected yet, every fact whole, never a score. Fails on the old Desk: no red flags.
// SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const FLAGS = {information_only: true, horizon: 'SHORT_TERM', flags: [{kind: 'RESULTS', date: '2026-10-29', text: 'Financial results on 2026-10-29', source: 'nse_event_calendar'}],
  unknown: ['F&O ban unknown: no ban list of the last trading days'], not_collected: ['PLEDGE', 'SURVEILLANCE', 'LOSS_MAKING'],
  lines: [{k: 'Red flag 1', label: 'Red flag', v: 'Financial results on 2026-10-29'},
    {k: 'Unknown 1', label: 'Unknown', v: 'F&O ban unknown: no ban list of the last trading days'},
    {k: 'PLEDGE', label: 'Promoter pledge', v: 'not collected: needs the NSE pledged-shares data (a new download, owner decision)'}]};

test('the case file lists the dated red flags, the unknown and the not collected, whole', async ({page}) => {
  const item = fx.snapshot.queue.items.find(i => i.event_id === '25150') as Record<string, unknown>;
  item.red_flags = FLAGS;
  try {
    await openNew(page, fx);
    await readyNew(page);
    await selectNew(page, 'q:25150');
    const evidence = await caseCard(page, 'evidence');
    const head = Object.fromEntries(await evidence.locator('dl.ui-facts > .ui-fact').evaluateAll(ns => ns.map(n => [n.querySelector('dt')?.textContent || '', n.querySelector('dd')?.textContent || ''])));
    expect(head['Red flag'], JSON.stringify(head)).toMatch(/2026-10-29|29 Oct/);
    const more = evidence.locator('[data-card-more], [data-card-details]');
    if (await more.count()) await more.first().click();
    const scope = (await page.locator('.ui-drawer[data-open="true"]').count()) ? page.locator('.ui-drawer[data-open="true"]') : evidence;
    const full = scope.getByTestId('card-more-facts').first();
    for (const line of FLAGS.lines) {
      const dd = full.locator('.ui-fact', {has: page.locator('dt', {hasText: line.label})}).first().locator('dd');
      expect((await dd.getAttribute('title')) || (await dd.textContent())).toBe(line.v);
      await expect(dd).not.toContainText('…');
    }
  } finally {
    delete item.red_flags;
  }
});
