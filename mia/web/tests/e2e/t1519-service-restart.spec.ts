import {test, expect, type Page} from './support/test';
import {BOARD_AI_ON, BOARD_AT} from './support/ops-board-fixture';

// T-1519 (owner 23 Oct: "if any service is failing user should get details on how to restart it or just a button for
// it"). SIMULATED board + restart state (GET /api/system/restart, the host watchdog's restarts.json), fixed clock at
// 11:00 IST on a trading day. A failing card's header has Restart…, which opens the drawer: why, what a restart costs,
// the exact command (copy), and Restart behind a confirm dialog; the POST carries {service, reason, confirm_in_session}; the watchdog's answer
// (waiting / done / refused with its reason / failed) shows on the card. A healthy card shows none of it.
const AT = Date.parse(BOARD_AT);
const iso = (minutes: number) => new Date(AT + minutes * 60_000).toISOString();
const svc = (name: string, over: Record<string, unknown> = {}) => ({name, capture: ['live-signals', 'jobs'].includes(name), tier: 1,
  cost: name === 'decisions' ? 'Decisions loses its warm caches (fixture cost text).' : `${name} pauses until healthy (fixture cost text).`,
  command: `docker restart marketmind-prod-${name}`, session_guarded: ['live-signals', 'jobs', 'decisions'].includes(name),
  watchdog_saw: name === 'decisions' ? 'unhealthy 2/3' : '', ...over});
const STATE = {
  schema: 'mm.owner_restarts.v1', available: true, unavailable_reason: null, checked_at: iso(-0.5), interval_seconds: 60,
  services: ['web', 'server', 'decisions', 'trades', 'market-data', 'live-signals', 'jobs'].map(n => svc(n)),
  rules: {budget_per_hour: 2, freeze_ist: '08:15-15:45', in_session_now: true, request_max_age_seconds: 600},
  results: [] as Record<string, unknown>[], pending: null as Record<string, unknown> | null, observed_at: iso(0),
};
const BOARD = {...BOARD_AI_ON, cards: BOARD_AI_ON.cards.map(card => card.id === 'decisions'
  ? {...card, health: 'FAULT', message: 'probe /health/live did not answer (fixture)'} : card)};

/** The failing card's header carries Restart… beside its state chip; it opens the restart help in the drawer. */
async function openRestart(page: Page, name: string) {
  await page.getByTestId(`restart-open-${name}`).click({timeout: 30_000});
  const help = page.locator(`[data-drawer="restart:${name}"]`).getByTestId(`restart-${name}`);
  await expect(help).toBeVisible();
  return help;
}

async function setup(page: Page, state: () => Record<string, unknown>, onPost?: (body: Record<string, unknown>) => {status: number; json: unknown}) {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(BOARD_AT));
  await page.route('**/api/operations/board', route => route.fulfill({json: BOARD}));
  const posts: Record<string, unknown>[] = [];
  await page.route('**/api/system/restart', async route => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      posts.push(body);
      const reply = onPost ? onPost(body) : {status: 202, json: {status: 'queued', request: {id: '0123456789abcdef', service: body.service}, message: 'queued'}};
      return route.fulfill({status: reply.status, json: reply.json});
    }
    return route.fulfill({json: state()});
  });
  await page.goto('/system?view=services');
  return posts;
}

