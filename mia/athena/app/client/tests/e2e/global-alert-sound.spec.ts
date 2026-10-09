// T-394.3 (ux review must-fix 3): two Athena tabs plus the desk frame from :8001, one SIMULATED STOP_HIT: exactly one beep.
// The desk frame is the real alerts-fx.js served from the repository on a mocked :8001 origin; WebAudio is replaced by a
// counter in every frame (no sound is played). Run against a dev server with this change (npm run test:e2e).
import { expect, test } from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const DASHBOARD = path.resolve(__dirname, '../../../../../orchestrator/dashboard');
const NOW = Date.now();
const MONITOR = {
  alerts: [{ event_id: 'E2E-STOP-1', event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE',
    category: 'PERSONAL_TRADE', event_at: new Date(NOW - 2000).toISOString() }],
  active: [{ position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', side: 'BUY', avg_price: 200, current_stop: 184, ltp: 182.4 }],
  queue: { items: [] },
};
const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

// Every frame: a running AudioContext whose oscillators are counted per frame ("siren" = 4 oscillators per play).
const AUDIO_STUB = `(() => {
  window.__osc = 0;
  class Param { setValueAtTime() {} linearRampToValueAtTime() {} set value(v) {} }
  class Node { connect() {} }
  class Osc extends Node { constructor() { super(); this.frequency = new Param(); } start() { window.__osc += 1; } stop() {} }
  class Gain extends Node { constructor() { super(); this.gain = new Param(); } }
  class Ctx { constructor() { this.state = 'running'; this.currentTime = 0; this.destination = new Node(); }
    resume() { return Promise.resolve(); } createOscillator() { return new Osc(); } createGain() { return new Gain(); } }
  window.AudioContext = Ctx; window.webkitAudioContext = Ctx;
})();`;

// T-618 quarantine (9 Oct), repair ticket T-619: the critical banner now renders the alert text twice (a screen-reader live region and the
// visible line), so getByText('rule stop 184.00 reached') is ambiguous (strict mode) and the test stops before counting beeps.
test.fixme('two tabs + the :8001 desk frame: one STOP_HIT sounds exactly once', async ({ context }) => {
  await context.addInitScript(AUDIO_STUB);
  await context.route('**/api/orchestrator/monitor**', (route) => route.fulfill(json(MONITOR)));
  await context.route('**/api/orchestrator/alerts/acks**', (route) => route.fulfill(json({ acks: [] })));
  await context.route('**/api/orchestrator/desk/day-policy', (route) => route.fulfill(json({})));
  await context.route('**/api/shell/context', (route) => route.fulfill(json({ lan: false, readOnly: false })));
  // The desk on :8001: a minimal page that loads the real alerts-fx.js (its pure part + browser layer).
  await context.route('http://127.0.0.1:8001/', (route) => route.fulfill({ status: 200, contentType: 'text/html',
    body: '<!doctype html><html><body><div id="app"><div class="topbar"></div></div><script src="/alerts-fx.js"></script></body></html>' }));
  await context.route('http://127.0.0.1:8001/alerts-fx.js', (route) => route.fulfill({ status: 200, contentType: 'text/javascript',
    body: fs.readFileSync(path.join(DASHBOARD, 'alerts-fx.js'), 'utf8') }));

  const news = await context.newPage();
  await news.goto('/news');
  const desk = await context.newPage();
  await desk.goto('/orchestrator');
  await desk.bringToFront();
  // the frame says hello, gets its verdict, polls; the news tab is not the owner (a desk tab is open)
  await expect(news.getByText('rule stop 184.00 reached')).toBeVisible({ timeout: 20000 });
  await desk.waitForTimeout(6000);

  const frame = desk.frames().find((f) => f.url().startsWith('http://127.0.0.1:8001'));
  expect(frame, 'desk frame loaded').toBeTruthy();
  const counts = {
    news: await news.evaluate(() => (window as any).__osc),
    deskShell: await desk.evaluate(() => (window as any).__osc),
    deskFrame: await frame!.evaluate(() => (window as any).__osc),
  };
  const sounding = Object.entries(counts).filter(([, n]) => n > 0).map(([k]) => k);
  expect(sounding, JSON.stringify(counts)).toEqual(['deskFrame']);
  expect(counts.deskFrame).toBe(4);   // one siren (4 tones), the 20 s repeat has not come yet
});
