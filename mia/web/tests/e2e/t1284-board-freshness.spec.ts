import {test, expect} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

// T-1284: a service card judges its data age against the budget the server sends. T-1394 port (System › Health on the
// one-layout template): the service is the card [data-card="svc-decisions"]; its body line carries the age ("data 40 s
// old (budget 5 min)") and the card's state is the template state (stale = greyed with the STALE look), replacing the old
// #system-decisions [data-state="LIVE" | "STALE"] chip. Same facts: the age in words and LIVE vs STALE against the budget.
for (const [age, state] of [[40, 'LIVE'], [57600, 'STALE']] as const) {
  test(`System card shows ${state} when age is ${age}s against its server-supplied budget`, async ({page}) => {
    await page.clock.setFixedTime(new Date(BOARD_AT));
    const board = {...BOARD_AI_ON, cards: BOARD_AI_ON.cards.map(card => card.id === 'decisions'
      ? {...card, freshness: {age_seconds: age, budget_seconds: 300, over_budget: false, market_trading: true}} : card)};
    await page.route('**/api/operations/board', route => route.fulfill({json: board}));
    await page.goto('/system');
    const card = page.locator('[data-card="svc-decisions"]');
    await expect(card).toContainText(age > 300 ? 'data 16 h old' : 'data 40 s old', {timeout: 30_000});
    if (state === 'STALE') await expect(card).toHaveAttribute('data-state', 'stale');
    else await expect(card).not.toHaveAttribute('data-state', 'stale');
  });
}
