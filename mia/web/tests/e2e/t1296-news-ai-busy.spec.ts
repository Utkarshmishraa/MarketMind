import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_OFF, BOARD_AI_ON} from './support/ops-board-fixture';

// T-1296 (live 22 Oct 10:45 /ai/news): News said 'AI is off: not analysed' while the model was loaded and answering; the
// AI status read had only been slow (the operations board's "AI is running but its status read was too slow"). Now a
// slow read is 'AI busy' with the age of the last good read, at the info level, never 'AI is off'. SIMULATED feed and
// operations board, fixed clock. Fails on the old page: the Feed KPI said 'Stored · AI is off: not analysed' (act).
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();
const FEED = {
  items: [{id: 'a', title: 'Bank results beat estimates (fixture)', url: 'https://publisher.test/a', source: 'Wire | Publisher',
    publishedAt: iso(20 * 60_000), region: 'IN', tickers: ['SBIN'], verification: {sourceCount: 2}}],
  total: 1, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 4, activeSources: 4, sourcesCompleted: 4, refreshing: false}, fetchedAt: iso(30_000),
};
const SLOW = 'AI is running but its status read was too slow (trading never waits on it)';
const ON = {...BOARD_AI_ON, ai: {...BOARD_AI_ON.ai, fetched_at: SHELL_NOW.toISOString()}};
const BUSY = {...BOARD_AI_OFF, ai: {...BOARD_AI_OFF.ai, message: SLOW, reason: 'AIAD did not answer within 8 s (ReadTimeout)'}};

async function open(page: Page, boards: unknown[]) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page);
  let reads = 0;
  await page.route('**/api/operations/board', (r) => r.fulfill(json(boards[Math.min(reads++, boards.length - 1)])));
  await page.route((u) => /\/(api|mia-backend\/server)\/news$/.test(u.pathname), (r) => r.fulfill(json(FEED)));
  await page.goto('/news');
  await expect(page.locator('[data-testid="news-story"]').first()).toBeVisible({timeout: 30_000});
  return () => reads;
}

test('a slow AI status read from the start says AI busy, never AI is off', async ({page}) => {
  await open(page, [BUSY]);
  const feed = page.locator('[data-kpi="feed"]');
  await expect(feed).toContainText('AI busy');
  await expect(feed).not.toContainText('AI is off');
  await expect(feed).not.toHaveAttribute('data-state', 'act');
  await feed.click();
  const state = page.locator('.ui-drawer').getByTestId('news-feed-state');
  await expect(state).toHaveAttribute('data-ai', 'busy');
  await expect(state).not.toContainText('AI is off');
  await expect(state).toContainText('AI is running and busy answering');
});

test('AI answered, then a slow read: AI busy with the age of the last good status', async ({page}) => {
  const reads = await open(page, [ON, BUSY]);
  const feed = page.locator('[data-kpi="feed"]');
  await expect(feed).toContainText('all sources read');
  await page.clock.runFor(16_000);            // the next board poll (OPS_BOARD_POLL_MS 15 s) gets the slow read
  await expect.poll(reads).toBeGreaterThan(1);
  await expect(feed).toContainText(/AI busy · status \d+ s old/);
  await expect(feed).not.toContainText('AI is off');
});
