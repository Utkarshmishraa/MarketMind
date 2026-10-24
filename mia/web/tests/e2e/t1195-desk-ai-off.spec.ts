// T-1195: with the AI service stopped (on-demand host) the Desk's AI note says "AI is off: start it on System", never
// "AI assistant unavailable: AIAD unreachable: ConnectError". A real AI failure keeps the unavailable wording.
// SIMULATED desk fixture with a fixed clock; the explain route is mocked. No AI, no Kite, no orders.
import {test, expect, type Page} from './support/test';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });

async function openWithExplain(page: Page, explain: Record<string, unknown>) {
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/desk/ai/explain') ? explain : undefined)});
  await readyNew(page);
  await selectNew(page, 'q:25100');
  return caseCard(page, 'ai');
}

test('desk-ai-off: a stopped AI is the plain off state', async ({page}) => {
  const ai = await openWithExplain(page, {available: false, reason: 'AI is off: start it on System', ai_off: true, label: 'AI-written'});
  await expect(ai.locator('[data-testid="ai-off"]')).toHaveText('AI is off: start it on System', {timeout: 30_000});
  expect(await ai.innerText()).not.toMatch(/unavailable|unreachable|ConnectError|error/i);
});

test('desk-ai-off: a real AI failure still says unavailable with its reason', async ({page}) => {
  const ai = await openWithExplain(page, {available: false, reason: 'AIAD HTTP 401', label: 'AI-written'});
  await expect(ai.locator('[data-testid="ai-block"]').first()).toContainText('AI assistant unavailable: AIAD HTTP 401', {timeout: 30_000});
  await expect(ai.locator('[data-testid="ai-off"]')).toHaveCount(0);
});
