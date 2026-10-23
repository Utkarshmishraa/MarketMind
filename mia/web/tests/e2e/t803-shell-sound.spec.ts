import {test, expect, type Page} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

// T-803: real Desk alerts-fx.js, mocked empty GETs and suspended WebAudio.
// No live alerts, audible sound, frame clicks, or synthetic Desk receiver.
const FX = path.resolve(__dirname, '../../../orchestrator/dashboard/alerts-fx.js');
const AT = new Date('2026-10-15T10:30:00Z');
const AUDIO = `(() => {
  window.__osc = 0; window.__frameGestures = 0; window.__shellMessages = []; window.__barriers = 0;
  localStorage.setItem('mia-fx-prefs', JSON.stringify({muted:false, volume:0.4, v:2}));
  class Param {setValueAtTime(){} linearRampToValueAtTime(){} set value(v){}}
  class Node {connect(){}}
  class Osc extends Node {constructor(){super();this.frequency=new Param();}start(){window.__osc++;}stop(){}}
  class Gain extends Node {constructor(){super();this.gain=new Param();}}
  class Ctx {constructor(){this.state='suspended';this.currentTime=0;this.destination=new Node();}
    // T-803 RECURRING: the browser autoplay rule, modelled: a context resumes only in a document that has had a real
    // pointer/key gesture of its own (counted below; the test browser's navigator.userActivation reports true from the
    // start, so it cannot model this), so a frame never unlocks from a click in the shell around it.
    resume(){if(!window.__frameGestures) return Promise.reject(new Error('NotAllowedError'));
      this.state='running';return Promise.resolve();}createOscillator(){return new Osc();}createGain(){return new Gain();}}
  window.AudioContext=Ctx; window.webkitAudioContext=Ctx;
  for (const type of ['pointerdown','keydown']) document.addEventListener(type, () => window.__frameGestures++, true);
  window.addEventListener('message', e => {
    if (e.data?.mm === 'shell-gesture') window.__shellMessages.push({data:e.data, origin:e.origin, parent:e.source===window.parent});
    if (e.data?.mm === 'test-barrier') window.__barriers++;
  });
})();`;

// holdScripts: the app's JS chunks wait for it, so the server-rendered page stays un-hydrated until it resolves.
async function setup(page: Page, delayed = false, muted = false, holdScripts?: Promise<void>) {
  await page.clock.install({time: AT});
  // 16 Oct gate: pausing at exactly the install time failed ("Cannot fast-forward to the past") once a tick had passed;
  // one second ahead is always in the future
  await page.clock.pauseAt(new Date(AT.getTime() + 1000));
  await page.addInitScript(AUDIO.replace('muted:false', `muted:${muted}`));
  let release!: () => void;
  const frameReady = new Promise<void>(resolve => {release = resolve;});
  if (!delayed) release();
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (p.startsWith('/api/') || p.startsWith('/mia-backend/')) return route.fulfill({json: {alerts: [], active: [], items: [], queue: {items: []}, acks: []}});
    return route.continue();
  });
  await page.route('**/orchestrator-ui', async route => {
    await frameReady;
    await route.fulfill({contentType:'text/html', body:'<!doctype html><html><body><div class="topbar"></div><script src="/t803-alerts-fx.js"></script></body></html>'});
  });
  await page.route('**/t803-alerts-fx.js', route => route.fulfill({contentType:'text/javascript', body:fs.readFileSync(FX, 'utf8')}));
  if (holdScripts) await page.route('**/_next/static/chunks/**', async route => { await holdScripts; await route.continue(); });
  await page.goto('/orchestrator', {waitUntil:'domcontentloaded'});
  await expect(page.locator('[data-chip="clock"]')).toBeVisible();
  return release;
}

for (const gesture of ['pointerdown', 'keydown', 'before-frame-load']) {
  test(`T-803 shell forwards ${gesture} once to its same-origin Desk`, async ({page}) => {
    const release = await setup(page, gesture === 'before-frame-load');
    if (gesture !== 'before-frame-load') {
      await expect(page.frameLocator('iframe').locator('#fx-banner')).toBeAttached();   // T-909: the framed Desk has no sound control
      await page.evaluate(() => {
        const target = document.querySelector('iframe')!.contentWindow!;
        const send = target.postMessage.bind(target);
        (window as any).__gestureTargets = [];
        target.postMessage = ((message: any, origin: string) => {
          if (message?.mm === 'shell-gesture') (window as any).__gestureTargets.push(origin);
          send(message, origin);
        }) as typeof target.postMessage;
      });
    }
    // Gate 1929506f: under load the clock (server-rendered) was clicked before hydration. The frame element exists only
    // after the page's mount effects ran (its URL is set in one), so this case clicks after hydration, before frame load.
    // The before-hydration click has its own case below.
    if (gesture === 'before-frame-load') await expect(page.locator('iframe[title="Market Orchestrator dashboard"]')).toBeAttached();
    if (gesture === 'keydown') await page.keyboard.press('Shift');
    else await page.locator('[data-chip="clock"]').click(); // shell clock, never the iframe
    release();
    const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
    await expect(frame.locator('#fx-banner')).toBeAttached();
    const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
    await expect.poll(() => desk.evaluate(() => (window as any).__shellMessages)).toEqual([
      {data: {mm:'shell-gesture', v:1}, origin:new URL(page.url()).origin, parent:true}
    ]);
    await page.locator('[data-chip="clock"]').click();
    await page.keyboard.press('Shift');
    // A posted barrier drains earlier message tasks so a duplicate cannot pass through a timing gap.
    await page.evaluate(() => document.querySelector('iframe')!.contentWindow!.postMessage({mm:'test-barrier'}, window.location.origin));
    await expect.poll(() => desk.evaluate(() => (window as any).__barriers)).toBe(1);
    expect(await desk.evaluate(() => (window as any).__shellMessages.length)).toBe(1);
    expect(await desk.evaluate(() => (window as any).__frameGestures)).toBe(0);
    if (gesture !== 'before-frame-load') {
      expect(await page.evaluate(() => (window as any).__gestureTargets)).toEqual([new URL(page.url()).origin]);
    }
  });
}

