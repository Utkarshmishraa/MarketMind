import {test, expect} from './support/test';
import {BASE_URL} from './support/env';

// T-1245 (owner 22 Oct: "user can also play along with their own strategies and apply their rules"): the "My
// strategies" tab on /backtesting. Mocked backend with a fixed clock; the mock keeps a little state so a save, a new
// version and an activation show up the way the decisions service returns them. Before T-1245 the page had no such
// tab, so every test here fails on the old behaviour.
// FUNCTIONAL: dropdowns from the catalogue, save -> version list, refusal shows every problem, activate / 5-limit,
// server numbers shown as given. UX: a trader sees at a glance it is RESEARCH · USER (never an alert or a trade),
// which strategies are ACTIVE, and how old the night result is (its night date).
const FIXED_NOW = new Date('2026-10-22T19:00:00+05:30');
const LABEL = 'RESEARCH · USER STRATEGY · replay on development data only · never an alert or a trade · UNPROVEN';
const CATALOGUE = {
  label: LABEL,
  indicators: [
    {id: 'close', label: 'Close price', scale: 'price', params: {}},
    {id: 'ema', label: 'EMA', scale: 'price', params: {length: [9, 21, 44]}},
    {id: 'sma', label: 'SMA', scale: 'price', params: {length: [20, 50]}},
    {id: 'vwap', label: 'Session VWAP', scale: 'price', params: {}, unavailable: 'VWAP is unavailable on an index: an index has no traded volume (D-002)'},
    {id: 'supertrend', label: 'Supertrend line', scale: 'price', params: {period: [7, 10], multiplier: [2, 3]}},
    {id: 'rsi', label: 'RSI (Wilder)', scale: 'oscillator', params: {length: [7, 14]}, value_range: [0, 100]},
    {id: 'atr', label: 'ATR (Wilder)', scale: 'points', params: {length: [14]}, value_range: [0, 5000]},
  ],
  comparators: ['>', '<', '>=', '<=', 'crosses_above', 'crosses_below'], condition_kinds: ['compare_value', 'compare_indicator'],
  instruments: ['NIFTY 50', 'NIFTY BANK'], directions: ['CE', 'PE'], timeframes: ['1m', '5m', '15m'],
  session: {earliest_entry: '09:20', latest_entry: '15:00', latest_exit: '15:20'},
  stop_atr: [0.5, 3], target_r: [0.5, 4], max_active: 5, max_conditions: 5,
};
const RUN = {run_id: 'usr_seed-2026-10-21', strategy_id: 'usr_seed', version: 1, night: '2026-10-21', status: 'COMPLETE', split: 'DEVELOPMENT',
  finished_at: '2026-10-21T21:05:00+00:00', label: LABEL,
  result: {trades: 42, sessions: 42, target_rate: 0.4762, mean_r: 0.1905, mean_r_ci95: [-0.12, 0.51], basis: 'UNDERLYING ONLY · gross R · development sessions only',
    split: {development: ['2025-11-03', '2026-07-31'], development_sessions: 180, holdout_sessions_excluded: 60}}};

type Strategy = {strategy_id: string; active: boolean; updated_at: string; label: string; latest: any; versions: any[]};

