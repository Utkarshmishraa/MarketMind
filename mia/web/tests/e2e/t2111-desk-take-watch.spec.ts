import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-2111 / T-2112 (owner 28 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md A1-A4): the Desk has ONE action lane. Ready to
// take holds only the card the server judged TAKE (orchestrator/ideas/desk_action.py) with its Why take line, its risk for
// 1 lot and since when; a new card that does not qualify, and a held card, are Watch only ("Watch only — do not trade" and
// the one blocking reason, a paper line, no buy word, no Approve). Fails on the old Desk: both new cards were "Ready to take"
// with "Monitor this idea" on arrival and the held card sat in a folded "Take with care" with an approve-with-a-reason box.
// SIMULATED data, fixed clock; checked at a 384 px phone and 1366 px desktop; nothing clipped.
let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));

const AT = '2026-10-28T10:30:00+05:30';
const ago = (min: number) => new Date(Date.parse(AT) - min * 60_000).toISOString();
const card = (id: string, min: number, over: Record<string, unknown> = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
  event_at: ago(min), title: `SIMULATED ${id}`,
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: `i-${id}`,
    contract: {tradingsymbol: `SIMCO26OCT${id}CE`, exchange: 'NFO', option_type: 'CE', lot_size: 100, underlying: 'SIMCO', display_name: `SIMCO OCT ${id} CE (SIMULATED)`},
    detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const TAKE = card('t2111take', 4, {desk_action: 'TAKE', why_take: 'Backtest +₹420/lot after costs · Risk checks pass · Liquid (spread 0.33 %) · Entry reached (122.40 ≥ 121.68) · Inside the entry window',
  risk_1_lot: {rupees: 2380, text: 'Risk 1 lot: ₹2,380 (costs and slippage in)'}, ready_since: ago(2), ready_alert_key: 'rk-t2111take'});
const NEW = card('t2111new', 1, {desk_action: 'WATCH', watch_reason: 'Entry not triggered: wait for 121.68',
  paper: 'Not triggered yet (paper) · entry 10.6 % away · stop 9.1 % passed · T1 36.4 % away'});
const HELD = card('t2111held', 6, {status: 'HELD_BACKTEST', desk_action: 'WATCH', watch_reason: 'Backtest loses: −₹380/lot after costs',
  paper: 'If bought at the trigger: +₹32 / lot (paper) · entry 0.6 % passed · stop 18.3 % away · T1 22.6 % away'});

for (const [width, height] of [[384, 800], [1366, 768]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384, timezoneId: 'Asia/Kolkata'});
    test('T-2111 Ready to take holds only the qualified card; a new card and a held card are Watch only with their reason and paper line', async ({page}) => {
      await openNew(page, fx, {fixedTime: new Date(AT), override: u =>
        u.pathname.endsWith('/monitor') ? {...fx.snapshot, active: [], waiting: [], alerts: [],
          queue: {items: [NEW, TAKE], held: [HELD], blocked: [], hard_to_exit: [], notices: [], watch: []}} : undefined});
      if (width === 384) await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas/}).click();
      await readyNew(page);
      const list = page.getByTestId('desk-list');
      for (const lane of ['care', 'entry']) await expect(list.locator(`section[data-lane="${lane}"]`)).toHaveCount(0);
      await expect(list.locator('section[data-lane="decide"] [data-testid="desk-row"]')).toHaveCount(1);
      const take = list.locator('section[data-lane="decide"] [data-key="q:t2111take"]');
      await expect(take.getByTestId('why-take')).toHaveText(`Why take: ${TAKE.why_take} · Risk 1 lot: ₹2,380 (costs and slippage in) · Ready since 10:28`);
      await expect(take.getByTestId('watch-only')).toHaveCount(0);
      // T-2114: on a phone Watch only is folded until the viewer opens it
      const watchHead = list.locator('[data-asset="option"] section[data-lane="watch"] [data-testid="desk-lane-head"]');
      if (await watchHead.getAttribute('aria-expanded') === 'false') await watchHead.click();
      for (const [key, reason, paper] of [['q:t2111new', NEW.watch_reason, NEW.paper], ['q:t2111held', HELD.watch_reason, HELD.paper]] as const) {
        const row = list.locator(`section[data-lane="watch"] [data-key="${key}"]`);
        await row.scrollIntoViewIfNeeded();
        await expect(row.getByTestId('watch-only')).toHaveText(`Watch only — do not trade · ${reason}`);
        await expect(row.getByTestId('paper-result')).toHaveText(paper as string);
        await expect(row.getByTestId('why-take')).toHaveCount(0);
        expect(await row.innerText()).not.toMatch(/\bbuy\b/i);
        for (const id of ['watch-only', 'paper-result']) {
          expect(await row.getByTestId(id).evaluate(n => n.getBoundingClientRect().right <= (n.closest('[data-testid="desk-row"]') as HTMLElement).getBoundingClientRect().right + 1), `${key} ${id} inside its row`).toBe(true);
        }
      }
      await list.locator('[data-key="q:t2111held"]').click();
      await expect(page.getByTestId('react-desk')).toHaveAttribute('data-case', 'q:t2111held');
      await expect(page.getByTestId('case-decision').getByRole('button', {name: /Monitor this idea|write a reason/})).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    });
  });
}
