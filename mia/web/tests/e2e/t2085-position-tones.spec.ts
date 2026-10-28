import {test, expect} from './support/test';
import {type DeskFixture, openNew, readyNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';
import position from '../fixtures/t2085-oct27-position.json';
let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2085 profitable, T1, near-stop and stopped positions draw the legend tones', async ({page}) => {
      const active = ['profit', 't1', 'near', 'stop'].map(key => ({...position, key, position_id: key}));
      const alerts = [['t1', 'TARGET_1_HIT', 'action'], ['near', 'STOP_NEAR', 'action'], ['stop', 'STOP_HIT', 'critical']].map(([id, event_type, tier]) =>
        ({event_id: `alert-${id}`, position_id: id, event_type, tier, category: 'PERSONAL_TRADE', event_at: '2026-10-27T11:04:00+05:30'}));
      await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30'), override: u => u.pathname.endsWith('/monitor')
        ? {...fx.snapshot, active, waiting: [], alerts, queue: {items: [], held: [], blocked: [], hard_to_exit: [], notices: [], watch: []}} : undefined});
      await readyNew(page);
      for (const theme of ['dark', 'light']) {
      await page.evaluate(theme => { document.documentElement.dataset.theme = theme; }, theme);
      for (const [id, tone] of [['profit', 'ok'], ['t1', 'ok'], ['near', 'act'], ['stop', 'crit']]) {
        const row = page.locator(`[data-testid="desk-row"][data-pos="${id}"]`);
        await row.scrollIntoViewIfNeeded();
        const dot = row.locator(`:scope > span[data-tier]`);
        await expect(dot).toHaveAttribute('data-tone', tone);
        // Compare against the app's own token, never an RGB/pixel baseline.
        expect(await dot.evaluate((n, t) => {
          const swatch = document.createElement('i'); swatch.style.background = `var(--${t})`; n.append(swatch);
          const matches = getComputedStyle(n).backgroundColor === getComputedStyle(swatch).backgroundColor; swatch.remove(); return matches;
        }, tone)).toBe(true);
        await expect(row.locator('[data-field="metric"]')).toHaveAttribute('data-tone', tone);
        expect(await row.locator('[data-field="metric"]').evaluate(n => parseFloat(getComputedStyle(n).fontSize))).toBeGreaterThanOrEqual(12);
        if (id === 't1') await expect(row.locator('[data-field="chip"]', {hasText: 'T1 HIT'})).toHaveAttribute('data-tone', 'ok');
      }
      }
    });
  });
}
