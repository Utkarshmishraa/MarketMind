import {test, expect} from './support/test';
import {mockShell} from './support/shell-fixtures';
import {deskView, openNew, readyNew, startDeskFixture} from './support/react-desk';
const routes = ['/home', '/ideas', '/trades', '/option-chain', '/charts', '/news', '/research', '/system', '/trades?tab=holdings', '/ai'];
for (const [width, height] of [[384, 800], [1197, 900], [1366, 768], [1920, 1080]]) {
  test.describe(`${width}x${height}`, () => {
    test.use({viewport: {width, height}, hasTouch: width === 384, isMobile: width === 384});
    test('T-2086 selecting a Desk row below the fold reveals its case without panning the header', async ({page}) => {
      const fx = await startDeskFixture();
      try {
        // T-3266: 80 SIMULATED watch rows of the one Desk view
        fx.view = deskView(Array.from({length: 80}, (_, i) => ({key: `idea:scroll-${i}`, band: 'watch' as const, group: 'stock',
          label: `Buy STOCK${i} (SIMULATED)`, status: 'Watch', kind: 'idea', at: null, why: null,
          numbers: [{name: 'Entry', value: '100.00'}, {name: 'Stop', value: '95.00'}]})));
        await openNew(page, fx, {fixedTime: new Date('2026-10-27T11:05:00+05:30')});
        await readyNew(page);
        const row = page.locator('[data-testid="desk-band-watch"] [data-testid="desk-row"]').last();
        await row.scrollIntoViewIfNeeded();
        const key = await row.getAttribute('data-key');
        await row.locator('button.ui-side-item').click();
        await expect(page.getByTestId('desk-case')).toHaveAttribute('data-key', key!);
        await expect(page.getByTestId('desk-case')).toBeInViewport();
        await expect(page.getByTestId('shell-header')).toBeInViewport();
        expect(await page.getByTestId('shell-header').evaluate(n => n.getBoundingClientRect().top)).toBeGreaterThanOrEqual(0);
      } finally { await fx.close(); }
    });
    test('T-2086 a detail opened below the fold keeps its close control and bottom reachable', async ({page}) => {
      await mockShell(page);
      await page.clock.setFixedTime(new Date('2026-10-27T11:05:00+05:30'));
      await page.goto('/home');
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
      const fx = route === '/ideas' ? await startDeskFixture() : null;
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
        if (route === '/option-chain') await expect(page.getByTestId('market-insight-screen')).toBeVisible({timeout: 30_000});
        // Layout stress fixture: side lists scroll their own long content; other pages extend the shell scroller.
        await shell.evaluate(root => {
          // A ui-page clips its canvas. Content without a side list must extend the shell, not that clipped canvas.
          const content = root.querySelector('.ui-list') || root;
          const details = document.createElement('section');
          details.setAttribute('data-testid', 'long-readonly-details');
          details.style.flex = 'none';
          for (let i = 0; i < 120; i++) {
            const p = document.createElement('p'); p.textContent = `SIMULATED detail ${i + 1}: entry, stop, target and timestamp remain readable.`;
            details.append(p);
          }
          content.append(details);
        });
        const list = shell.locator('.ui-list').first();
        const listCanScroll = (await list.count()) > 0 && await list.evaluate(n => {
          const overflowY = getComputedStyle(n).overflowY;
          return (overflowY === 'auto' || overflowY === 'scroll') && n.scrollHeight > n.clientHeight + 1;
        });
        const scrollOwner = listCanScroll ? list : shell;
        const before = await scrollOwner.evaluate(n => n.scrollTop);
        if (listCanScroll) await list.hover({position: {x: 20, y: 20}});
        else await shell.hover();
        await page.mouse.wheel(0, height);
        await expect.poll(() => scrollOwner.evaluate(n => n.scrollTop)).toBeGreaterThan(before);
        const lastDetail = shell.getByTestId('long-readonly-details').locator('p').last();
        await lastDetail.scrollIntoViewIfNeeded();
        await expect(lastDetail).toBeInViewport();
        expect(await shell.evaluate(n => n.scrollWidth <= n.clientWidth)).toBe(true);
        await scrollOwner.evaluate(n => { n.scrollTop = 0; });
        await expect.poll(() => scrollOwner.evaluate(n => n.scrollTop)).toBe(0);
      } finally { await fx?.close(); }
    });
  });
}
