import {test, expect, type Page} from './support/test';
import {type DeskFixture, caseCard, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1601 (part B): the old Desk's chart overlay, TEST replay mode, alert cap / flood line, phone layout and sound, ported to
// the React Desk (/orchestrator; ?desk=new until T-1645), checked on the old Desk's SIMULATED fixture (tests/e2e/desk-fixture.cjs) with
// its fixed clock (11:30 IST). The checks follow the old Desk's own suite (tests/e2e/desk-v2-cases.cjs: chart overlay, TEST
// data, R-101 cap line, flood mode, the phone) and global-alert-sound.spec.ts (one sounding tab). Fails on the old app: the
// React Desk had no key F / chart from a card, no Live | TEST switch, no cap line, no flood line, no phone case (a tapped
// row opened nothing on a phone), and on /orchestrator the shell waited for a Desk frame that never came (silent).

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.afterEach(() => noFramedDeskPaths(fx));
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

const DRAWER = '.ui-drawer[data-open="true"]';

test('chart: key F opens the selected row\'s chart (the shell quick view), it follows the selection, the Levels card opens it too, Esc closes', async ({page}) => {
  await openNew(page, fx);
  await readyNew(page);
  await selectNew(page, 'pos:p3');
  await page.locator('body').press('f');
  const qv = page.locator('.ui-drawer[data-drawer="quick-view"]');
  await expect(qv).toBeVisible();
  await expect(qv.getByTestId('quick-view')).toHaveAttribute('data-symbol', /NIFTY26O1325150CE/);
  // the open chart follows the selection (desk-v2.js select -> openChart)
  await page.locator('[data-testid="desk-row"][data-key="q:25100"]').click();
  await expect(qv.getByTestId('quick-view')).toHaveAttribute('data-symbol', /NIFTY26OCT25100CE/);
  await page.keyboard.press('Escape');
  await expect(qv).toHaveCount(0);
  // typing in a field never opens it
  await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.querySelector('[data-testid="desk-case"]')?.appendChild(i); });
  await page.locator('#probe').pressSequentially('f');
  await expect(qv).toHaveCount(0);
  // from a card: the Levels card's Chart button
  await selectNew(page, 'pos:p3');
  await (await caseCard(page, 'levels')).getByTestId('card-chart').click();
  await expect(qv).toBeVisible();
});

test('TEST data: Live | TEST switch, a TEST DATA line, replayed rows never approvable, its chart reads the recorded session; Live returns', async ({page}) => {
  const chartUrls: string[] = [];
  page.on('request', r => { if (/\/ideas\/[^/]+\/chart/.test(r.url())) chartUrls.push(r.url()); });
  await openNew(page, fx);
  await readyNew(page);
  const sw = page.getByTestId('desk-test-switch');
  await expect(sw.getByRole('button', {name: 'Live'})).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByTestId('desk-test-banner')).toHaveCount(0);
  await sw.getByRole('button', {name: 'TEST data'}).click();
  await expect(page.getByTestId('react-desk')).toHaveAttribute('data-test', 'true');
  await expect(page.getByTestId('desk-test-banner')).toContainText('TEST DATA · TEST / HISTORICAL REPLAY (SIMULATED) (2026-10-05) · never forwarded, never approvable');
  const testRow = page.locator('[data-testid="desk-row"][data-key="q:T1"]');
  await expect(testRow).toHaveAttribute('data-test', 'true');
  await expect(page.locator('[data-testid="desk-list"] section[data-lane="decide"] > [class*="lanehead"]')).toContainText('TEST of today');
  await selectNew(page, 'q:T1');
  await expect(page.locator('[data-testid="desk-case"]')).toContainText('TEST');
  await expect(page.locator('[data-testid="react-desk"] button', {hasText: /^(Monitor this idea|Approve)$/})).toHaveCount(0);   // never approvable
  // its chart: the drawer chart on the recorded session (mode=replay), labelled TEST DATA, never the live quick view
  await page.locator('[data-testid="desk-case"] [data-quick-view="desk"]').click();
  const drawer = page.locator(`${DRAWER}[data-drawer="desk-chart"]`);
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText('TEST DATA');
  await expect(drawer.getByTestId('desk-chart-status')).toContainText(/Reference only · 5m closed candles.* · TEST DATA/);
  await expect(page.locator('.ui-drawer[data-drawer="quick-view"]')).toHaveCount(0);
  expect(chartUrls.some(u => u.includes('/ideas/i-T1/chart?mode=replay'))).toBe(true);
  await page.keyboard.press('Escape');
  await sw.getByRole('button', {name: 'Live'}).click();
  await expect(page.getByTestId('desk-test-banner')).toHaveCount(0);
  await expect(testRow).toHaveCount(0);
});

test('R-101 alert cap: today\'s later ideas fold into "+N more today (cap reached)"; a click shows them; the history is told which were capped', async ({page}) => {
  const marks: {state: string}[] = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().endsWith('/alerts/history/marks')) marks.push(...(r.postDataJSON()?.items || [])); });
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/ui-prefs/alert-cap') ? {value: 1, choices: [1, 5, 10, 20]} : u.pathname.endsWith('/alerts/history/marks') ? {ok: true} : undefined)});
  await readyNew(page);
  const cap = page.getByTestId('cap-line');
  // 2 ideas ready to take today, cap 1 (T-1580: the blocked card is Watch only, the held one Take with care: never capped)
  await expect(cap).toHaveText('+1 more today (cap reached)');
  await expect(cap).toHaveAttribute('title', /never capped/);
  await expect(page.locator('[data-testid="desk-row"][data-capped="true"]')).toHaveCount(0);
  await cap.click();
  await expect(page.locator('[data-testid="desk-row"][data-capped="true"]')).toHaveCount(1);
  await expect(cap).toHaveText('Hide the 1 capped idea (cap 1 reached)');
  await expect.poll(() => marks.map(i => i.state), {timeout: 10_000}).toEqual(expect.arrayContaining(['SHOWN', 'CAPPED']));
});

