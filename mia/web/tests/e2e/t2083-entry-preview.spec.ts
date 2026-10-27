import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
// Shape of queue.watch from the 27 Oct live monitor; identifiers and contracts anonymised.
const watch = Array.from({length: 5}, (_, i) => ({event_id: `oct27-watch-${i}`, status: 'PENDING_APPROVAL', category: 'WATCHLIST', segment: 'FNO',
  event_at: `2026-10-27T09:${45 + i}:00+05:30`, approval: {state: 'REFUSED', never: ['PENDING_APPROVAL: not actionable']},
  payload: {idea_id: `oct27-watch-idea-${i}`, event_type: 'WATCHLIST', kind: 'OPTION', mode: 'ALERT', price: 89, side: 'BUY', symbol: `STOCK${i}`,
    detail: {level: 2333.9, spot: 2481.2}, contract: {display_name: `STOCK${i} NOV 2500 CE`, exchange: 'NFO', expiry: '2026-11-23',
      lot_size: 250, option_type: 'CE', strike: 2500, tradingsymbol: `STOCK${i}26NOV2500CE`, underlying: `STOCK${i}`}}}));
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2083 newest cards are present before expanding the rest', async ({page}) => {
      await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30'), override: u => u.pathname.endsWith('/monitor')
        ? {...fx.snapshot, active: [], waiting: [], alerts: [], queue: {items: [], held: [], blocked: [], hard_to_exit: [], notices: [], watch}} : undefined});
      await readyNew(page);
      if (width === 384) await page.getByTestId('desk-phone-tabs').getByRole('button', {name: /^Ideas/}).click();
      const lane = page.locator('[data-asset="option"] > section[data-lane="entry"]');
      const rows = lane.getByTestId('desk-row');
      await expect(rows).toHaveCount(width === 384 ? 5 : 3);
      expect(await rows.evaluateAll(ns => ns.map(n => n.getAttribute('data-key')))).toEqual(
        [4, 3, 2, ...(width === 384 ? [1, 0] : [])].map(i => `watch:oct27-watch-${i}`));
      await rows.first().scrollIntoViewIfNeeded();
      expect(await rows.first().evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
      if (width !== 384) {
        await lane.getByTestId('entry-near').click();
        await expect(rows).toHaveCount(5);
        await rows.last().scrollIntoViewIfNeeded();
        await expect(rows.last()).toBeInViewport();
        await lane.getByTestId('entry-near').click();
        await expect(rows).toHaveCount(3);
      }
    });
  });
}
