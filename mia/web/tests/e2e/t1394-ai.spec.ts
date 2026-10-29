import {test, expect, type Page} from './support/test';
import {LAYOUT} from '../../lib/ui-layout.js';
import {SHELL_NOW, mockShell} from './support/shell-fixtures';
import {BOARD_AI_OFF, BOARD_AI_ON} from './support/ops-board-fixture';

// T-1403 (T-1394 section 6.9; owner 23 Oct ~04:00: "do the AI screens next"): System › AI and News › Knowledge on the
// one-layout template. SIMULATED operations board (support/ops-board-fixture), fixed clock, layout numbers from the one
// config. Fails on the old app: /ai was a separate AI board with its own tabs, the Knowledge card sat in News, no KPI
// strip, no provider label. FUNCTIONAL: KPIs from the board's ai.* fields with ages, AI off said plainly, provider label
// on the AI surface, redirects. UX: one screen at 1366 and 1920 (no page scroll), KPI count from the config, no shift.
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});

async function open(page: Page, path: string, board: unknown, size = LAYOUT.viewports.laptop, modelState = 'loaded') {
  await page.setViewportSize({width: size.w, height: size.h});
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', route => route.fulfill(json({...(board as object), computed_at: SHELL_NOW.toISOString(),
    ai: {...(board as {ai: object}).ai, ...((board as {ai: {fetched_at?: string}}).ai.fetched_at ? {fetched_at: new Date(SHELL_NOW.getTime() - 40_000).toISOString()} : {})}})));
  await page.route('**/ai/model', route => route.fulfill(json({state: modelState, checked_at: new Date(SHELL_NOW.getTime() - 30_000).toISOString(), models: [{name: 'qwen2.5:7b-instruct'}]})));
  await page.addInitScript(() => {
    (window as any).__cls = 0;
    new PerformanceObserver(l => { for (const e of l.getEntries() as any[]) if (!e.hadRecentInput) (window as any).__cls += e.value; }).observe({type: 'layout-shift', buffered: true});
  });
  await page.goto(path);
  await expect(page.locator('.ui-kpis[data-kpi-ready="true"]')).toBeVisible({timeout: 30_000});
}

for (const [size, bp] of [[LAYOUT.viewports.laptop, '1366'], [LAYOUT.viewports.desktop, '1920']] as const) {
  test(`T-1403 System › AI at ${size.w}x${size.h}: KPIs with ages, cards, provider label, one screen`, async ({page}) => {
    await open(page, '/system?tab=ai', BOARD_AI_ON, size);
    await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'AI'})).toHaveAttribute('aria-current', 'page');
    await expect(page).toHaveTitle('System · AI · MarketMind');
    const kpis = page.locator('.ui-kpi:not([data-kpi-hidden])');
    await expect(kpis).toHaveCount(LAYOUT.bp[bp].kpis);
    await expect(page.locator('[data-kpi="ai"]')).toContainText('Ready');
    await expect(page.locator('[data-kpi="ai"]')).toContainText('qwen2.5 7b');
    // T-1445: a fresh figure shows no ticking age (was '40 s'); its exact time is in the tooltip
    await expect(page.locator('[data-kpi="ai"] .ui-kpi-age')).toHaveText('');
    await expect(page.locator('[data-kpi="ai"]')).toHaveAttribute('title', /updated \d\d:\d\d:\d\d/);
    await expect(page.locator('[data-kpi="p95"]')).toContainText('6.4');
    await expect(page.locator('[data-kpi="pass"]')).toContainText('88');
    // the AI surface carries its provider and "not advice"; nothing approves, sizes or places a trade
    await expect(page.locator('[data-ai-label="on"]').first()).toHaveText('AI · qwen2.5:7b-instruct · local · not advice');   // spec 6.9: the label names the model
    await expect(page.locator('[data-card="start"]').getByRole('button', {name: 'Start AI'})).toBeDisabled();   // already loaded
    await expect(page.locator('[data-card="model"]')).toContainText('qwen2.5:7b-instruct');
    await expect(page.locator('[data-card="tasks"]')).toContainText('Desk answers and explanations');
    const f = await page.evaluate(() => ({scroll: document.scrollingElement!.scrollHeight > innerHeight + 1,
      cut: [...document.querySelectorAll<HTMLElement>('.ui-kpi:not([data-kpi-hidden]) .ui-kpi-value')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)}));
    expect(f.scroll, 'nothing scrolls the page').toBe(false);
    expect(f.cut, 'no KPI value is cut off').toEqual([]);
    expect(await page.evaluate(() => (window as any).__cls), 'no layout shift').toBeLessThanOrEqual(0.001);
    await expect(page.locator('[data-page="ai-board"]')).toHaveCount(0);   // the old AI board is gone
  });
}

