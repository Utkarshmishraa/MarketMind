// T-976 (from T-973, IEX 107 PE on 16 Oct: 13 lots traded all day, yet its IDEA chimed as an entry alert). A THIN option
// entry is a watch-only card: the app's alert shell never chimes for it (queue.watch_only, or a row the server flagged
// watch_only), while an ordinary new idea still chimes once. SIMULATED /monitor payloads, fixed clock; WebAudio is a counter
// (no sound is played). Old shell: the flagged THIN row chimed like any new idea.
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
const thin = card('THIN976', {
  blocked_by: ['LIQUIDITY_THIN'], liquidity: { verdict: 'THIN', bid: 2.25, ask: 2.33, reasons: ['volume 2 lots below minimum 100'] },
  watch_only: { code: 'LIQUIDITY_THIN', line: 'hard to exit: volume 2 lots below minimum 100' } });

test('a THIN watch-only card never chimes in the app; an ordinary new idea chimes once', async ({ page }) => {
  await page.addInitScript(AUDIO_STUB);
  let monitor: Record<string, unknown> = { alerts: [], active: [], queue: { items: [], watch_only: [] } };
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
  // The server lists a THIN card under queue.watch_only, and flags it watch_only if it is ever in items: no chime either way
  await nextPoll({ alerts: [], active: [], queue: { items: [thin], watch_only: [thin] } }, NOW + 16000);
  expect(await page.evaluate(() => (window as any).__osc), 'a THIN watch-only card must not chime').toBe(0);
  await nextPoll({ alerts: [], active: [], queue: { items: [{ ...thin, watch_only: null, liquidity: { verdict: 'OK' } }], watch_only: [] } }, NOW + 32000);
  expect(await page.evaluate(() => (window as any).__osc), 'a THIN card that later reads OK never chimes late').toBe(0);
  await nextPoll({ alerts: [], active: [], queue: { items: [card('OK976')], watch_only: [] } }, NOW + 48000);
  await expect.poll(() => page.evaluate(() => (window as any).__osc), { timeout: 5000 }).toBe(2);   // one chime = two notes
});
