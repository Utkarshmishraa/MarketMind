import {test, expect, type Page} from './support/test';
import {openAlerts} from './support/shell-fixtures';
import {mockConfigContext} from './support/config-context';
import {type DeskFixture, openNew, readyNew, selectNew, startDeskFixture, noFramedDeskPaths} from './support/react-desk';

// T-1645 switch-over (owner 24 Oct 2026: "everything old should be removed"): the React Desk is the Desk at /orchestrator
// (the framed one only at ?desk=old until the 26 Oct live check). What the default must keep from the framed Desk:
// (1) sound: with no frame, the shell plays the Desk's sounds itself, the Desk tab owns sound before any other MIA tab, one
// CRITICAL sounds exactly once across tabs (global-alert-sound.spec.ts for the frame), and the Alert box's one sound
// button mutes it while the CRITICAL still shows (t909-sound-button.spec.ts for the frame); (2) the old Desk's Learn mode
// (one explanation line per case step), on the app's one Learn preference (the header's Learn mode), switched from the Desk's help sheet. SIMULATED data, fixed clocks, a counting
// WebAudio stub (no sound). Fails on the old app: /orchestrator drew the frame (the shell waited for its hello and played
// nothing itself in these cases) and the React Desk had no Learn lines.

const NOW = Date.parse('2026-10-15T07:00:00Z');   // 12:30 IST, in session
const STOP = {event_id: 'T1645-STOP-1', event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE',
  category: 'PERSONAL_TRADE', event_at: new Date(NOW - 2000).toISOString()};
