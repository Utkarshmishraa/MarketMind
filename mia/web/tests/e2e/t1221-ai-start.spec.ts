import {test, expect, type Page} from './support/test';
import {SHELL_MACHINE_PATH, isConfigContext} from './support/config-context';
import {BASE_URL} from './support/env';
import {BOARD_AI_ON, NEWS_BODY} from './support/ops-board-fixture';

// T-1221 (owner 22 Oct 2026): "a Start AI button. default should be on in market hours and need basis when required".
// Every backend body is a SIMULATED fixture; anything unmocked is refused. Clock fixed to Thursday 22 Oct 2026, 19:30
// IST (outside the 08:55-15:45 window, when the owner starts the model on need). Fails on the old app: the AI page had
// no Start AI button and no model state card.
// FUNCTIONAL: Idle -> click Start AI -> one POST /ai/model/warm -> Loading -> Loaded, each with the time of the check.
// UX: the state is one word with a shape; the button is disabled while loading, loaded or unavailable, and says why.
const AT = '2026-10-22T14:00:00.000Z';
const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', body: JSON.stringify(body)});

async function mock(page: Page, states: unknown[]) {
  const app = new URL(BASE_URL).origin;
  const seen = {posts: 0, reads: 0};
  let phase = 0;
  await page.clock.setFixedTime(new Date(AT));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin === app && !url.pathname.startsWith('/mia-backend/') && (!url.pathname.startsWith('/api/') || url.pathname === SHELL_MACHINE_PATH)) return route.continue();
    if (isConfigContext(url)) return route.fallback();
    if (url.pathname.endsWith('/ai/model/warm') && request.method() === 'POST') {
      seen.posts += 1; phase = 1;
      return route.fulfill(json({state: 'loading', started: true, checked_at: '2026-10-22T14:00:05+00:00', models: []}, 202));
    }
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) return route.abort();
    if (url.pathname.endsWith('/ai/model')) {
      seen.reads += 1;
      const body = states[Math.min(phase, states.length - 1)];
      if (phase >= 1) phase += 1;   // after the start: loading once, then the next state
      return route.fulfill(json(body));
    }
    if (url.pathname.endsWith('/api/operations/board')) return route.fulfill(json(BOARD_AI_ON));
    if (url.pathname.endsWith('/broker/kite/status')) return route.fulfill(json({connected: true, hasCredentials: true}));
    if (url.pathname.endsWith('/news')) return route.fulfill(json(NEWS_BODY));
    return route.fulfill(json({detail: 'e2e fixture: not mocked'}, 503));
  });
  return seen;
}

const IDLE = {state: 'idle', checked_at: '2026-10-22T14:00:00+00:00', models: []};
const LOADING = {state: 'loading', checked_at: '2026-10-22T14:00:06+00:00', models: []};
const LOADED = {state: 'loaded', checked_at: '2026-10-22T14:01:00+00:00', models: [{name: 'qwen3.5:9b', expires_at: '2026-10-22T20:01:00+05:30'}]};

for (const [name, size] of [['desktop', {width: 1366, height: 768}], ['phone', {width: 390, height: 844}]] as const) {
  test(`T-1221 Start AI loads the model on need and shows Idle, Loading, Loaded with the check time (${name})`, async ({page}) => {
    await page.setViewportSize(size);
    const seen = await mock(page, [IDLE, LOADING, LOADED]);
    await page.goto('/system?tab=ai');   // T-1403: System › AI
    const card = page.locator('[data-card="start"]');
    await expect(card.locator('[data-state="OFF"]')).toContainText('Idle');
    await expect(card).toContainText('checked 19:30 IST');
    const start = card.getByRole('button', {name: 'Start AI'});
    await expect(start).toBeEnabled();
    await start.click();
    await expect.poll(() => seen.posts).toBe(1);
    await expect(card.locator('[data-state="DELAYED"]')).toContainText('Loading');
    await expect(card.getByRole('button', {name: 'Starting AI...'})).toBeDisabled();
    await expect(card.locator('[data-state="LIVE"]')).toContainText('Loaded', {timeout: 10_000});   // the 3 s loading poll
    await expect(card).toContainText('checked 19:31 IST');
    await expect(card).toContainText('Model: qwen3.5:9b');
    await expect(card.getByRole('button', {name: 'Start AI'})).toBeDisabled();
    expect(seen.posts, 'one start, never repeated by itself').toBe(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no sideways scroll').toBe(true);
  });
}

test('T-1221 AI service off: Unavailable, Start AI disabled, the reason in words, the board still works', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  const seen = await mock(page, [{state: 'unavailable', checked_at: '2026-10-22T14:00:00+00:00', detail: 'AI service unreachable (ConnectError): it may be off'}]);
  await page.goto('/system?tab=ai');   // T-1403: System › AI
  const card = page.locator('[data-card="start"]');
  await expect(card.locator('[data-state="UNAVAILABLE"]')).toContainText('Unavailable');
  await expect(card).toContainText('it may be off');
  await expect(card.getByRole('button', {name: 'Start AI'})).toBeDisabled();
  await expect(page.getByTestId('system-card-ai')).toHaveCount(0);   // T-1329: one model status, no second service verdict
  expect(seen.posts).toBe(0);
});
