import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';
import {afterLayoutPaint} from './support/layout-relations';

// Owner 23 Oct 20:25 (live, 2133x950): "story cards are far too big and show only half the info": one story per card, about
// 300 px tall with 2-3 lines of text, the title cut at one line, and a "More (12)" card with an inner scroll of run-together
// source lines. Now a card lists many compact rows (headline on up to 2 lines, source and time on one line, symbol chip), as
// many as fit, never an inner scroll; the rest is one "+n more" line that opens the drawer with every story in full.
// SIMULATED feed, fixed clock. Fails on the one-story-per-card layout (every card held exactly one story).
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const TOTAL = 26;
const FEED = {
  items: Array.from({length: TOTAL}, (_, i) => ({id: `s${i}`, title: `${i % 3 === 0 ? 'Very long headline about rates, the rupee, crude and foreign flows that cannot fit on one line of a card ' : 'Headline '}${i + 1} (fixture)`,
    url: `https://publisher.test/s${i}`, source: 'Investing.com | Wire', description: `Fixture summary ${i + 1}`, region: 'IN', publishedAt: iso((i + 1) * 9 * 60_000),
    tickers: [['BATAINDIA', 'SBIN', 'RELIANCE'][i % 3]], verification: {sourceCount: 1 + (i % 3)}})),
  total: TOTAL, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: iso(60_000),
};

async function open(page: Page, w: number, h: number) {
  await page.setViewportSize({width: w, height: h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', (r) => r.fulfill(json(BOARD_AI_ON)));
  await page.route((u) => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), (r) => r.fulfill(json(FEED)));
  await page.goto('/news');
  await expect(page.locator('[data-testid="news-story"]').first()).toBeVisible({timeout: 30_000});
  await afterLayoutPaint(page);
}

for (const [w, h] of [[1366, 768], [1920, 1080], [2133, 950]] as const) {
  test(`News at ${w}x${h}: many compact stories per card, headline on up to 2 lines, no inner scroll, the rest in the drawer`, async ({page}) => {
    await open(page, w, h);
    const lists = await page.locator('[data-testid="news-story-list"]').evaluateAll((els) => els.map((el) => {
      const body = el.parentElement as HTMLElement;
      const rows = Array.from(el.querySelectorAll<HTMLElement>('[data-testid="news-story"]'));
      return {rows: rows.length, total: Number(el.getAttribute('data-total')), scrolls: body.scrollHeight > body.clientHeight + 1,
        rowH: Math.max(...rows.map((r) => r.getBoundingClientRect().height)),
        headLines: Math.max(...rows.map((r) => { const hd = r.querySelector('p') as HTMLElement; return Math.round(hd.getBoundingClientRect().height / parseFloat(getComputedStyle(hd).lineHeight)); })),
        more: el.querySelector('[data-testid="news-more"]')?.textContent ?? ''};
    }));
    expect(lists.length).toBeGreaterThan(0);
    expect(Math.max(...lists.map((l) => l.rows)), 'a card lists several stories, not one').toBeGreaterThanOrEqual(3);
    for (const l of lists) {
      expect(l.scrolls, 'no inner scroll').toBe(false);
      expect(l.rowH, 'a story row is compact').toBeLessThanOrEqual(70);
      expect(l.headLines, 'headline on at most 2 lines').toBeLessThanOrEqual(2);
      if (l.rows < l.total) expect(l.more).toMatch(/^\+\d+ more/);
    }
    // the card's drawer holds every story of that card in full
    const hasMore = page.getByTestId('news-more').first();
    if (await hasMore.count()) {
      await hasMore.click();
      const drawer = page.locator('.ui-drawer[data-open="true"]');
      await expect(drawer).toBeVisible();
      await expect(drawer.locator('[data-story-full]').first()).toContainText('Fixture summary');
      await expect(drawer.getByRole('link', {name: 'Read original source'}).first()).toHaveAttribute('href', /publisher\.test/);
      await page.keyboard.press('Escape');
    }
    expect(await page.locator('.ui-card').count()).toBeLessThanOrEqual(10);
    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight > innerHeight + 1), 'nothing scrolls the page').toBe(false);
  });
}
