import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_ON} from './support/ops-board-fixture';

// T-1485 (design review 23 Oct, sections 8/9 and ticket 14): the story row led with tag text ("mentions SBIN ·
// BusinessLine · via Googl…", before that "BATAINDIA · name match · …") instead of the news. Now each row is: the
// headline (bold, first line), then time and outlet, then the stock chips; no "mentions" / "name match" text and no
// "via Google India Feed 123" on the row (the full attribution stays in the drawer). SIMULATED feed, fixed clock.
// Fails on the old row: chips and "mentions SBIN · BusinessLine · via Google India Feed 123" came before the time.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const FEED = {
  items: [
    {id: 'sbi', title: 'State Bank of India raises deposit rates (fixture)', url: 'https://publisher.test/sbi', source: 'Google India Feed 123 | BusinessLine',
      publishedAt: iso(12 * 60_000), region: 'IN', tickers: ['SBIN'], verification: {sourceCount: 2}},
    {id: 'bata', title: 'Bata India launches a festive campaign (fixture)', url: 'https://publisher.test/bata', source: 'Investing.com',
      publishedAt: iso(40 * 60_000), region: 'IN', tickers: ['BATAINDIA'], verification: {sourceCount: 1}},
    {id: 'two', title: 'Reliance and Infosys lead the index higher (fixture)', url: 'https://publisher.test/two', source: 'Mint Markets',
      publishedAt: iso(70 * 60_000), region: 'IN', tickers: ['RELIANCE', 'INFY'], verification: {sourceCount: 1}},
  ],
  total: 3, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 3, activeSources: 3, sourcesCompleted: 3, refreshing: false}, fetchedAt: iso(30_000),
};

async function open(page: Page, w: number, h: number) {
  await page.setViewportSize({width: w, height: h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', (r) => r.fulfill(json(BOARD_AI_ON)));
  await page.route((u) => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), (r) => r.fulfill(json(FEED)));
  await page.goto('/news');
  await expect(page.locator('[data-testid="news-story"]').first()).toBeVisible({timeout: 30_000});
}

for (const [w, h] of [[1366, 768], [1920, 1080]] as const) {
  test(`News at ${w}x${h}: the headline is the bold first line, then time and outlet, then stock chips`, async ({page}) => {
    await open(page, w, h);
    const rows = await page.locator('[data-testid="news-story"]').evaluateAll((els) => els.map((el) => {
      const lines = Array.from(el.children) as HTMLElement[];
      const meta = el.querySelector('[data-testid="news-story-meta"]') as HTMLElement;
      const kids = Array.from(meta.children) as HTMLElement[];
      const at = (sel: string) => kids.findIndex((k) => k.matches(sel) || !!k.querySelector(sel));
      return {first: lines[0].innerText.trim(), weight: Number(getComputedStyle(lines[0]).fontWeight), text: el.innerText,
        time: at('time'), chip: at('[data-testid="news-symbol-chip"]'), outlet: kids.findIndex((k) => k.tagName === 'SPAN' && !k.querySelector('*') && !k.classList.contains('ui-chip')),
        outletText: (kids.find((k) => k.tagName === 'SPAN' && !k.querySelector('*') && !k.classList.contains('ui-chip'))?.innerText || '').trim(),
        chips: Array.from(meta.querySelectorAll('[data-testid="news-symbol-chip"]')).map((c) => (c as HTMLElement).innerText.trim())};
    }));
    expect(rows.map((r) => r.first).sort(), 'every row starts with its headline').toEqual(FEED.items.map((i) => i.title).sort());
    for (const r of rows) {
      expect(r.weight, 'the headline is bold').toBeGreaterThanOrEqual(600);
      expect(r.text).not.toMatch(/mentions |name match/);
      expect(r.time, 'time first on the second line').toBe(0);
      expect(r.outlet, 'then the outlet').toBe(1);
      expect(r.chip, 'then the stock chips').toBeGreaterThan(r.outlet);
      expect(r.outletText).not.toContain('via ');
    }
    const sbi = rows.find((r) => r.first.startsWith('State Bank'))!;
    expect(sbi.outletText).toBe('BusinessLine');
    expect(sbi.chips).toEqual(['SBIN']);
    // the full attribution (outlet and the feed that carried it) stays in the drawer
    await page.locator('[data-card^="stories-"]').first().locator('.ui-card-title').click();
    await expect(page.locator('.ui-drawer[data-open="true"]')).toContainText('BusinessLine · via Google India Feed 123');
  });
}