test('flood mode: one line "Flood mode · n alerts grouped · show"; its list (drawer) groups ACTION by type; a group selects its row', async ({page}) => {
  await fetch(`${fx.base}/__fixture/flood?on=1`);
  const flood = await (await fetch(`${fx.base}/api/orchestrator/monitor?mode=live&view=desk`)).json();
  await fetch(`${fx.base}/__fixture/flood?on=0`);
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? flood : undefined)});
  await readyNew(page);
  const line = page.getByTestId('loose-alerts');
  await expect(line).toHaveText(/^Flood mode · \d+ alerts grouped · show$/);
  await line.click();
  const list = page.locator(`${DRAWER}[data-drawer="desk-alerts"] [data-testid="desk-alert-line"]`);
  await expect(list).toContainText(/Flood mode.*more than 10 alerts in 10 min.*ACTION grouped by type, CRITICAL unchanged/i);
  const group = list.getByRole('button', {name: /target 1 hit ×1 on 1 row/i});
  await expect(group).toBeVisible();
  await group.click();
  await expect(page.locator(DRAWER)).toHaveCount(0);
  await expect(page.getByTestId('react-desk')).not.toHaveAttribute('data-case', '');
});

test.describe('phone', () => {
  test.use({viewport: {width: 390, height: 844}});
  test('Trades | Ideas tabs, no row chosen by itself; a tap opens the case full width, read-only; ‹ Back returns; nothing is posted', async ({page}) => {
    const before = fx.posts.length;
    await openNew(page, fx);
    await readyNew(page);
    const tabs = page.getByTestId('desk-phone-tabs');
    await expect(tabs.getByRole('button', {name: /^Trades \d+$/})).toHaveAttribute('aria-pressed', 'true');
    await expect(page.getByTestId('react-desk')).toHaveAttribute('data-case', '');
    await expect(page.locator('[data-testid="desk-list"] section[data-lane="decide"]')).toHaveCount(0);   // the Ideas tab's sections
    await page.locator('[data-testid="desk-row"][data-key="pos:p3"]').click();
    await expect(page.getByTestId('desk-case')).toBeVisible();
    await expect(page.getByTestId('desk-list')).toHaveCount(0);   // the case replaces the list
    await expect(page.locator('[data-testid="desk-case"] [data-field="instrument"]')).toBeVisible();
    await expect(page.locator('[data-testid="react-desk"] button', {hasText: /^(Approve|Monitor this idea|Reject|Acknowledge|Snooze)/})).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), 'no sideways scroll').toBeLessThanOrEqual(1);
    await page.getByTestId('desk-phone-back').click();
    await expect(page.getByTestId('desk-list')).toBeVisible();
    await tabs.getByRole('button', {name: /^Ideas \d+$/}).click();
    await page.locator('[data-testid="desk-row"][data-key="q:25100"]').click();
    await expect(page.getByTestId('desk-case')).toHaveAttribute('data-case', 'q:25100');
    await expect(page.locator('[data-testid="react-desk"] button', {hasText: /^(Approve|Monitor this idea|Reject)/})).toHaveCount(0);
    await page.keyboard.press('Escape');   // Esc goes back to the list too
    await expect(page.getByTestId('desk-list')).toBeVisible();
    await expect(tabs.getByRole('button', {name: /^Ideas \d+$/})).toHaveAttribute('aria-pressed', 'true');
    expect(fx.posts.length, 'the phone never posts').toBe(before);
  });
});

// WebAudio replaced by a counter (no sound is played): "siren" = oscillators started
const AUDIO_STUB = `(() => {
  window.__osc = 0;
  class Param { setValueAtTime() {} linearRampToValueAtTime() {} exponentialRampToValueAtTime() {} set value(v) {} }
  class Node { connect() {} }
  class Osc extends Node { constructor() { super(); this.frequency = new Param(); } start() { window.__osc += 1; } stop() {} }
  class Gain extends Node { constructor() { super(); this.gain = new Param(); } }
  class Comp extends Node { constructor() { super(); for (const k of ['threshold', 'knee', 'ratio', 'attack', 'release']) this[k] = new Param(); } }
  class Ctx { constructor() { this.state = 'running'; this.currentTime = 0; this.destination = new Node(); }
    resume() { return Promise.resolve(); } createOscillator() { return new Osc(); } createGain() { return new Gain(); } createDynamicsCompressor() { return new Comp(); } }
  window.AudioContext = Ctx; window.webkitAudioContext = Ctx;
})();`;

async function oscCount(page: Page) { return page.evaluate(() => (window as unknown as {__osc: number}).__osc); }

test('sound: the React Desk tab plays the Desk\'s CRITICAL siren itself from the first read (no Desk frame to wait for)', async ({page}) => {
  await page.addInitScript(AUDIO_STUB);
  const alertsView = {...fx.snapshot, view: 'alerts'};   // the shell's compact /monitor read (view=alerts) on the same frozen answer
  await openNew(page, fx, {override: u => (u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'alerts' ? alertsView : undefined)});
  await readyNew(page);
  await page.locator('[data-testid="desk-switch"]').click({position: {x: 2, y: 2}});   // the browser's audio gesture
  await expect.poll(() => oscCount(page), {timeout: 20_000}).toBeGreaterThan(0);
  // the tab is a desk tab in the sound-owner election (a desk tab owns sound before any other tab)
  const desk = await page.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('mm-sound-peer:')).map(k => JSON.parse(localStorage.getItem(k) || '{}').desk));
  expect(desk).toContain(true);
});
