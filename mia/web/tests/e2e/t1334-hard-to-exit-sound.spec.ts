// T-1334, revised by the owner 22 Oct ~15:15 (T-1348): "lets skip hard to exit trades as those are risky, keep on left
// menu but folded at the footer bar". A THIN-only entry card (gate BLOCK, hard_to_exit.entry_alert) never chimes: the
// server lists it in queue.hard_to_exit, and even a payload that still carried it in queue.items stays silent. A BLOCK
// card of any kind never chimes; an ordinary new idea chimes once. SIMULATED /monitor payloads, fixed clock; WebAudio is
// a counter (no sound is played). Old shell (T-1334 13:45): the thin-only card chimed.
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
const thin = card('THIN1334', {
  risk_gate: { verdict: 'BLOCK', checks: [{ name: 'option_volume', status: 'FAIL' }] },
  liquidity: { verdict: 'THIN', bid: 2.25, ask: 2.33, reasons: ['volume 2 lots below minimum 100'] },
  hard_to_exit: { code: 'LIQUIDITY_THIN', line: 'hard to exit: volume 2 lots below minimum 100', entry_alert: true } });
const refused = card('REFUSED1334', { risk_gate: { verdict: 'BLOCK', checks: [{ name: 'quote_vs_levels', status: 'FAIL' }] },
  liquidity: { verdict: 'NO_QUOTE' } });

test('a hard-to-exit card never chimes; a blocked card never chimes; an ordinary idea chimes once', async ({ page }) => {
  await page.addInitScript(AUDIO_STUB);
  let monitor: Record<string, unknown> = { alerts: [], active: [], queue: { items: [] } };
  let polls = 0;
  await page.route('**/api/orchestrator/monitor**', (route) => { polls += 1; return route.fulfill(json((route.request().url().includes('view=alerts') ? {...monitor, view: 'alerts'} : monitor))); });   // T-1269: view=alerts
  await page.route('**/api/orchestrator/alerts/acks**', (route) => route.fulfill(json({ acks: [] })));
  await page.route('**/api/orchestrator/desk/day-policy', (route) => route.fulfill(json({})));
  // the session schedule: an unverified day fails closed (NO CALENDAR: no new alert sounds), so the fixture is in session
  await page.route('**/api/orchestrator/session/mode', (route) => route.fulfill(json({ mode: 'LIVE', session: 'ACTIVE', trading_day: true, closes_in_seconds: 16200, label: 'In session' })));
  await mockConfigContext(page, {body: {}});   // T-1208: no config (the old shell context body carried none)
  await page.route('**/api/news**', (route) => route.fulfill(json({ items: [], total: 0, page: { nextOffset: 0, hasMore: false } })));
  await page.clock.install({ time: new Date(NOW) });
  await page.goto('/ai/news');
  await page.locator('body').click({ position: { x: 4, y: 4 } });   // the browser's audio gesture
  await expect.poll(async () => { await page.clock.runFor(500); return polls; }, { timeout: 15000 }).toBeGreaterThanOrEqual(1);   // the priming payload (never chimes)
  const nextPoll = async (body: Record<string, unknown>) => {
    const before = polls;
    monitor = body;
    await page.clock.runFor(16000);   // the shell polls every 15 s
    await expect.poll(async () => { await page.clock.runFor(100); return polls; }, { timeout: 15000 }).toBeGreaterThan(before);
    await page.clock.runFor(1500);   // the payload is ingested on the tick of the read
  };
  await nextPoll({ alerts: [], active: [], queue: { items: [refused] } });
  expect(await page.evaluate(() => (window as any).__osc), 'a blocked card without entry_alert must not chime').toBe(0);
  await nextPoll({ alerts: [], active: [], queue: { items: [refused, thin], hard_to_exit: [thin] } });
  expect(await page.evaluate(() => (window as any).__osc), 'the hard-to-exit card is skipped: no chime').toBe(0);
  // T-2111: an idea chimes only once the server moves it to Ready to take (desk_action TAKE with its READY_TO_TAKE alert key)
  const ready = card('OK1334', { desk_action: 'TAKE', ready_alert_key: 'READY_TO_TAKE:OK1334' });
  await nextPoll({ alerts: [], active: [], queue: { items: [refused, thin, ready], hard_to_exit: [thin] } });
  await expect.poll(async () => { await page.clock.runFor(100); return page.evaluate(() => (window as any).__osc); }, { timeout: 5000 }).toBe(2);   // the new idea: one chime = two notes
});
