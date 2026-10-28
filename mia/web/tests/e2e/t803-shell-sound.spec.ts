import {test, expect, type Page} from './support/test';

// T-803 RECURRING (owner 16 Oct: "every time I come to the Desk I have to enable sound"): one shell gesture unlocks the
// app's audio for the whole session, also on the Desk. T-1645: the Desk is the React Desk drawn in the page (no frame), so
// the shell's own audio plays its sounds; the frame cases (a gesture forwarded into the Desk frame) went with the frame.
// Mocked empty GETs and a suspended WebAudio stub that resumes only after a gesture in its own document (the browser's
// autoplay rule; the test browser's navigator.userActivation reports true from the start, so it cannot model it).
const AT = new Date('2026-10-15T10:30:00Z');
const AUDIO = `(() => {
  window.__osc = 0; window.__gestures = 0;
  localStorage.setItem('mia-fx-prefs', JSON.stringify({muted:false, volume:0.4, v:2}));
  class Param {setValueAtTime(){} linearRampToValueAtTime(){} set value(v){}}
  class Node {connect(){}}
  class Osc extends Node {constructor(){super();this.frequency=new Param();}start(){window.__osc++;}stop(){}}
  class Gain extends Node {constructor(){super();this.gain=new Param();}}
  class Ctx {constructor(){this.state='suspended';this.currentTime=0;this.destination=new Node();}
    resume(){if(!window.__gestures) return Promise.reject(new Error('NotAllowedError'));
      this.state='running';return Promise.resolve();}createOscillator(){return new Osc();}createGain(){return new Gain();}}
  window.AudioContext=Ctx; window.webkitAudioContext=Ctx;
  for (const type of ['pointerdown','keydown']) document.addEventListener(type, () => window.__gestures++, true);
})();`;
// T-1399: the Alert box header (T-2116: in the closed rail on load; its state is read from the attributes)
const shellSound = (page: Page) => page.getByTestId('alert-box').locator('[data-control="sound"]');

// holdScripts: the app's JS chunks wait for it, so the server-rendered page stays un-hydrated until it resolves.
async function setup(page: Page, {muted = false, path = '/orchestrator', holdScripts}: {muted?: boolean; path?: string; holdScripts?: Promise<void>} = {}) {
  await page.clock.setFixedTime(AT);
  await page.addInitScript(AUDIO.replace('muted:false', `muted:${muted}`));
  await page.route('**/*', route => {
    const p = new URL(route.request().url()).pathname;
    if (p.startsWith('/api/') || p.startsWith('/mia-backend/')) return route.fulfill({json: {alerts: [], active: [], items: [], queue: {items: []}, acks: []}});
    return route.continue();
  });
  if (holdScripts) await page.route('**/_next/static/chunks/**', async route => { await holdScripts; await route.continue(); });
  await page.goto(path, {waitUntil: 'domcontentloaded'});
  await expect(page.locator('[data-chip="clock"]')).toBeVisible();
}

for (const gesture of ['pointerdown', 'keydown']) {
  test(`T-803 a shell ${gesture} on the Desk unlocks sound; no Enable sound, nothing framed`, async ({page}) => {
    await setup(page);
    await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
    await expect(shellSound(page)).toHaveAttribute('data-live', 'true');
    await expect(shellSound(page)).toHaveAttribute('data-sound', 'blocked');
    if (gesture === 'keydown') await page.keyboard.press('Shift');
    else await page.locator('[data-chip="clock"]').click();   // the shell clock, nothing of the Desk
    await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');
    await expect(page.getByRole('button', {name: 'Enable sound', exact: true})).toHaveCount(0);
    await expect(page.locator('iframe')).toHaveCount(0);
  });
}

// T-803 RECURRING (gate 1929506f): a click before React hydrates reached no listener (they are added in effects). The root
// layout's head script keeps it; the app's scripts are held, so the click is before hydration every time.
test('T-803 a shell click before hydration unlocks sound on the Desk', async ({page}) => {
  let releaseScripts!: () => void;
  const scriptsHeld = new Promise<void>(resolve => {releaseScripts = resolve;});
  await setup(page, {holdScripts: scriptsHeld});
  await expect(page.getByTestId('react-desk')).toHaveCount(0);   // not hydrated
  await page.locator('[data-chip="clock"]').click();             // server-rendered shell clock, the only gesture
  releaseScripts();
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');
});

test('T-803 unlocking from the shell preserves an existing saved mute', async ({page}) => {
  await setup(page, {muted: true});
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
  await expect(shellSound(page)).toHaveAttribute('data-live', 'true');
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'off');
  await page.locator('[data-chip="clock"]').click();
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'off');   // a page click unlocks audio, never turns sound on
  expect(await page.evaluate(() => (window as unknown as {__osc: number}).__osc)).toBe(0);
});

// the click that opens the Desk from another page is in the shell; the Desk plays through the shell's audio (unlocked by
// that click, alive for the whole app session), so no "Enable sound" appears after a page change
test('T-803 opening the Desk from another page needs no Enable sound', async ({page}) => {
  await setup(page, {path: '/ai/news'});
  await expect(shellSound(page)).toHaveAttribute('data-live', 'true');   // hydrated: an in-app page change, as below
  await page.getByRole('link', {name: 'Desk', exact: true}).first().click();   // the only gesture: a shell nav click
  await expect(page.getByTestId('react-desk')).toBeAttached({timeout: 20_000});
  await expect(page).toHaveURL(/\/orchestrator$/);
  await expect(page.locator('iframe')).toHaveCount(0);
  await expect(page.getByRole('button', {name: 'Enable sound', exact: true})).toHaveCount(0);
  await expect(shellSound(page)).toHaveAttribute('data-sound', 'on');   // T-909: the Alert box button needs no second click
});