test('T-1403 System › AI with the AI off: the page works and says so; no number is invented', async ({page}) => {
  // AI off = AIAD answers its model check with "idle" (no model loaded) and the activity report is not there (T-1329:
  // the AI KPI follows the model's own check; an unreadable report alone never says "off")
  await open(page, '/system?tab=ai', BOARD_AI_OFF, LAYOUT.viewports.laptop, 'idle');
  await expect(page.locator('main[data-page="system-ai"]')).toHaveAttribute('data-ai', 'off');
  await expect(page.locator('[data-kpi="ai"]')).toContainText('Idle');
  await expect(page.locator('[data-kpi="p50"] .ui-kpi-value')).toHaveText('Not available');
  await expect(page.locator('[data-card="start"]')).toContainText('The model is not loaded.');
  await expect(page.locator('[data-card="start"]').getByRole('button', {name: 'Start AI'})).toBeEnabled();
  await expect(page.locator('[data-card="activity"]')).toContainText('Activity figures not available');
});

test('T-1403 News › Knowledge: what the AI knows, with ages; the drawer explains a KPI', async ({page}) => {
  await open(page, '/news?tab=knowledge', BOARD_AI_ON);
  await expect(page.getByTestId('page-tabs').getByRole('link', {name: 'Knowledge'})).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-kpi="docs"]')).toContainText('1,840');
  await expect(page.locator('[data-kpi="today"]')).toContainText('64');
  await expect(page.locator('[data-kpi="ratings"]')).toContainText('None');
  await expect(page.locator('[data-card="read"]')).toContainText('Market events');   // T-1473: the collection name in words (live 23 Oct: AIAD's sourceType named, ai-screens sourceTypeLabel)
  await expect(page.locator('[data-card="where"]')).toContainText('labelled');
  await page.locator('[data-kpi="docs"]').click();
  await expect(page.locator('.ui-drawer')).toHaveAttribute('data-open', 'true');
  await expect(page.locator('.ui-drawer [data-fact="source"] dd')).toHaveText('ai.knowledge.documents');   // T-1512: a fact row
  await page.keyboard.press('Escape');
  await expect(page.locator('.ui-drawer')).toHaveAttribute('data-open', 'false');
});

test('T-1403 old AI routes land on their new tabs; the stories stay on News', async ({page}) => {
  await page.clock.setFixedTime(SHELL_NOW);
  await mockShell(page);
  await page.route('**/api/operations/board', route => route.fulfill(json(BOARD_AI_ON)));
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/ai');
  await expect(page).toHaveURL(/\/system\?tab=ai$/);
  await page.goto('/ai/news');
  await expect(page).toHaveURL(/\/news$/);
  await expect(page.getByTestId('shell-header').getByRole('link', {name: 'News'})).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('knowledge-card')).toHaveCount(0);   // knowledge is its own tab now
  await page.goto('/chat');
  await expect(page).toHaveURL(/\/news\?tab=knowledge$/);
});

test('T-1403 / T-1329 activity report unreadable but the model answers: AI shows its own state, never "AI is off"', async ({page}) => {
  await open(page, '/system?tab=ai', BOARD_AI_OFF, LAYOUT.viewports.laptop, 'loaded');
  await expect(page.locator('[data-kpi="ai"]')).toContainText('Ready');
  await expect(page.locator('[data-ai-label="off"]')).toHaveCount(0);
  await expect(page.locator('[data-kpi="p50"]')).toHaveAttribute('title', /activity report is not available/);
  await expect(page.locator('[data-card="activity"]')).toContainText('Activity figures not available');
});
