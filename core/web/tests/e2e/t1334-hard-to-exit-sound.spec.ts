// T-3092 (owner decision 6 Nov 2026, reversing T-1348 and T-2953): every new idea notifies: a hard-to-exit or blocked card's
// alert rings too, once per alert, stating why it cannot be taken. SIMULATED /monitor payloads, fixed clock; WebAudio is a
// counter (no sound is played).
// T-1607: time passes on ONE test clock (page.clock.install + runFor: the wall clock, the timers and performance.now move
// together, as in the field). The shell decides a poll is due on the wall clock and the data hub ages its kept answers on
// the monotonic clock (39fbeaa7); stepping only the wall clock (setFixedTime) left the hub's answer 1.5 s old, so the due
// poll was served from it and no new read reached the backend.
import { expect, test } from './support/test';
import {mockConfigContext} from './support/config-context';

const NOW = Date.parse('2026-10-16T05:25:00Z'); // Fri 16 Oct 2026 10:55 IST
const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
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
const contract = { tradingsymbol: 'IEX26OCT107PE', option_type: 'PE', lot_size: 4350, underlying: 'IEX', strike: 107 };
const card = (id: string, over: Record<string, unknown> = {}) => ({
  event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: `SIMULATED ${id}`,
  event_at: new Date(NOW - 30000).toISOString(),
  payload: { symbol: 'IEX', event_type: 'IDEA', price: 2.8, idea_id: `i-${id}`, contract, detail: { stop: 2.35, targets: [3.1] } },
  risk_gate: { verdict: 'PASS', checks: [] }, liquidity: { verdict: 'OK', bid: 2.3, ask: 2.31 }, ...over });
const ideaAlert = (id: string, text: string) => ({ event_id: id, alert_key: `k-${id}`, event_type: 'NEW_IDEA', category: 'OPTION_IDEA', tier: 'action',
  event_at: new Date(NOW - 30000).toISOString(), idea_id: `i-${id}`, tradingsymbol: contract.tradingsymbol, verification: { ready: false, text } });

test('an idea alert rings once, hard to exit or not; a row with no alert makes no sound', async ({ page }) => {
  await page.addInitScript(AUDIO_STUB);
  let monitor: Record<string, unknown> = { alerts: [], active: [], queue: { items: [] } };
  let polls = 0;
  await page.route('**/api/ideas/monitor**', (route) => { polls += 1; return route.fulfill(json((route.request().url().includes('view=alerts') ? {...monitor, view: 'alerts'} : monitor))); });   // T-1269: view=alerts
  await page.route('**/api/ideas/alerts/acks**', (route) => route.fulfill(json({ acks: [] })));
  // the session schedule: an unverified day fails closed (NO CALENDAR: no new alert sounds), so the fixture is in session
  await page.route('**/api/ideas/session/mode', (route) => route.fulfill(json({ mode: 'LIVE', session: 'ACTIVE', trading_day: true, closes_in_seconds: 16200, label: 'In session' })));
  await mockConfigContext(page, {body: {}});   // T-1208: no config (the old shell context body carried none)
  await page.route('**/api/news**', (route) => route.fulfill(json({ items: [], total: 0, page: { nextOffset: 0, hasMore: false } })));
  await page.clock.install({ time: new Date(NOW) });
  await page.goto('/ai/news');
  await page.locator('body').click({ position: { x: 4, y: 4 } });   // the browser's audio gesture
  await expect.poll(async () => { await page.clock.runFor(500); return polls; }, { timeout: 15000 }).toBeGreaterThanOrEqual(1);   // the first read
  const nextPoll = async (body: Record<string, unknown>) => {
    const before = polls;
    monitor = body;
    await page.clock.runFor(16000);   // the shell polls every 15 s
    await expect.poll(async () => { await page.clock.runFor(100); return polls; }, { timeout: 15000 }).toBeGreaterThan(before);
    await page.clock.runFor(1500);   // the payload is ingested on the tick of the read
  };
  const osc = () => page.evaluate(() => (window as any).__osc);
  await nextPoll({ alerts: [], active: [], queue: { items: [card('NOALERT')] } });
  expect(await osc(), 'a queue row with no alert makes no sound').toBe(0);
  const one = ideaAlert('OK1334', 'Not verified: Watch only - type not proven');
  await nextPoll({ alerts: [one], active: [], queue: { items: [] } });
  await expect.poll(async () => { await page.clock.runFor(100); return osc(); }, { timeout: 5000 }).toBe(2);   // one chime = two notes
  await nextPoll({ alerts: [one], active: [], queue: { items: [] } });
  expect(await osc(), 'once per alert').toBe(2);
  const thin = ideaAlert('THIN1334', 'Not verified: Too little volume: 2 lots (min 100)');
  await nextPoll({ alerts: [one, thin], active: [], queue: { items: [] } });
  await expect.poll(async () => { await page.clock.runFor(100); return osc(); }, { timeout: 5000 }).toBe(4);
});
