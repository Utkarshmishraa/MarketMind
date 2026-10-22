import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

for (const [age, state] of [[40, 'LIVE'], [57600, 'STALE']] as const) {
  test(`System card shows ${state} when age is ${age}s against its server-supplied budget`, async ({page}) => {
    await page.clock.setFixedTime(new Date(BOARD_AT));
    const board = {...BOARD_AI_ON, cards: BOARD_AI_ON.cards.map(card => card.id === 'decisions'
      ? {...card, freshness: {age_seconds: age, budget_seconds: 300, over_budget: false, market_trading: true}} : card)};
    await page.route('**/api/operations/board', route => route.fulfill({json: board}));
    await page.goto('/system');
    const card = page.locator('#system-decisions');
    await expect(card.locator(`[data-state="${state}"]`)).toContainText(age > 300 ? 'data 16 h old' : 'data 40 s old');
    if (state === 'STALE') await expect(card.locator('[data-state="LIVE"]')).toHaveCount(0);
  });
}
