import {test, expect, type Page} from './support/test';
import {mockConfigContext} from './support/config-context';
import fs from 'node:fs';
import path from 'node:path';

// T-909 (owner 17 Oct: "sound button should be moved on top of the ui so it stays on all the pages, just the button so
// sound volume control is not needed, user can set its level from volume control on system"). Mocked backends, a fixed
// clock, SIMULATED alerts, the real Desk alerts-fx.js in a same-origin frame and a counting WebAudio stub (no sound).
const FX = path.resolve(__dirname, '../../../orchestrator/dashboard/alerts-fx.js');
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
  await page.route('**/orchestrator-ui', route => route.fulfill({status: 200, contentType: 'text/html',
    body: '<!doctype html><html><body><div id="app"><div class="topbar"></div></div><script src="/t909-alerts-fx.js"></script></body></html>'}));
  await page.route('**/t909-alerts-fx.js', route => route.fulfill({status: 200, contentType: 'text/javascript', body: fs.readFileSync(FX, 'utf8')}));
}
// T-1141 (owner 20 Oct) moved the one sound button to the top bar; T-1399 (T-1361 section 1.3): it is in the header of the
// one Alert box in the right rail, on every page
const soundButton = (page: Page) => page.getByTestId('alert-box').locator('[data-control="sound"]');
async function open(page: Page, route: string) {
  await page.goto(route, {waitUntil: 'domcontentloaded'});
  await expect(soundButton(page)).toHaveAttribute('data-live', 'true');   // hydrated: the click reaches the app's audio
}
const saved = (page: Page) => page.evaluate(() => JSON.parse(localStorage.getItem('mia-fx-prefs') || 'null'));
async function deskFrame(page: Page) {
  await expect.poll(() => page.frames().some(f => f.url().endsWith('/orchestrator-ui')), {timeout: 10000}).toBe(true);
  const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
  await expect.poll(() => desk.evaluate(() => Boolean((window as any).MIA_ALERT_FX))).toBe(true);
  return desk;
}

test('T-909 one sound button in the Alert box on every page, no other sound control, on / off persists across reload', async ({page}) => {
  await setup(page, () => []);
  for (const route of ['/dashboard', '/orchestrator', '/personal-trades', '/market-insight']) {
    await open(page, route);
    await expect(soundButton(page), route).toBeVisible();
    await expect(page.locator('[data-sound-toggle]'), `${route}: exactly one sound control`).toHaveCount(1);
    await expect(page.locator(REMOVED), `${route}: no volume or extra sound buttons`).toHaveCount(0);
  }
  // the Desk frame (/orchestrator was opened above): no sound control of its own; the Alert box button is the one
  await page.goto('/orchestrator', {waitUntil: 'domcontentloaded'});
  const desk = await deskFrame(page);
  expect(await desk.evaluate(sel => document.querySelectorAll(`${sel}, #fx-ctl, .fx-sound, [data-sound-toggle]`).length, REMOVED)).toBe(0);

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

test('T-909 the Alert box sound button mutes the Desk and turns it back on; CRITICAL banners still show while muted', async ({page}) => {
  let alerts: unknown[] = [];
  await setup(page, () => alerts);
  await open(page, '/orchestrator');
  const desk = await deskFrame(page);
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  const btn = soundButton(page);
  // Every message the Desk sent the shell before this has been handled once the shell answers this one (same channel).
  const drain = () => desk.evaluate(() => new Promise(resolve => {
    const on = (e: MessageEvent) => { if (e.data?.mm === 'shell-audio') { removeEventListener('message', on); resolve(e.data); } };
    addEventListener('message', on);
    parent.postMessage({mm: 'shell-audio?', v: 1}, location.origin);
  }));
  const osc = async () => ({shell: await page.evaluate(() => (window as any).__osc), desk: await desk.evaluate(() => (window as any).__osc)});

  await btn.click();                                     // Enable sound: the shell's audio unlocks and tells the Desk
  await expect(btn).toHaveAttribute('data-sound', 'on');
  await expect.poll(() => desk.evaluate(() => (window as any).MIA_ALERT_FX.soundOn())).toBe(true);
  await btn.click();                                     // off
  await expect(btn).toHaveAttribute('data-sound', 'off');
  await expect.poll(() => desk.evaluate(() => (window as any).MIA_ALERT_FX.prefs())).toEqual({muted: true});
  // the Desk has decided who sounds (the shell's verdict reached it), so a silent result below is the mute, not a wait
  await expect.poll(() => desk.evaluate(() => (window as any).MIA_ALERT_FX.soundOwner())).toBe(true);
  await page.evaluate(() => { (window as any).__osc = 0; });   // T-1052: the Enable click played its confirmation chime

  alerts = [stop('E909-1')];
  await desk.evaluate(() => (window as any).MIA_ALERT_FX.poll());
  await expect(frame.locator('#fx-banner')).toBeVisible();   // CRITICAL rules unchanged: the banner shows with sound off
  await expect(frame.locator('#fx-banner')).toContainText('Stop level reached');
  expect(await drain()).toMatchObject({running: true, muted: true});
  expect(await osc(), 'sound off: no oscillator starts anywhere').toEqual({shell: 0, desk: 0});

  await btn.click();                                     // on again
  await expect(btn).toHaveAttribute('data-sound', 'on');
  await expect.poll(() => desk.evaluate(() => (window as any).MIA_ALERT_FX.prefs())).toEqual({muted: false});
  await expect.poll(() => page.evaluate(() => (window as any).__osc)).toBeGreaterThan(0);   // T-1052: the On click chimes once
  await page.evaluate(() => { (window as any).__osc = 0; });
  alerts = [stop('E909-1'), stop('E909-2')];
  await desk.evaluate(() => (window as any).MIA_ALERT_FX.poll());
  await drain();
  // the new stop's CRITICAL siren (six sweeps, played twice) plays through the shell's unlocked audio, at full level
  await expect.poll(osc).toEqual({shell: 12, desk: 0});
  expect(await desk.evaluate(() => (window as any).__gestures), 'no click inside the Desk frame').toBe(0);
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

test('T-1052 a click inside the Desk turns the sound button from Enable to On', async ({page}) => {
  await setup(page, () => []);
  await open(page, '/orchestrator');
  const desk = await deskFrame(page);
  const btn = soundButton(page);
  await expect(btn).toHaveAttribute('data-sound', 'blocked');
  // the browser grants the page's audio for a gesture in its own frame; the stub counts gestures per document, so the
  // shell's count is raised here the way a real frame click activates the top page too
  await page.evaluate(() => { (window as any).__gestures++; });
  // the fixture frame's body has no height, so the gesture is dispatched in the frame (the listener is capture-phase)
  await desk.evaluate(() => document.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true})));
  await expect(btn).toHaveAttribute('data-sound', 'on');
});