test('a failing card says why, what a restart costs and the command; a healthy card shows no restart', async ({page, context}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await setup(page, () => STATE);
  await expect(page.locator('[data-card="svc-decisions"] .ui-card-head')).toContainText('Error');
  await expect(page.locator('[data-card="svc-decisions"] .ui-card-head')).not.toContainText('FAULT');
  await expect(page.getByTestId('restart-open-decisions')).toHaveText('Restart…');
  const card = await openRestart(page, 'decisions');
  await expect(card.getByTestId('restart-cause')).toContainText('Decisions is not answering its health check.');
  await expect(card.getByTestId('restart-cause')).not.toContainText('FAULT');
  await expect(card.getByTestId('restart-cause')).toContainText('probe /health/live did not answer (fixture)');
  await expect(card.getByTestId('restart-cause')).toContainText('Watchdog: unhealthy 2/3.');
  await expect(card.getByTestId('restart-cost')).toHaveText('Decisions loses its warm caches (fixture cost text).');
  await expect(card.getByTestId('restart-command')).toHaveText('docker restart marketmind-prod-decisions');
  await card.getByRole('button', {name: 'Copy the command docker restart marketmind-prod-decisions'}).click();
  await expect(card.locator('[data-copy-state="done"]')).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('docker restart marketmind-prod-decisions');
  await expect(card.getByRole('button', {name: 'Restart decisions…'})).toBeEnabled();
  await expect(page.locator('[data-card="svc-trades"]')).toBeVisible();
  await expect(page.getByTestId('restart-open-trades')).toHaveCount(0);     // OK card: nothing to restart
});

