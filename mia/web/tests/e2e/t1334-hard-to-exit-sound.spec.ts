// T-1334 (owner 22 Oct: "hard to exit card should now flow into the main alerts"; replaces the T-976 watch-only rule).
// A THIN-only entry card is an entry alert: the server keeps its gate BLOCK (approval needs a written reason) and stamps
// hard_to_exit.entry_alert, and the app's alert shell chimes it once like any new idea. A BLOCK card WITHOUT that flag
// (e.g. NO_QUOTE, past the stop) never chimes. SIMULATED /monitor payloads, fixed clock; WebAudio is a counter (no sound
// is played). Old shell: every BLOCK row was skipped, so the hard-to-exit entry never chimed.
import { expect, test } from './support/test';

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

test('a hard-to-exit entry chimes once; a blocked card without the flag never chimes; an ordinary idea chimes once', async ({ page }) => {
  await page.addInitScript(AUDIO_STUB);
  let monitor: Record<string, unknown> = { alerts: [], active: [], queue: { items: [] } };
  let polls = 0;
  await page.route('**/api/orchestrator/monitor**', (route) => { polls += 1; return route.fulfill(json((route.request().url().includes('view=alerts') ? {...monitor, view: 'alerts'} : monitor))); });   // T-1269: view=alerts
  await page.route('**/api/orchestrator/alerts/acks**', (route) => route.fulfill(json({ acks: [] })));
  await page.route('**/api/orchestrator/desk/day-policy', (route) => route.fulfill(json({})));
  await page.route('**/api/shell/context', (route) => route.fulfill(json({ lan: false, readOnly: false })));
  await page.route('**/api/news**', (route) => route.fulfill(json({ items: [], total: 0, page: { nextOffset: 0, hasMore: false } })));
  await page.clock.setFixedTime(new Date(NOW));
  await page.goto('/ai/news');
  await page.locator('body').click({ position: { x: 4, y: 4 } });   // the browser's audio gesture
  await expect.poll(() => polls, { timeout: 15000 }).toBeGreaterThanOrEqual(1);   // the priming payload (never chimes)
  const nextPoll = async (body: Record<string, unknown>, at: number) => {
    const before = polls;
    monitor = body;
    await page.clock.setFixedTime(new Date(at));   // the shell polls every 15 s on its own clock
    await expect.poll(() => polls, { timeout: 15000 }).toBeGreaterThan(before);
    await page.waitForTimeout(1500);   // the payload is ingested on the same tick as the read
  };
  await nextPoll({ alerts: [], active: [], queue: { items: [refused] } }, NOW + 16000);
  expect(await page.evaluate(() => (window as any).__osc), 'a blocked card without entry_alert must not chime').toBe(0);
  await nextPoll({ alerts: [], active: [], queue: { items: [refused, thin] } }, NOW + 32000);
  await expect.poll(() => page.evaluate(() => (window as any).__osc), { timeout: 5000 }).toBe(2);   // one chime = two notes
  await nextPoll({ alerts: [], active: [], queue: { items: [refused, thin, card('OK1334')] } }, NOW + 48000);
  await expect.poll(() => page.evaluate(() => (window as any).__osc), { timeout: 5000 }).toBe(4);   // the new idea: one more chime
});