async function mockBackend(page: import('@playwright/test').Page, {refuse = false, activeAtLimit = false, runStatus = RUN.status} = {}) {
  const appOrigin = new URL(BASE_URL).origin;
  const posts: {path: string; body: any}[] = [];
  const seedSpec = {name: 'Seed EMA cross', instrument: 'NIFTY 50', direction: 'CE', timeframe: '5m', entry_from: '09:30', entry_until: '14:30', exit_by: '15:10',
    stop_atr: 1, target_r: 1.5, conditions: [{kind: 'compare_indicator', left: {indicator: 'close'}, op: 'crosses_above', right: {indicator: 'ema', length: 21}}]};
  const store: Strategy[] = [{strategy_id: 'usr_seed', active: true, updated_at: '2026-10-21T12:00:00+00:00', label: LABEL,
    latest: {version: 1, name: seedSpec.name, spec: seedSpec, fingerprint: 'a1', created_at: '2026-10-21T12:00:00+00:00'},
    versions: [{version: 1, name: seedSpec.name, spec: seedSpec, fingerprint: 'a1', created_at: '2026-10-21T12:00:00+00:00'}]}];
  const listBody = () => ({label: LABEL, strategies: store, active: activeAtLimit ? 5 : store.filter(s => s.active).length, max_active: 5});
  await page.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/') && !url.pathname.startsWith('/mia-backend/')) return route.continue();
    const p = url.pathname;
    if (p.endsWith('/strategy-lab/user-strategies/catalogue')) return route.fulfill({json: CATALOGUE});
    if (p.endsWith('/strategy-lab/user-strategies/results')) return route.fulfill({json: {label: LABEL, runs: [{...RUN, status: runStatus}], note: 'n'}});
    if (p.endsWith('/strategy-lab/user-strategies') && request.method() === 'GET') return route.fulfill({json: listBody()});
    if (p.endsWith('/strategy-lab/user-strategies') && request.method() === 'POST') {
      const body = request.postDataJSON();
      posts.push({path: p, body});
      if (refuse) return route.fulfill({status: 422, json: {detail: {message: 'strategy refused', problems: ['name: 1-60 letters, digits, spaces or . _ - ( )', 'stop_atr must be a number from 0.5 to 3']}}});
      const created = '2026-10-22T13:30:00+00:00';
      if (body.strategy_id) {
        const s = store.find(x => x.strategy_id === body.strategy_id)!;
        const v = {version: s.versions.length + 1, name: body.spec.name, spec: body.spec, fingerprint: `v${s.versions.length + 1}`, created_at: created};
        s.versions.unshift(v); s.latest = v;
        return route.fulfill({status: 201, json: s});
      }
      const v = {version: 1, name: body.spec.name, spec: body.spec, fingerprint: 'n1', created_at: created};
      const s = {strategy_id: 'usr_new', active: false, updated_at: created, label: LABEL, latest: v, versions: [v]};
      store.unshift(s);
      return route.fulfill({status: 201, json: s});
    }
    const toggle = /\/strategy-lab\/user-strategies\/([^/]+)\/(activate|deactivate)$/.exec(p);
    if (toggle && request.method() === 'POST') {
      posts.push({path: p, body: null});
      if (activeAtLimit && toggle[2] === 'activate') return route.fulfill({status: 409, json: {detail: 'at most 5 strategies can be active; deactivate one first'}});
      const s = store.find(x => x.strategy_id === toggle[1])!;
      s.active = toggle[2] === 'activate';
      return route.fulfill({json: s});
    }
    if (p.endsWith('/api/orchestrator/backtest/families')) return route.fulfill({json: {state: 'EMPTY', families: [], freshness: {stale: false}}});
    if (p.includes('/api/backtest/runs')) return route.fulfill({json: {runs: []}});
    return route.fulfill({status: 503, json: {detail: 'not mocked'}});
  });
  return posts;
}

async function openTab(page: import('@playwright/test').Page) {
  // T-1403 P6: My strategies is a card of Backtest › Run a test (the results tabs became header tabs)
  await page.goto('/backtesting?tab=run');
  // on a phone the grid shows four rows and the rest sits behind "More (n)" (layoutCards), which opens the drawer
  await expect(page.locator('[data-card="mine"], [data-card="more"]').first()).toBeVisible({timeout: 30_000});
  if (!(await page.locator('[data-card="mine"]').count())) await page.locator('[data-card="more"]').click();
  return page.getByTestId('my-strategies');
}

test('T-1245 unknown night result status uses plain wording', async ({page}) => {
  await page.clock.setFixedTime(FIXED_NOW);
  await mockBackend(page, {runStatus: 'NEW_BACKEND_STATE'});
  const panel = await openTab(page);
  const run = panel.locator('#strategy-usr_seed').getByTestId('strategy-run');
  await expect(run).toContainText('Result status not available · version 1');
  await expect(run).not.toContainText('NEW_BACKEND_STATE');
});

