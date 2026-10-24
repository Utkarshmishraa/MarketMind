// T-394.3 (ux review must-fix 3): two MIA tabs plus the desk frame (same-origin /orchestrator-ui, T-771), one SIMULATED STOP_HIT: exactly one beep.
// The desk frame is the real alerts-fx.js served from the repository at a mocked /orchestrator-ui; WebAudio is replaced by a
// counter in every frame (no sound is played). Run against a dev server with this change (npm run test:e2e).
import { expect, test } from './support/test';
import {mockConfigContext} from './support/config-context';
import fs from 'node:fs';
import path from 'node:path';

const DASHBOARD = path.resolve(__dirname, '../../../orchestrator/dashboard');
const NOW = Date.parse('2026-10-15T07:00:00Z'); // T-807: same fixed instant in both tabs and their frames.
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

// RECURRING (T-618/T-627): one assertive live region is the single announced copy. T-1399: the visible copy is the item in
// the one Alert box (a plain list item, not a live region), so it is never announced twice.
test('two tabs + the desk frame: one STOP_HIT sounds exactly once', async ({ context }) => {
  await context.addInitScript(AUDIO_STUB);
  await context.route('**/api/orchestrator/monitor**', (route) => route.fulfill(json((route.request().url().includes('view=alerts') ? {...MONITOR, view: 'alerts'} : MONITOR))));   // T-1269: view=alerts
  await context.route('**/api/orchestrator/alerts/acks**', (route) => route.fulfill(json({ acks: [] })));
  await context.route('**/api/orchestrator/desk/day-policy', (route) => route.fulfill(json({})));
  await mockConfigContext(context, {body: {}});   // T-1208: no config (the old shell context body carried none)
  await context.route('**/api/news**', (route) => route.fulfill(json({items: [], total: 0, page: {nextOffset: 0, hasMore: false}})));
  // The desk at /orchestrator-ui: a minimal page that loads the real alerts-fx.js (its pure part + browser layer).
  await context.route('**/orchestrator-ui', (route) => route.fulfill({ status: 200, contentType: 'text/html',
    body: '<!doctype html><html><body><div id="app"><div class="topbar"></div></div><script src="/alerts-fx.js"></script></body></html>' }));
  await context.route('**/alerts-fx.js', (route) => route.fulfill({ status: 200, contentType: 'text/javascript',
    body: fs.readFileSync(path.join(DASHBOARD, 'alerts-fx.js'), 'utf8') }));

  const news = await context.newPage();
  await news.clock.setFixedTime(new Date(NOW));
  await news.goto('/ai/news');
  const alertItem = news.getByTestId('alert-box').locator('[data-alert="E2E-STOP-1"]');
  await expect(alertItem).toBeVisible({timeout: 20000});
  await expect(alertItem).toHaveAttribute('data-tier', 'crit');
  await expect(alertItem.locator('[aria-live]')).toHaveCount(0);   // the item is not a second live region
  await expect(news.getByTestId('alert-box').locator('[aria-live="assertive"]'), 'one announced copy of the alert').toHaveCount(1);
  const announcer = news.getByTestId('global-alert-announcer');
  await expect(announcer).toHaveCount(1);
  await expect(announcer).toHaveAttribute('aria-live', 'assertive');
  await expect(announcer).toContainText('Critical: NIFTY26OCT24500CE');
  const desk = await context.newPage();
  await desk.clock.setFixedTime(new Date(NOW));
  await desk.goto('/orchestrator');
  await desk.bringToFront();
  // The frame URL is assigned by OrchestratorPage's client effect; wait for that render before unlocking its audio.
  await expect.poll(() => desk.frames().some((candidate) => candidate.url().endsWith('/orchestrator-ui')), {timeout: 10000})
    .toBe(true);
  // The browser needs a real user gesture before WebAudio can run. Unlock inside the desk frame, where the sound owner lives.
  const frame = desk.frames().find((f) => f.url().endsWith('/orchestrator-ui'));
  expect(frame, 'desk frame loaded').toBeTruthy();
  await frame!.locator('body').click({position: {x: 4, y: 4}});
  // the frame says hello, gets its verdict, polls; the news tab is not the owner (a desk tab is open)
  await expect(news.getByTestId('alert-box').locator('[data-alert="E2E-STOP-1"]')).toContainText('Stop level reached', { timeout: 20000 });
  await desk.waitForTimeout(6000);

  const counts = {
    news: await news.evaluate(() => (window as any).__osc),
    deskShell: await desk.evaluate(() => (window as any).__osc),
    deskFrame: await frame!.evaluate(() => (window as any).__osc),
  };
  const sounding = Object.entries(counts).filter(([, n]) => n > 0).map(([k]) => k);
  expect(sounding, JSON.stringify(counts)).toEqual(['deskFrame']);
  expect(counts.deskFrame).toBe(12);  // one CRITICAL siren (six sweeps, played twice), no 20 s repeat yet
});
