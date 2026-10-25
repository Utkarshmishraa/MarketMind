import {test, expect} from './support/test';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1586: one status word per idea (Skip by default / Paper / Eligible) on its Desk card, its reason as the tooltip, and
// the three facts in the case file's Evidence (expected rupees per lot after costs, the loss at the stop with a bad
// fill, the win rate against break-even). Display only: the card stays as approvable as before. Fails on the old Desk:
// no status word and none of the facts. SIMULATED fixture (tests/e2e/desk-fixture.cjs), fixed clock 11:30 IST.

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const STATUS = {status: 'SKIP', word: 'Skip', reason: 'loses ₹350 per lot after costs in the backtest: SIMULATED',
  lines: [{k: 'Status', v: 'Skip: loses ₹350 per lot after costs in the backtest: SIMULATED'},
    {k: 'Expected after costs', v: '−₹350 per lot (range −₹420 to −₹280; 29,000 past trades, modelled)'},
    {k: 'At the stop', v: 'you lose ₹2,475 for 1 lot (costs and slippage in); with a bad fill ₹2,650 (slippage x2, UNCALIBRATED)'},
    {k: 'Wins vs break-even', v: 'break-even needs 65% wins; this cell wins 56%'}]};

test('Skip, Paper and Eligible show their word and reason on the list and three facts only in the case file', async ({page}) => {
  const item = fx.snapshot.queue.items.find(i => i.event_id === '25150') as Record<string, unknown>;
  try {
    let opened = false;
    for (const status of [
      {status: 'SKIP', word: 'Skip', reason: STATUS.reason},
      {status: 'PAPER', word: 'Paper', reason: 'paper evidence is available for review: SIMULATED'},
      {status: 'ELIGIBLE', word: 'Eligible', reason: 'meets every backtest minimum: SIMULATED'},
    ]) {
      item.idea_status = {...STATUS, ...status, lines: STATUS.lines.map(line => line.k === 'Status' ? {...line, v: `${status.word}: ${status.reason}`} : line)};
      if (!opened) { await openNew(page, fx); opened = true; }
      else await page.goto('/orchestrator');
      await readyNew(page);
      const row = page.locator('[data-testid="desk-row"][data-key="q:25150"]');
      await expect(row.getByTestId('idea-status')).toHaveText(status.word);
      await expect(row.getByTestId('idea-status')).toHaveAttribute('title', status.reason);
      await expect(row).not.toContainText(/Expected after costs|At the stop|Wins vs break-even/);
      await expect(page.locator('[data-testid="desk-row"][data-key="q:25100"]').getByTestId('idea-status')).toHaveCount(0);   // no status: no word
      await selectNew(page, 'q:25150');
      const evidence = await caseCard(page, 'evidence');
      const head = Object.fromEntries(await evidence.locator('dl.ui-facts > .ui-fact').evaluateAll(ns => ns.map(n => [n.querySelector('dt')?.textContent || '', n.querySelector('dd')?.textContent || ''])));
      expect(head.Status, JSON.stringify(head)).toBe(status.word);   // headline uses the same plain word
      const more = evidence.locator('[data-card-more], [data-card-details]');
      if (await more.count()) await more.first().click();
      const scope = (await page.locator('.ui-drawer[data-open="true"]').count()) ? page.locator('.ui-drawer[data-open="true"]') : evidence;
      const full = scope.getByTestId('card-more-facts').first();
      for (const line of STATUS.lines.filter(line => line.k !== 'Status')) {   // the three facts stay in the case file
        const dd = full.locator('.ui-fact', {has: page.locator('dt', {hasText: line.k})}).first().locator('dd');
        expect((await dd.getAttribute('title')) || (await dd.textContent())).toBe(line.v);
        await expect(dd).not.toContainText('…');
      }
      await expect(full).toContainText('29,000 past trades');
      await expect(full).toContainText('with a bad fill ₹2,650');
    }
  } finally {
    delete item.idea_status;
  }
});
