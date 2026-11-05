import {test, expect} from './support/test';
import {mockShell} from './support/shell-fixtures';
import {openNew, readyNew, startDeskFixture, unfoldAll} from './support/react-desk';
import stock from '../fixtures/t2082-oct27-stock.json';
const routes = ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/news', '/backtesting', '/system', '/portfolio', '/system?tab=ai'];
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2086 selecting a Desk row below the fold reveals its case without panning the header', async ({page}) => {
      const fx = await startDeskFixture();
      try {
        const items = Array.from({length: 80}, (_, i) => ({...stock, event_id: `scroll-stock-${i}`,
          payload: {...stock.payload, idea_id: `scroll-idea-${i}`}}));
        await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30'), override: u => u.pathname.endsWith('/monitor')
          ? {...fx.snapshot, active: [], waiting: [], alerts: [], queue: {items, held: [], blocked: [], hard_to_exit: [], notices: [], watch: []}} : undefined});
        if (width === 384) {
          await page.getByTestId('desk-phone-tabs').locator('[data-tab="watch"]').click();   // the Ready - verified / Being tested on paper / Done today tabs
          await unfoldAll(page);   // the phone folds the Watch only section
        }
        // owner 5 Nov 2026: these held stock cards are all under Being tested on paper, which starts folded everywhere, so
        // no row is visible until it is unfolded (readyNew waits for a visible row)
        await page.waitForSelector('[data-testid="desk-list"] section[data-lane="watch"]', {timeout: 30_000});
        await unfoldAll(page);
        await readyNew(page);
        const row = page.locator('[data-asset="stock"] > section[data-lane="watch"] [data-testid="desk-row"]').last();
        await row.scrollIntoViewIfNeeded();
        const key = await row.getAttribute('data-key');
        await row.click();
        await expect(page.getByTestId('desk-case')).toHaveAttribute('data-case', key!);
        await expect(page.getByTestId('case-line1')).toBeInViewport();
        await expect(page.getByTestId('shell-header')).toBeInViewport();
        expect(await page.getByTestId('shell-header').evaluate(n => n.getBoundingClientRect().top)).toBeGreaterThanOrEqual(0);
      } finally { await fx.close(); }
    });
    test('T-2086 a detail opened below the fold keeps its close control and bottom reachable', async ({page}) => {
      await mockShell(page);
      await page.clock.setFixedTime(new Date('2026-10-27T11:05:00+05:30'));
      await page.goto('/dashboard');
      // owner 30 Oct: only a card with more than it shows has a title that opens a drawer (the others are plain headings)
      const title = page.locator('button.ui-card-title').last();
      await expect(title).toBeVisible();
      expect(await page.locator('.ui-page').first().evaluate(n => getComputedStyle(n).flexShrink), 'long page context cannot collapse the card canvas').toBe('0');
      await page.locator('.ui-page').first().evaluate(root => {
        const details = document.createElement('section');
        for (let i = 0; i < 120; i++) {
          const p = document.createElement('p'); p.textContent = `SIMULATED page context ${i}`; details.append(p);
        }
        details.style.flex = 'none';
        root.before(details);
      });
      await title.scrollIntoViewIfNeeded();
      await title.click();
      const drawer = page.locator('.ui-drawer[data-open="true"]');
      await expect(drawer).toBeVisible();
      const close = drawer.locator('[data-drawer-close]');
      await expect(close).toBeInViewport();
      expect(await close.evaluate(n => {
        const r = n.getBoundingClientRect();
        return r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth;
      })).toBe(true);
      const body = drawer.locator('.ui-drawer-body');
      await body.evaluate(n => { n.scrollTop = n.scrollHeight; });
      expect(await body.evaluate(n => n.scrollTop + n.clientHeight >= n.scrollHeight - 1)).toBe(true);
      await close.click();
      await expect(drawer).toHaveCount(0);
    });
    for (const route of routes) test(`T-2086 ${route} scrolls its full page to the final detail`, async ({page}) => {
      const fx = route === '/orchestrator' ? await startDeskFixture() : null;
      try {
        if (fx) {
          await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30')});
          await readyNew(page);
        } else {
          await mockShell(page);
          await page.clock.setFixedTime(new Date('2026-10-27T11:05:00+05:30'));
          await page.goto(route);
        }
        const shell = page.locator('#shell-content');
        await expect(shell).toBeVisible();
        // T-2449 / T-2482: Market insight draws its options tool after mount; the long content goes in once it is there
        if (route === '/market-insight') await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
        // Layout stress fixture: long read-only content in the page, rather than an
        // artificially tall shell. Every route uses the same shell scroll contract.
        await shell.evaluate(root => {
          // T-2419: beside a list the main column (the case) is pinned and scrolls on its own (overscroll contained), and
          // the list is what extends the page: on such a page the long content goes in the list
          // (Market insight is two templates, the options tool then the research details: the last one ends the page)
          const pages = root.querySelectorAll('.ui-page');
          const page = root.querySelector('.ui-list') || pages[pages.length - 1] || root.firstElementChild || root;
          const details = document.createElement('section');
          details.setAttribute('data-testid', 'long-readonly-details');
          details.style.flex = 'none';
          for (let i = 0; i < 120; i++) {
            const p = document.createElement('p'); p.textContent = `SIMULATED detail ${i + 1}: entry, stop, target and timestamp remain readable.`;
            details.append(p);
          }
          page.append(details);
        });
        const before = await shell.evaluate(n => n.scrollTop);
        // the wheel goes over the list column where a page has one (over the pinned case it scrolls the case, T-2419)
        const list = page.locator('.ui-list').first();
        if ((await list.count()) && await list.isVisible()) await list.hover({position: {x: 20, y: 20}});
        else await shell.hover();
        await page.mouse.wheel(0, height);
        await expect.poll(() => shell.evaluate(n => n.scrollTop)).toBeGreaterThan(before);
        await shell.evaluate(n => { n.scrollTop = n.scrollHeight; });
        await expect(shell.getByTestId('long-readonly-details').locator('p').last()).toBeInViewport();
        expect(await shell.evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
        await shell.evaluate(n => { n.scrollTop = 0; });
        await expect.poll(() => shell.evaluate(n => n.scrollTop)).toBe(0);
      } finally { await fx?.close(); }
    });
  });
}