test('the confirm dialog names the cost and, in session, needs the explicit tick before it asks', async ({page}) => {
  let state: typeof STATE = STATE;
  const posts = await setup(page, () => state, body => {
    state = {...STATE, pending: {id: '0123456789abcdef', service: String(body.service), requested_at: iso(0), confirm_in_session: true}};
    return {status: 202, json: {status: 'queued', request: {id: '0123456789abcdef', service: body.service}, message: 'queued'}};
  });
  const card = await openRestart(page, 'decisions');
  await card.getByRole('button', {name: 'Restart decisions…'}).click();
  const dialog = page.getByTestId('restart-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId('restart-dialog-cost')).toContainText('Decisions loses its warm caches');
  await expect(dialog).toContainText('At most 2 restarts of decisions per hour');
  const submit = dialog.getByRole('button', {name: 'Restart decisions'});
  await expect(submit).toBeDisabled();                                      // market hours: the tick is required
  await dialog.getByTestId('restart-in-session-confirm').check();
  await dialog.getByLabel('Why (kept in the incident log)').fill('Desk frozen since 10:52');
  await submit.click();
  await expect(dialog).toBeHidden();
  expect(posts).toEqual([{service: 'decisions', reason: 'Desk frozen since 10:52', confirm_in_session: true}]);
  const result = card.getByTestId('restart-result');
  await expect(result).toHaveAttribute('data-outcome', 'pending');
  await expect(result).toContainText('Waiting for the host watchdog (asked 11:00 IST; it checks every 60 s).');
  await expect(card.getByRole('button', {name: 'Restart decisions…'})).toBeDisabled();   // one request at a time
  await expect(page.getByTestId('restart-open-decisions')).toHaveText('Restart · waiting');
});

// T-1942: a click on the dialog's backdrop closes it, but never loses a reason the user typed
test('T-1942 a backdrop click closes the confirm dialog unless a reason was typed', async ({page}) => {
  const posts = await setup(page, () => STATE);
  const card = await openRestart(page, 'decisions');
  const dialog = page.getByTestId('restart-dialog');
  await card.getByRole('button', {name: 'Restart decisions…'}).click();
  await expect(dialog).toBeVisible();
  await dialog.locator('h3').click();                                        // inside: stays
  await expect(dialog).toBeVisible();
  await page.mouse.click(5, 5);                                              // the backdrop
  await expect(dialog).toBeHidden();
  await card.getByRole('button', {name: 'Restart decisions…'}).click();
  await dialog.getByLabel('Why (kept in the incident log)').fill('Desk frozen since 10:52');
  await page.mouse.click(5, 5);
  await expect(dialog, 'a typed reason keeps the dialog open').toBeVisible();
  await expect(dialog.getByLabel('Why (kept in the incident log)')).toHaveValue('Desk frozen since 10:52');
  await expect(page.locator('[data-drawer="restart:decisions"]')).toBeVisible();
  expect(posts).toEqual([]);
});

test('outside a guarded service the dialog asks without a tick; Cancel sends nothing', async ({page}) => {
  const posts = await setup(page, () => STATE);
  const web = await openRestart(page, 'web');                               // the fixture's web card is FAULT
  await web.getByRole('button', {name: 'Restart web…'}).click();
  const dialog = page.getByTestId('restart-dialog');
  await expect(dialog.getByTestId('restart-in-session-confirm')).toHaveCount(0);
  await dialog.getByRole('button', {name: 'Cancel'}).click();
  await expect(dialog).toBeHidden();
  expect(posts).toEqual([]);
  await web.getByRole('button', {name: 'Restart web…'}).click();
  await page.getByTestId('restart-dialog').getByRole('button', {name: 'Restart web'}).click();
  await expect(page.getByTestId('restart-dialog')).toBeHidden();
  expect(posts).toEqual([{service: 'web', reason: 'Web is not answering its health check.', confirm_in_session: false}]);
});

for (const [outcome, reason, tone, words] of [
  ['done', 'restarted (all rules passed)', 'ok', 'Restarted 10:58 IST: restarted (all rules passed)'],
  ['refused', 'restart budget used: 2 owner restarts of decisions in the last hour (limit 2); look at its log before another', 'act',
    'Refused 10:58 IST: restart budget used: 2 owner restarts of decisions in the last hour (limit 2)'],
  ['failed', 'docker restart failed: Error response from daemon (fixture)', 'crit', 'Restart failed 10:58 IST: docker restart failed'],
] as const) {
  test(`the watchdog's answer "${outcome}" shows on the card`, async ({page}) => {
    await setup(page, () => ({...STATE, results: [{id: 'aaaaaaaaaaaaaaaa', service: 'decisions', outcome, reason,
      requested_at: iso(-3), decided_at: iso(-2), reason_given: 'fixture'}]}));
    await expect(page.getByTestId('restart-open-decisions')).toHaveText(`Restart · ${outcome}`, {timeout: 30_000});
    await expect(page.getByTestId('restart-open-decisions')).toHaveAttribute('data-tone', tone);
    const result = (await openRestart(page, 'decisions')).getByTestId('restart-result');
    await expect(result).toHaveAttribute('data-outcome', outcome);
    await expect(result).toHaveAttribute('data-tone', tone);
    await expect(result).toContainText(words);
  });
}

test('a refused request (HTTP 429) is said in the dialog; nothing is queued', async ({page}) => {
  await setup(page, () => STATE, () => ({status: 429, json: {detail: 'restart budget used: 2 owner restarts of web in the last hour (limit 2); look at its log before another'}}));
  await (await openRestart(page, 'web')).getByRole('button', {name: 'Restart web…'}).click();
  const dialog = page.getByTestId('restart-dialog');
  await dialog.getByRole('button', {name: 'Restart web'}).click();
  await expect(dialog.getByTestId('restart-request-error')).toContainText('restart budget used: 2 owner restarts of web');
  await expect(dialog).toBeVisible();
});

test('no recent watchdog report: the button is off, the reason and the command stay', async ({page}) => {
  await setup(page, () => ({...STATE, available: false,
    unavailable_reason: 'the host watchdog last reported over 10 min ago: a request would not be picked up; run the command by hand'}));
  const card = await openRestart(page, 'decisions');
  await expect(card.getByTestId('restart-unavailable')).toContainText('run the command by hand');
  await expect(card.getByRole('button', {name: 'Restart decisions…'})).toBeDisabled();
  await expect(card.getByTestId('restart-command')).toHaveText('docker restart marketmind-prod-decisions');
});

test('a closed day with no published freeze says there is no freeze today', async ({page}) => {
  await setup(page, () => ({...STATE, rules: {...STATE.rules, freeze_ist: '', in_session_now: false}}));
  const card = await openRestart(page, 'decisions');
  await expect(card.getByTestId('restart-freeze')).toHaveText('No freeze today.');
});