const ACTIVE = [{position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', side: 'BUY', avg_price: 200, current_stop: 184, ltp: 182.4},
  {position_id: 'P2', key: 'P2', tradingsymbol: 'NIFTY26OCT24600CE', name: 'NIFTY 24600 CE', side: 'BUY', avg_price: 150, current_stop: 140, ltp: 139.5}];
// a stop on the second position (one alert per position and kind: a second stop on P1 would merge into the first)
const STOP2 = {...STOP, event_id: 'T1645-STOP-2', position_id: 'P2', tradingsymbol: 'NIFTY26OCT24600CE', name: 'NIFTY 24600 CE'};
const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
// a context that resumes only after a gesture in its own document (the browser's autoplay rule); oscillators counted per tab
const AUDIO = `(() => {
  window.__osc = 0; window.__gestures = 0;
  class Param {setValueAtTime(){} linearRampToValueAtTime(){} set value(v){}}
  class Node {connect(){}}
  class Osc extends Node {constructor(){super();this.frequency=new Param();}start(){window.__osc++;}stop(){}}
  class Gain extends Node {constructor(){super();this.gain=new Param();}}
  class Ctx {constructor(){this.state='suspended';this.currentTime=0;this.destination=new Node();}
    resume(){if(!window.__gestures) return Promise.reject(new Error('NotAllowedError'));this.state='running';return Promise.resolve();}
    createOscillator(){return new Osc();} createGain(){return new Gain();}}
  window.AudioContext=Ctx; window.webkitAudioContext=Ctx;
  for (const type of ['pointerdown','keydown']) document.addEventListener(type, () => window.__gestures++, true);
})();`;

// the app's one event stream (lib/data-hub.js) on a fixture EventSource: opens at once, `__fire(type, data)` sends a message
function EVENT_STREAM() {
  const w = window as unknown as {__es: EventTarget[]; __fire: (type: string, data: string) => void};
  w.__es = [];
  class FixtureEventSource extends EventTarget {
    url: string; readyState = 0; onopen: ((e: Event) => void) | null = null; onerror: ((e: Event) => void) | null = null; onmessage: ((e: Event) => void) | null = null;
    constructor(url: string) { super(); this.url = String(url); w.__es.push(this);
      setTimeout(() => { if (this.readyState === 2) return; this.readyState = 1; this.onopen?.(new Event('open')); }, 20); }
    close() { this.readyState = 2; }
  }
  Object.defineProperty(window, 'EventSource', {configurable: true, writable: true, value: FixtureEventSource});
  w.__fire = (type, data) => { for (const es of w.__es as unknown as {readyState: number; dispatchEvent: (e: Event) => void}[]) if (es.readyState === 1) es.dispatchEvent(new MessageEvent(type, {data, lastEventId: 'fx-1'})); };
}
const streamOpen = (p: Page) => p.evaluate(() => (window as unknown as {__MM_HUB_STATS__: () => {streamOpen: boolean}}).__MM_HUB_STATS__().streamOpen);
const fire = (p: Page, change: Record<string, unknown>) => p.evaluate(c => (window as unknown as {__fire: (t: string, d: string) => void}).__fire('change', JSON.stringify(c)), change);

async function mockAlerts(target: Page | import('@playwright/test').BrowserContext, alerts: () => unknown[]) {
  await target.route('**/api/orchestrator/monitor**', route => {
    const view = new URL(route.request().url()).searchParams.get('view');
    return route.fulfill(json({alerts: alerts(), active: ACTIVE, queue: {items: []}, ...(view ? {view} : {})}));
  });
  await target.route('**/api/orchestrator/alerts/acks**', route => route.fulfill(json({acks: []})));
  await target.route('**/api/orchestrator/desk/day-policy', route => route.fulfill(json({})));
  await target.route('**/api/news**', route => route.fulfill(json({items: [], total: 0, page: {nextOffset: 0, hasMore: false}})));
  await mockConfigContext(target, {body: {}});
}
const osc = (p: Page) => p.evaluate(() => (window as unknown as {__osc: number}).__osc);
const soundButton = (p: Page) => p.getByTestId('alert-box').locator('[data-control="sound"]');
const alertItem = (p: Page, id: string) => p.getByTestId('alert-box').locator(`[data-alert="${id}"]`);
async function gesture(p: Page) {   // a click on the shell clock: the page's own audio gesture, nothing else
  await expect(soundButton(p)).toHaveAttribute('data-live', 'true');
  await p.locator('[data-chip="clock"]').click();
}

test.describe('sound with the React Desk as the default', () => {
  test('the Desk tab owns sound: one STOP_HIT sounds exactly once, in the Desk tab, never in a second MIA tab', async ({context}) => {
    await context.addInitScript(AUDIO);
    await mockAlerts(context, () => [STOP]);
    const desk = await context.newPage();
    await desk.clock.setFixedTime(new Date(NOW));
    await desk.goto('/orchestrator');
    await expect(desk.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
    await expect(desk.locator('iframe')).toHaveCount(0);
    await gesture(desk);
    // the CRITICAL siren (six sweeps, played twice) through the shell's own audio: no frame to wait for
    await expect.poll(() => osc(desk), {timeout: 20_000}).toBe(12);
    // a second tab, with its own gesture, sees the same alert and stays silent: the Desk tab is the sound owner
    const news = await context.newPage();
    await news.clock.setFixedTime(new Date(NOW));
    await news.goto('/ai/news');
    await gesture(news);
    await openAlerts(news);   // T-2116: after the gesture (a click outside closes the rail); the header's alert icon opens it
    await expect(alertItem(news, STOP.event_id)).toBeVisible({timeout: 20_000});
    await expect(soundButton(news)).toHaveAttribute('data-sound', 'on');
    const peers = await news.evaluate(() => Object.keys(localStorage).filter(k => k.startsWith('mm-sound-peer:')).map(k => JSON.parse(localStorage.getItem(k) || '{}').desk));
    expect(peers.filter(Boolean), 'exactly one desk tab in the election').toHaveLength(1);
    expect(await osc(news), 'the second tab never sounds').toBe(0);
    expect(await osc(desk), 'the Desk tab sounded once (no repeat, no second copy)').toBe(12);
  });

  test('the Alert box sound button mutes the React Desk; the CRITICAL still shows; on again, a new stop sounds', async ({page}) => {
    let alerts: unknown[] = [STOP];
    await page.addInitScript(AUDIO);
    await page.addInitScript(EVENT_STREAM);
    await page.addInitScript(() => { if (!sessionStorage.getItem('t1645')) { sessionStorage.setItem('t1645', '1'); localStorage.setItem('mia-fx-prefs', JSON.stringify({muted: true, v: 3})); } });
    await page.clock.setFixedTime(new Date(NOW));
    await mockAlerts(page, () => alerts);
    await page.goto('/orchestrator');
    await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
    const btn = soundButton(page);
    await gesture(page);                                   // the browser's audio is unlocked; the saved mute stays
    await openAlerts(page);   // T-2116: after the gesture (a click outside closes the rail); the header's alert icon opens it
    await expect(btn).toHaveAttribute('data-sound', 'off');
    await expect(alertItem(page, STOP.event_id)).toBeVisible({timeout: 20_000});   // CRITICAL rules unchanged: it shows while muted
    expect(await osc(page), 'sound off: no oscillator starts').toBe(0);
    await btn.click();                                     // on (T-1052: one confirmation chime)
    await expect(btn).toHaveAttribute('data-sound', 'on');
    await expect.poll(() => osc(page)).toBeGreaterThan(0);
    await page.evaluate(() => { (window as unknown as {__osc: number}).__osc = 0; });
    // a second stop: the Orchestrator's stream says the monitor changed, so the shell re-reads the alerts at once
    alerts = [STOP, STOP2];
    await expect.poll(() => streamOpen(page), {timeout: 10_000}).toBe(true);
    await fire(page, {type: 'monitor_changed', seq: 2, epoch: 'fx', schema: 1});
    await expect(alertItem(page, 'T1645-STOP-2')).toBeVisible({timeout: 20_000});
    await expect.poll(() => osc(page), {timeout: 10_000}).toBe(12);   // the new stop's siren (six sweeps, twice), once
  });
});

// The old Desk frame read through the shell's hub with list deltas (t586-one-poller.spec.ts, its last case); the React Desk
// is the default now, so the same promise is checked on it: the stream's change event re-reads the ideas list at once and
// that re-read is a delta (since=<cursor>), not the whole list.
test.describe('the React Desk\'s ideas list on the one data layer', () => {
  let fx: DeskFixture;
  test.beforeAll(async () => { fx = await startDeskFixture(); });
  test.afterAll(async () => { await fx.close(); });
  test.afterEach(() => noFramedDeskPaths(fx));
  test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

  test('a new_idea change event re-reads the ideas with since=<cursor> and the merged list keeps the Desk rows', async ({page}) => {
    await page.addInitScript(EVENT_STREAM);
    const full = await (await fetch(`${fx.base}/api/orchestrator/ideas?mode=live&limit=400&notified_only=true`)).json() as {items: {idea_id: string}[]};
    const {items, ...top} = full;
    const delta = {...top, delta: {base: 'ideas-c1', cursor: 'ideas-c2', id: 'idea_id', changed: [], removed: [], order: items.map(i => i.idea_id)}};
    const reads: string[] = [];
    const answer = (body: unknown, cursor: string) => ({__fulfill: {status: 200, contentType: 'application/json',
      headers: {ETag: `"${cursor}"`, 'X-Delta-Cursor': cursor}, body: JSON.stringify(body)}});
    await openNew(page, fx, {override: u => {
      if (!u.pathname.endsWith('/api/orchestrator/ideas')) return undefined;
      const since = u.searchParams.get('since');
      reads.push(since || 'full');
      return since === 'ideas-c1' ? answer(delta, 'ideas-c2') : answer(full, 'ideas-c1');
    }});
    await readyNew(page);
    const rows = page.locator('[data-testid="react-desk"] [data-testid="desk-row"]');
    const before = await rows.count();
    await expect.poll(() => streamOpen(page), {timeout: 10_000}).toBe(true);
    expect(reads).toEqual(['full']);
    await fire(page, {type: 'new_idea', ids: ['n'], seq: 2, epoch: 'fx', schema: 1});
    await expect.poll(() => reads, {timeout: 15_000}).toEqual(['full', 'ideas-c1']);   // the re-read is a delta, at once
    await expect(rows).toHaveCount(before);
  });
});

test.describe('Learn mode on the React Desk', () => {
  let fx: DeskFixture;
  test.beforeAll(async () => { fx = await startDeskFixture(); });
  test.afterAll(async () => { await fx.close(); });
  test.afterEach(() => noFramedDeskPaths(fx));
  test.use({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'});

  test('the header\'s Learn mode adds one Learn line per case step (the old Desk\'s Learn mode); off removes them; it is remembered', async ({page}) => {
    await openNew(page, fx);
    await readyNew(page);
    await selectNew(page, 'q:25100');
    const lines = page.locator('[data-testid="react-desk"] [data-testid="learn-line"]');
    await expect(lines).toHaveCount(0);   // Learn mode starts off
    const learn = async () => {   // the Desk's help sheet (?) switches the app's one Learn preference
      await page.getByTestId('desk-help-open').click();
      await page.getByTestId('desk-learn').click();
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('desk-help')).toHaveCount(0);
    };
    await learn();
    expect(await page.evaluate(() => localStorage.getItem('mia.shell.learn'))).toBe('on');   // the header's Learn key
    await expect(lines.first()).toBeVisible();
    // each line is the old Desk's sentence for its step (desk-model.js STEP_LEARN), on that step's card
    await expect(page.locator('[data-testid="step-decision"] [data-testid="learn-line"]')).toHaveText('Monitor this idea records your decision only. There is no plain key for it, on purpose.');
    await expect(page.locator('[data-testid="step-evidence"] [data-testid="learn-line"]')).toContainText('A check that cannot run is UNAVAILABLE and never counts as PASS');
    await page.reload();
    await readyNew(page);
    await selectNew(page, 'q:25100');
    await expect(lines.first()).toBeVisible();   // remembered (the app's one Learn preference)
    await learn();
    await expect(lines).toHaveCount(0);
  });
});