// T-803 RECURRING (gate 1929506f): a click before React hydrates reached no listener (they are added in effects), so the
// shell never unlocked its audio or told the Desk. The app's scripts are held, so the click is before hydration every time.
test('T-803 a shell click before hydration unlocks sound and reaches the Desk once', async ({page}) => {
  let releaseScripts!: () => void;
  const scriptsHeld = new Promise<void>(resolve => {releaseScripts = resolve;});
  const releaseFrame = await setup(page, true, false, scriptsHeld);
  await expect(page.locator('iframe')).toHaveCount(0);   // not hydrated: the frame URL is decided in a mount effect
  await page.locator('[data-chip="clock"]').click();      // server-rendered shell clock, the only gesture before the checks
  releaseScripts();
  releaseFrame();
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.locator('#fx-banner')).toBeAttached();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');
  const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
  await expect.poll(() => desk.evaluate(() => (window as any).__shellMessages)).toEqual([
    {data: {mm:'shell-gesture', v:1}, origin:new URL(page.url()).origin, parent:true}
  ]);
  await page.locator('[data-chip="clock"]').click();
  await page.keyboard.press('Shift');
  await page.evaluate(() => document.querySelector('iframe')!.contentWindow!.postMessage({mm:'test-barrier'}, window.location.origin));
  await expect.poll(() => desk.evaluate(() => (window as any).__barriers)).toBe(1);
  expect(await desk.evaluate(() => (window as any).__shellMessages.length)).toBe(1);
  expect(await desk.evaluate(() => (window as any).__frameGestures)).toBe(0);
});

// T-909: the Desk's own Enable sound / Sound test are gone; the shell's ONE top-bar button shows the state instead.
const shellSound = (page: Page) => page.getByTestId('alert-box').locator('[data-control="sound"]');   // T-1399: the Alert box header

test('T-803 a shell click unlocks the real Desk sounds without Enable sound', async ({page}) => {
  await setup(page);
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.locator('#fx-banner')).toBeAttached();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'blocked');
  await page.locator('[data-chip="clock"]').click();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');
  await expect(frame.getByRole('button', {name:'Enable sound', exact:true})).toHaveCount(0);
  const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
  await expect.poll(() => desk.evaluate(() => (window as any).MIA_ALERT_FX.soundOn())).toBe(true);
  // A script call introduces no trusted pointer/key gesture inside the frame (the removed Sound test's sounds, in order).
  await desk.evaluate(() => { const fx = (window as any).MIA_ALERT_FX; fx.play('siren', 2); fx.play('coins'); fx.play('chime'); });
  await page.clock.runFor(10000);
  // T-803 RECURRING: the frame's own audio cannot unlock from a shell click (modelled autoplay rule), so the Desk's
  // sounds play through the shell's unlocked audio: the oscillators run in the shell window, none in the frame.
  await expect.poll(() => page.evaluate(() => (window as any).__osc)).toBe(19); // siren twice + coins + chime
  expect(await desk.evaluate(() => (window as any).__osc)).toBe(0);
  expect(await desk.evaluate(() => (window as any).__frameGestures)).toBe(0);
  expect(await desk.evaluate(() => (window as any).MIA_ALERT_FX.prefs())).toEqual({muted:false});   // T-909: the old saved volume is ignored
});


test('T-803 unlocking from the shell preserves an existing saved mute', async ({page}) => {
  await setup(page, false, true);
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.locator('#fx-banner')).toBeAttached();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'off');
  await page.locator('[data-chip="clock"]').click();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'off');   // a page click unlocks audio, never turns sound on
  const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
  expect(await desk.evaluate(() => (window as any).MIA_ALERT_FX.prefs())).toEqual({muted:true});
  expect(await desk.evaluate(() => (window as any).__osc)).toBe(0);
});

// T-803 RECURRING (owner 16 Oct: "every time I come to the Desk I have to enable sound"): the click that opens the Desk
// from another page is in the shell, before the frame exists. The Desk now plays through the shell's audio (unlocked by
// that click, alive for the whole app session), so no "Enable sound" appears after a page change.
test('T-803 opening the Desk from another page needs no Enable sound', async ({page}) => {
  await setup(page);
  await page.goto('/ai/news', {waitUntil: 'domcontentloaded'});
  await expect(page.locator('[data-chip="clock"]')).toBeVisible();
  // the clock is server-rendered; a click before hydration is a full page load (a new document with no user gesture, so
  // the browser keeps audio blocked: correct). This case is the in-app page change, so wait until the shell has hydrated
  // (the sound button is attached). Gate 251c1301 clicked before hydration under load.
  await expect(shellSound(page)).toHaveAttribute('data-live', 'true');
  await page.getByRole('link', {name: 'Desk', exact: true}).first().click();   // the only gesture: a shell nav click
  const frame = page.frameLocator('iframe[title="Market Orchestrator dashboard"]');
  await expect(frame.locator('#fx-banner')).toBeAttached();
  await expect(frame.getByRole('button', {name: 'Enable sound', exact: true})).toHaveCount(0);
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');   // T-909: the top-bar button needs no second click
  const desk = page.frames().find(f => f.url().endsWith('/orchestrator-ui'))!;
  expect(await desk.evaluate(() => (window as any).__frameGestures)).toBe(0);
});
