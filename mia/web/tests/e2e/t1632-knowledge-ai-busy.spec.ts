import {test, expect, type Page} from './support/test';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_OFF, BOARD_AI_ON} from './support/ops-board-fixture';

// T-1632 (from T-1296): News › Knowledge still showed the operations board's slow-read text ("AI is running but its
// status read was too slow") on its cards and KPIs and an "AI is off" chip, while News said 'AI busy · status N s old'.
// Now Knowledge uses the same rule (components/ai/model.ts aiStatus via useAiStatus). SIMULATED operations board, fixed
// clock. Fails on the old page: the 'What it has read' card gave the slow-read text and the chip said AI is off.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const SLOW = 'AI is running but its status read was too slow (trading never waits on it)';
const ON = {...BOARD_AI_ON, ai: {...BOARD_AI_ON.ai, fetched_at: SHELL_NOW.toISOString()}};
const BUSY = {...BOARD_AI_OFF, ai: {...BOARD_AI_OFF.ai, message: SLOW, reason: 'AIAD did not answer within 8 s (ReadTimeout)'}};

async function open(page: Page, boards: unknown[]) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.install({time: SHELL_NOW});
  await mockShell(page);
  let reads = 0;
  await page.route('**/api/operations/board', (r) => r.fulfill(json(boards[Math.min(reads++, boards.length - 1)])));
  await page.goto('/news?tab=knowledge');
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
  return () => reads;
}

test('a slow AI status read on Knowledge says AI busy, never the slow-read text or AI is off', async ({page}) => {
  await open(page, [BUSY]);
  const screen = page.locator('[data-page="news-knowledge"]');
  await expect(screen).toHaveAttribute('data-ai', 'busy');
  const read = page.locator('[data-card="read"]');
  await expect(read).toContainText('AI busy');
  await expect(screen).not.toContainText('status read was too slow');
  await expect(read.locator('[data-ai-label="off"]')).toHaveCount(0);
  await expect(page.locator('[data-kpi="docs"]')).toHaveAttribute('title', /AI busy/);
});

test('AI answered, then a slow read: Knowledge says AI busy with the age of the last good status', async ({page}) => {
  const reads = await open(page, [ON, BUSY]);
  const read = page.locator('[data-card="read"]');
  await expect(read).toContainText('News stories');
  await page.clock.runFor(16_000);            // the next board poll (OPS_BOARD_POLL_MS 15 s) gets the slow read
  await expect.poll(reads).toBeGreaterThan(1);
  await expect(read).toContainText(/AI busy · status \d+ s old/);
  await expect(page.locator('[data-page="news-knowledge"]')).not.toContainText('status read was too slow');
});
