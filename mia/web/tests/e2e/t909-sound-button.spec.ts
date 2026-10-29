import {test, expect, type Page} from './support/test';
import {openAlerts} from './support/shell-fixtures';
import {mockConfigContext} from './support/config-context';

// T-909 (owner 17 Oct: "sound button should be moved on top of the ui so it stays on all the pages, just the button so
// sound volume control is not needed, user can set its level from volume control on system"). Mocked backends, a fixed
// clock, SIMULATED alerts and a counting WebAudio stub (no sound). T-1645: the Desk is the React Desk (no frame): muting it is
// t1645-react-desk-default.spec.ts.
const NOW = Date.parse('2026-10-15T05:00:00Z');   // 10:30 IST
const ACTIVE = [{position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', side: 'BUY', avg_price: 200, current_stop: 184, ltp: 182.4}];
const stop = (id: string) => ({event_id: id, event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE',
  category: 'PERSONAL_TRADE', event_at: new Date(NOW - 2000).toISOString()});
// Every removed control: the Desk's chip / mute / volume / Sound test, the entry-alarm speaker, any range input.
const REMOVED = 'input[type="range"], [aria-label="Alert volume"], .fx-volume, .fx-mute, .fx-enable, .fx-test, button.sound-btn';
// The T-803 autoplay model: a context starts suspended and resumes only in a document that had its own pointer / key
// gesture, so a Desk frame cannot unlock from a click in the shell; oscillators are counted per document.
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

async function setup(page: Page, alerts: () => unknown[]) {
  await page.clock.setFixedTime(new Date(NOW));
  await page.addInitScript(AUDIO);
  const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
  await page.route('**/api/orchestrator/monitor**', route => route.fulfill(json({alerts: alerts(), active: ACTIVE, queue: {items: []}})));
  await page.route('**/api/orchestrator/alerts/acks**', route => route.fulfill(json({acks: []})));
  await page.route('**/api/orchestrator/desk/day-policy', route => route.fulfill(json({})));
  await mockConfigContext(page, {body: {}});   // T-1208: no config (the old shell context body carried none)
}
// T-1141 (owner 20 Oct) moved the one sound button to the top bar; T-1399 (T-1361 section 1.3): it is in the header of the
// one Alert box in the right rail, on every page
const soundButton = (page: Page) => page.getByTestId('alert-box').locator('[data-control="sound"]');
async function open(page: Page, route: string) {
  await page.goto(route, {waitUntil: 'domcontentloaded'});
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  await expect(soundButton(page)).toHaveAttribute('data-live', 'true');   // hydrated: the click reaches the app's audio
}
const saved = (page: Page) => page.evaluate(() => JSON.parse(localStorage.getItem('mia-fx-prefs') || 'null'));

test('T-909 one sound button in the Alert box on every page, no other sound control, on / off persists across reload', async ({page}) => {
  await setup(page, () => []);
  for (const route of ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight']) {
    await open(page, route);
    await expect(soundButton(page), route).toBeVisible();
    await expect(page.locator('[data-sound-toggle]'), `${route}: exactly one sound control`).toHaveCount(1);
    await expect(page.locator(REMOVED), `${route}: no volume or extra sound buttons`).toHaveCount(0);
  }

  await open(page, '/dashboard');
  const btn = soundButton(page);
  // a fresh page: the browser still blocks audio, so the button itself asks for the one click (no separate chip)
  await expect(btn).toHaveAttribute('data-sound', 'blocked');
  await expect(btn).toHaveAccessibleName('Enable sound');
  const width = (await btn.boundingBox())!.width;
  await btn.click();                                     // only unlocks: sound stays on
  await expect(btn).toHaveAttribute('data-sound', 'on');
  await expect(btn).toHaveAccessibleName('Sound on');
  await expect(btn).toHaveAttribute('aria-pressed', 'true');
  await btn.click();
  await expect(btn).toHaveAttribute('data-sound', 'off');
  await expect(btn).toHaveAccessibleName('Sound off');
  await expect(btn).toHaveAttribute('aria-pressed', 'false');
  expect((await btn.boundingBox())!.width, 'one width in every state (no layout shift)').toBe(width);
  expect(await saved(page)).toEqual({muted: true, v: 3});

  await page.reload({waitUntil: 'domcontentloaded'});
  await expect(soundButton(page)).toHaveAttribute('data-live', 'true');
  await expect(soundButton(page)).toHaveAttribute('data-sound', 'off');
  await open(page, '/market-insight');
  await expect(soundButton(page)).toHaveAttribute('data-sound', 'off');
  await soundButton(page).click();                       // one click: on, and it is the browser's audio gesture too
  await expect(soundButton(page)).toHaveAttribute('data-sound', 'on');
  expect(await saved(page)).toEqual({muted: false, v: 3});
});

test('T-909 an old saved mute is honoured and an old saved volume ignored', async ({page}) => {
  await setup(page, () => []);
  await page.addInitScript(() => { if (!sessionStorage.getItem('t909')) { sessionStorage.setItem('t909', '1');
    localStorage.setItem('mia-fx-prefs', JSON.stringify({muted: true, volume: 0.35, v: 2})); } });
  await open(page, '/dashboard');
  await expect(soundButton(page)).toHaveAttribute('data-sound', 'off');
  await page.evaluate(() => localStorage.setItem('mia-fx-prefs', JSON.stringify({muted: false, volume: 0, v: 2})));
  await page.reload({waitUntil: 'domcontentloaded'});
  await expect(soundButton(page)).toHaveAttribute('data-live', 'true');
  await expect(soundButton(page)).toHaveAttribute('data-sound', 'blocked');   // volume 0 no longer means silent: sound is on
});

// T-1052 (owner 18 Oct: "Sound button does not work"): the click made no sound (nothing confirmed it), and a click inside
// the Desk frame never unlocked the app's audio, so the sound button kept saying Enable on the Desk page.
test('T-1052 Enable and On play one confirmation chime; Off plays nothing', async ({page}) => {
  await setup(page, () => []);
  await open(page, '/dashboard');
  const btn = soundButton(page);
  await expect(btn).toHaveAttribute('data-sound', 'blocked');
  await btn.click();
  await expect(btn).toHaveAttribute('data-sound', 'on');
  await expect.poll(() => page.evaluate(() => (window as any).__osc)).toBeGreaterThan(0);
  await page.evaluate(() => { (window as any).__osc = 0; });
  await btn.click();
  await expect(btn).toHaveAttribute('data-sound', 'off');
  expect(await page.evaluate(() => (window as any).__osc), 'Off is silent').toBe(0);
  await btn.click();
  await expect(btn).toHaveAttribute('data-sound', 'on');
  await expect.poll(() => page.evaluate(() => (window as any).__osc)).toBeGreaterThan(0);
});
