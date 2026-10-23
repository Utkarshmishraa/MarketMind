import {test, expect} from './support/test';
import {BOARD_AI_OFF, BOARD_AT} from './support/ops-board-fixture';

for (const state of ['loaded', 'idle', 'unavailable'] as const) {
  test(`AI has one model status for ${state} even when the activity report is unavailable`, async ({page}) => {
    await page.setViewportSize({width: 1366, height: 768});
    await page.clock.setFixedTime(new Date(BOARD_AT));
    await page.route('**/api/operations/board', route => route.fulfill({json: {
      ...BOARD_AI_OFF, ai: {...BOARD_AI_OFF.ai, reason: 'ReadTimeout: SIMULATED activity read timed out'},
    }}));
    await page.route('**/ai/model', route => route.fulfill({json: {
      state, checked_at: BOARD_AT, models: state === 'loaded' ? [{name: 'SIMULATED local model'}] : [],
      ...(state === 'unavailable' ? {detail: 'ReadTimeout: SIMULATED model check timed out'} : {}),
    }}));
    await page.goto('/system?tab=ai');   // T-1403: System › AI
    const card = page.locator('[data-card="start"]');
    await expect(card.getByRole('status')).toHaveCount(1);
    await expect(card).toContainText(state === 'loaded' ? 'The model is loaded.'
      : state === 'idle' ? 'The model is not loaded.' : 'The AI status check did not answer.');
    await expect(page.getByText('AI off', {exact: true})).toHaveCount(0);
    await expect(page.locator('[data-ai-label="off"]'), 'an unreadable activity report never says the AI is off').toHaveCount(0);
    await expect(page.getByTestId('system-card-ai')).toHaveCount(0);
    await expect(page.getByText('ReadTimeout: SIMULATED activity read timed out', {exact: true})).toBeHidden();
    await expect(page.locator('[data-card="activity"]')).toContainText('Activity figures not available');
    await expect(card.getByRole('button', {name: 'Start AI'})).toBeEnabled({enabled: state === 'idle'});
    await expect(page.locator('[data-page="system-ai"]')).toHaveScreenshot(`t1329-ai-${state}.png`);
  });
}