for (const [width, height] of [[1366, 768], [390, 844]] as const) {
  test(`T-1245 My strategies: research label, active card and the server's night result at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height});
    await page.clock.setFixedTime(FIXED_NOW);
    await mockBackend(page);
    const panel = await openTab(page);
    await expect(panel.getByTestId('my-strategies-label')).toContainText('RESEARCH · USER');
    await expect(panel.getByTestId('my-strategies-label')).toContainText('never an alert or a trade');
    const card = panel.locator('#strategy-usr_seed');
    await expect(card.getByRole('heading', {name: 'Seed EMA cross'})).toBeVisible();
    await expect(card.getByRole('status', {name: /ACTIVE/})).toBeVisible();
    await expect(card).toContainText('Close price crosses above EMA(21)');
    const run = card.getByTestId('strategy-run');
    await expect(run).toContainText('night of 2026-10-21');           // fresh vs stale: the night it belongs to
    await expect(run).toContainText('42');
    await expect(run).toContainText('48%');
    await expect(run).toContainText('+0.19 R');
    await expect(run).toContainText('60 holdout sessions never looked at');
    await expect(panel).toContainText('never ranked against the idea families');
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, 'no sideways page scroll').toBeLessThanOrEqual(1);
  });
}

test('T-1245 the builder offers only catalogue choices and saves a new strategy', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const posts = await mockBackend(page);
  const panel = await openTab(page);
  const form = panel.getByRole('form', {name: 'New strategy'});
  await expect(form.locator('textarea')).toHaveCount(0);                 // no formula box anywhere
  for (const side of ['left', 'right']) {                              // both operands of a series condition offer VWAP
    await expect(form.getByLabel(`Condition 1 ${side} indicator`).getByRole('option', {name: /Session VWAP \(unavailable on an index\)/})).toBeDisabled();
  }
  await form.getByLabel('Name').fill('RSI push');
  await form.getByLabel('Direction').selectOption('PE');
  await form.getByLabel('Condition 1 type').selectOption('compare_value');
  await form.getByLabel('Condition 1 left indicator').selectOption('rsi');
  await form.getByLabel('Condition 1 comparator').selectOption('crosses_below');
  await form.getByLabel('Condition 1 number').fill('40');
  await form.getByRole('button', {name: 'Add condition'}).click();
  await expect(form.getByTestId('strategy-condition')).toHaveCount(2);
  await form.getByRole('button', {name: 'Save strategy'}).click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0].body).toMatchObject({strategy_id: null, spec: {name: 'RSI push', direction: 'PE',
    conditions: [{kind: 'compare_value', left: {indicator: 'rsi', length: 14}, op: 'crosses_below', value: 40}, {kind: 'compare_indicator'}]}});
  const card = panel.locator('#strategy-usr_new');
  await expect(card.getByRole('heading', {name: 'RSI push'})).toBeVisible();
  await expect(card.getByRole('status', {name: /OFF/})).toBeVisible();
  await expect(card).toContainText('No night run yet');
});

test('T-1245 editing saves a new version and activation follows the server', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  const posts = await mockBackend(page);
  const panel = await openTab(page);
  const card = panel.locator('#strategy-usr_seed');
  await card.getByRole('button', {name: 'Edit'}).click();
  const form = panel.getByRole('form', {name: 'New version of Seed EMA cross'});
  await form.getByLabel('Target (R)').selectOption('2');
  await form.getByRole('button', {name: 'Save as new version'}).click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0].body.strategy_id).toBe('usr_seed');
  await expect(card.getByText('2 versions')).toBeVisible();
  await card.getByText('2 versions').click();
  await expect(card).toContainText('v1 · saved 2026-10-21 12:00 UTC');
  await card.getByRole('button', {name: 'Deactivate'}).click();
  await expect(card.getByRole('status', {name: /OFF/})).toBeVisible();
  expect(posts.at(-1)!.path).toMatch(/usr_seed\/deactivate$/);
});

test('T-1245 a refused save lists every problem and stores nothing', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockBackend(page, {refuse: true});
  const panel = await openTab(page);
  const form = panel.getByRole('form', {name: 'New strategy'});
  await form.getByLabel('Name').fill('bad');
  await form.getByRole('button', {name: 'Save strategy'}).click();
  const problems = form.getByTestId('strategy-problems');
  await expect(problems).toContainText('Not saved');
  await expect(problems.getByRole('listitem')).toHaveCount(2);
  await expect(panel.locator('#strategy-usr_new')).toHaveCount(0);
});

test('T-1245 at five active strategies a sixth cannot be activated', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(FIXED_NOW);
  await mockBackend(page, {activeAtLimit: true});
  const panel = await openTab(page);
  const form = panel.getByRole('form', {name: 'New strategy'});
  await form.getByLabel('Name').fill('Sixth');
  await form.getByRole('button', {name: 'Save strategy'}).click();
  const card = panel.locator('#strategy-usr_new');
  await expect(card.getByRole('button', {name: 'Activate'})).toBeDisabled();
  await expect(panel).toContainText('5 of 5 active');
});
