// T-340 browser test of the Trade coach against SIMULATED fixtures (no Kite, no engine, no orders): info affordances (hover, tap,
// keyboard, Esc), numbered badges + Learn-mode toggle persistence, the "Before you take it" checklist (PASS / WARN / UNKNOWN from the card's
// own values), the tracking guide, no layout shift, 1366x768 and 390x844. Serves the real dashboard files plus a fixture API on a spare port.
// Run (WSL): node tests/e2e/coach-ui.cjs     env: PLAYWRIGHT_MODULE, SHOTS=dir. Exit 0 when every assertion passes.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const DASH = path.resolve(__dirname, '../../mia/orchestrator/dashboard');
const LIB = path.resolve(__dirname, '../../mia/orchestrator/dashboard/vendor/lightweight-charts.js');
const SHOTS = process.env.SHOTS || path.resolve(__dirname, '../../evidence/private/ui-review/polish/orch');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const store = new Map(), posts = [];
const NOW = () => new Date().toISOString();
const position = {key: 'p1', name: 'NIFTY 24500 CE', tradingsymbol: 'NIFTY26OCT24500CE', exchange: 'NFO', kind: 'OPTION', side: 'BUY', quantity: 65, lots: 1, lot_size: 65,
  avg_price: 100, ltp: 118, pnl: 1350, pnl_pct: 18, stop: 80, initial_stop: 80, current_stop: 100, trailing_stop: 100, stop_trailed: true, levels_valid: true,
  targets: [120, 140], verdict: {action: 'HOLD', headline: 'Above cost, stop at cost'}, opened_at: NOW(), instrument_token: 4242, quote_age_seconds: 3, source: 'PERSONAL',
  early_exit: {active: [{code: 'MOMENTUM_FADE', reason: 'momentum faded 3 bars in a row'}]}};
const liq = (verdict, extra = {}) => ({verdict, reasons: verdict === 'OK' ? [] : [verdict === 'THIN' ? 'spread 4.10% above the 2.5% limit' : 'one-sided book'], source: 'insight', as_of: NOW(),
  spread_pct: verdict === 'NO_QUOTE' ? null : verdict === 'THIN' ? 4.1 : 1.2, bid: 99, ask: 100, volume_lots: verdict === 'THIN' ? 12 : 480, oi_lots: 5200, lot_size: 65,
  limits: {max_spread_pct: 2.5, min_volume_lots: 50, min_oi_lots: 500}, ...extra});
const qItem = (id, sym, over = {}) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', title: sym, symbol: sym, event_at: NOW(), message: 'SIMULATED idea ' + sym,
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i-' + id, contract: {tradingsymbol: sym, option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 24500, expiry: '2026-10-27', instrument_token: 9000},
    detail: {stop: 80, targets: [130, 150], reasons: ['SIMULATED reason']}}, risk_gate: {verdict: 'PASS', checks: [], reasons: []}, ...over});
const monitor = () => ({version: 'v1', as_of: NOW(), config: {quote_stale_seconds: 30, dedupe_seconds: 300, closed_linger_seconds: 0}, active: [position], waiting: [], closed_today: [],
  queue: {items: [qItem('q-ok', 'NIFTY26OCT24500CE', {liquidity: liq('OK'), sizing: {fit: 'FITS', unit: 'lots', lots_that_fit: 2, lots_that_fit_by_risk: 2, lots_that_fit_by_capital: 3, binding: 'risk', one_lot_notional: 7500, required_reward_risk: 1.4, information_only: true, decides: 'nothing: personal limits are advisory (D-006); this block is information only'}}), qItem('q-thin', 'NIFTY26OCT24600CE', {liquidity: liq('THIN'), blocked_by: ['LIQUIDITY_THIN']}),
    qItem('q-noq', 'NIFTY26OCT24700CE', {liquidity: liq('NO_QUOTE'), blocked_by: ['LIQUIDITY_NO_QUOTE']}), qItem('q-inv', 'NIFTY26OCT24400CE', {blocked_by: ['INVALID_LEVELS'], levels_issue: 'STOP_NOT_BELOW_ENTRY'})],
  blocked: [], held: [], watch: [], backlog: []},
  alerts: [{event_id: 'a-crit', event_at: NOW(), event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'p1', title: 'Stop hit', name: 'NIFTY 24500 CE'},
    {event_id: 'a-act', event_at: NOW(), event_type: 'TARGET_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'p1', title: 'Target hit', name: 'NIFTY 24500 CE'}]});
const idea = {idea_id: 'i1', kind: 'OPTION', symbol: 'NIFTY', side: 'BUY', status: 'ACTIVE', stored_status: 'ACTIVE', contract_state: 'VALID', entry: 100, stop: 100, initial_stop: 80, stop_trailed: true, levels_valid: true,
  levels_issue: null, targets: [120, 140], score: 71, horizon: null, entry_at: NOW(), reasons: ['SIMULATED'], approval: {}, notified: true,
  contract: {tradingsymbol: 'NIFTY26OCT24500CE', option_type: 'CE', lot_size: 65, underlying: 'NIFTY', strike: 24500, expiry: '2026-10-27', expiry_display: '27 Oct', strike_display: '24500'},
  events: [{event_id: 'e1', type: 'ENTRY', at: NOW(), price: 100, detail: {stop: 80, targets: [120, 140]}}]};
const candles = () => {
  const out = []; let t = Math.floor(Date.now() / 1000 / 300) * 300 - 80 * 300, p = 100;
  for (let i = 0; i < 80; i += 1) { const o = p, c = p + Math.sin(i / 5); out.push({time: t, open: o, high: Math.max(o, c) + 0.5, low: Math.min(o, c) - 0.5, close: c}); p = c; t += 300; }
  return {candles: out, vwap: [], markers: []};
};
const byIdLot = (page, id) => page.locator('.queue-row[data-key="' + id + '"] .idea-lot').first().textContent();
const json = (res, body, status = 200) => { res.writeHead(status, {'content-type': 'application/json'}); res.end(JSON.stringify(body)); };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x'), p = u.pathname;
  if (p === '/') { res.writeHead(200, {'content-type': 'text/html'}); return res.end(fs.readFileSync(path.join(DASH, 'index.html'))); }
  if (p === '/chart-library.js') { res.writeHead(200, {'content-type': 'text/javascript'}); return res.end(fs.readFileSync(LIB)); }
  const m = /^\/([a-z-]+\.(js|css|json))$/.exec(p);
  if (m && fs.existsSync(path.join(DASH, m[1]))) { res.writeHead(200, {'content-type': {js: 'text/javascript', css: 'text/css', json: 'application/json'}[m[2]]}); return res.end(fs.readFileSync(path.join(DASH, m[1]))); }
  if (p === '/api/orchestrator/status') return json(res, {status: 'ready', mode: 'SHADOW', providers: [], latest_decision: null, risk_today: RISK});
  if (p === '/api/orchestrator/picks') return json(res, picks());
  if (p === '/api/orchestrator/ideas/config') return json(res, {config_version: 'x', risk_limits: {min_risk_reward: 1.5, one_r_rupees: 3000, daily_budget_rupees: 9000, limits_enforcement: 'ADVISORY', mode: 'enforce', idea_gate: {mode: 'enforce'}}});
  if (p === '/api/orchestrator/monitor') return json(res, monitor());
  if (p === '/api/orchestrator/ideas') return json(res, {items: [idea]});
  if (p === '/api/orchestrator/test-mode') return json(res, {enabled: false});
  if (p === '/api/orchestrator/session/mode') return json(res, {mode: 'LIVE', session: 'ACTIVE', calendar_verified: true});
  if (p === '/api/orchestrator/observed-signals') return json(res, {session: 'ACTIVE', as_of: NOW(), engine: 'OK', session_live: true, notice: 'SIMULATED', counts: {total: 3, running: 2, closed: 1}, signals: []});
  if (p === '/api/orchestrator/alerts/acks') return json(res, {as_of: NOW(), snooze_minutes: [5, 15], acks: [...store.values()]});
  if (p === '/api/orchestrator/alerts/ack') {
    let body = '';
    req.on('data', c => { body += c; });
    req.on('end', () => { const b = JSON.parse(body); posts.push(b); store.set(b.key, {key: b.key, symbol: b.symbol, kind: b.kind, acked: true, snoozed: false}); json(res, {ok: true}); });
    return;
  }
  if (p === '/api/orchestrator/watch/chart' || p.endsWith('/chart')) return json(res, candles());
  json(res, {detail: 'fixture: not found', items: []}, 404);
});

// picks fixture (from picks-ui.cjs)
const CTL = {mode: 'ok', tick: 0, reorder: 0, status: 0};
let calls = 0;
const NAMES = ['RELIANCE', 'TATASTEEL', 'HDFCBANK', 'INFY', 'BAJAJ-AUTO', 'SBIN', 'ITC', 'LT'];
function pick(i, slot, rank) {
  const sym = NAMES[i], base = 1000 + i * 137, buy = i % 2 === 0, jit = Math.sin(CTL.tick * 1.3 + i) * 2;
  const entry = +(base * 1.01).toFixed(2), stop = +(buy ? entry * 0.985 : entry * 1.015).toFixed(2);
  const dist = Math.max(0.05, 0.9 - i * 0.12 - CTL.tick * 0.01);
  let status = i === 1 ? 'NEAR' : i === 4 ? 'WATCHING' : i === 2 ? 'TRIGGERED' : 'WATCHING';
  if (i === 1 && CTL.status) status = 'TRIGGERED';
  const trig = ['TRIGGERED', 'ACTIVE'].includes(status);
  return {rank, slot, symbol: sym, name: sym + ' Ltd', side: buy ? 'BUY' : 'SELL', instrument_token: 7000 + i, status, locked: trig, score: 70 + i + (CTL.tick % 3) * 0.4,
    score_parts: {momentum: 0.8, proximity: 0.6 + i / 20, rvol: 0.5, market: 0.7, rr: 0.9, liquidity: 0.95, compression: null},
    trigger: {kind: ['PDH', 'PDL', 'ORB_HIGH', '20D_HIGH', 'OTHER', 'ORB_LOW', 'PDH', 'PDL'][i], level: entry},
    levels: {entry, stop, targets: [+(entry * 1.02).toFixed(2), +(entry * 1.035).toFixed(2), +(entry * 1.05).toFixed(2)], rr_t1: 1.6 + i / 10},
    ltp: +(base + jit).toFixed(2), change_pct: +(0.4 + i * 0.3 + jit / 10).toFixed(2), distance_pct: +dist.toFixed(2), distance_atr: +(dist / 1.1).toFixed(2),
    rel_volume: i === 3 ? null : 1.1 + i / 4, tags: ['SECTOR_LEADER', 'GAP_UP'].slice(0, i % 3), added_at: '2026-10-06T09:31:00+05:30', triggered_at: trig ? '2026-10-06T10:02:00+05:30' : null,
    triggered_price: trig ? entry : null, outcome: null, why: ['Closed above the 20D high on 2x volume', 'Sector index +0.8%'], blocked_by: i === 4 ? ['Spread too wide at the open'] : [],
    idea_id: null, contract_to_watch: i === 0 ? {tradingsymbol: 'RELIANCE26OCT1000CE', strike: 1000, expiry: '2026-10-27'} : null, tick_age_s: 2,
    backtest: i === 0 ? {verdict: 'SHADOW', n: 34, hit_rate: 0.56, hit_rate_ci: [0.39, 0.72], mean_r_after_costs: 0.21, window: '2025-10..2026-09', source: 'replay', status: 'OK'} : i === 1 ? {status: 'MISSING'} : null,
    ack: {state: ['NONE', 'ACKNOWLEDGED', 'APPROVED', 'REJECTED', 'NONE'][i % 5], at: '2026-10-06T10:05:00+05:30', by: 'orchestrator'}};
}
function picks() {
  calls += 1;
  const order = CTL.reorder ? [1, 0, 2, 3, 5] : [0, 1, 2, 3, 4];
  const base = {as_of: new Date().toISOString(), session_open: CTL.mode !== 'closed', mode: CTL.mode === 'demo' ? 'demo' : 'observe',
    rules: {max_picks: 5, max_triggered_per_day: 5, rescore_times_ist: ['09:30', '11:00', '13:00', '14:30'], near_atr: 0.5, min_rr: 1.5, confirm_on_close: true},
    counts: {watching: 3, near: 1, triggered_today: 1, cap: 5, candidates: 8}, engine: CTL.mode === 'unreachable' ? 'UNREACHABLE' : CTL.mode === 'stale' ? 'STALE' : 'OK',
    picks: order.map((i, k) => pick(i, k + 1, k + 1)), more: [pick(6, null, 6), pick(7, null, 7)],
    events: [{time: '2026-10-06T10:02:00+05:30', symbol: 'HDFCBANK', event: 'TRIGGERED', price: 1274, detail: 'closed above PDH'}, {time: '2026-10-06T09:31:00+05:30', symbol: 'RELIANCE', event: 'ADDED', price: null, detail: ''}],
    notes: CTL.mode === 'demo' ? ['demo fixture'] : []};
  if (CTL.mode === 'empty') return {...base, picks: [], more: [], events: [], counts: {watching: 0, near: 0, triggered_today: 0, cap: 5, candidates: 0}};
  return base;
}
// Polish screenshot set (6 Oct): Orchestrator page at 1366x768 and 390x844 against the simulated fixtures. SHOTS=dir, TAG=before|after.
const RISK = {available: true, date: '2026-10-06', daily_loss_rupees: 1650, daily_budget_rupees: 9000, daily_loss_pct: 18.3, trades_taken: 2, max_trades_per_day: 5};
(async () => {
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const URL0 = `http://127.0.0.1:${server.address().port}/`;
  const browser = await chromium.launch({headless: true});
  const tag0 = process.env.TAG || 'after';
  // T-345: VPS="1920x1080,1366x768,390x844" picks the viewports; DENSITY=compact|comfort sets the stored preference first
  const VPS = (process.env.VPS || '1366x768,390x844').split(',').map(s => { const [w, h] = s.split('x').map(Number); return {width: w, height: h, isMobile: w < 500}; });
  for (const vp of VPS) {
    const ctx = await browser.newContext({viewport: {width: vp.width, height: vp.height}, isMobile: Boolean(vp.isMobile), hasTouch: Boolean(vp.isMobile)});
    const page = await ctx.newPage();
    if (process.env.DENSITY) await page.addInitScript(d => { try { localStorage.setItem('mia.density', d); } catch {} }, process.env.DENSITY);
    const errs = []; page.on('pageerror', e => errs.push(String(e)));
    const t = `${vp.width}x${vp.height}`;
    await page.goto(URL0, {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('tr.mon-row'); await page.waitForSelector('.queue-row');
    await sleep(2500);
    await page.evaluate(() => { document.getElementById('nifty-price').textContent = '24,512.35'; document.getElementById('nifty-change').textContent = '+0.42%'; });
    console.log(t, 'topbar overflow px:', await page.evaluate(() => { const b = document.querySelector('.compact-topbar'); return b.scrollWidth - b.clientWidth; }));
    if (process.env.WIDTHS) console.log(await page.evaluate(() => [...document.querySelector('.compact-topbar').children, ...document.querySelector('.topbar-right').children].map(c => (c.className || c.id || c.tagName) + ':' + Math.round(c.getBoundingClientRect().width)).join(' | ')));
    if (process.env.OVER) console.log(await page.evaluate(() => [...document.querySelectorAll("body *")].filter(n => n.getBoundingClientRect().right > 392 && n.offsetParent && !n.closest(".topbar-tabs")).slice(0,12).map(n => (n.className || n.id || n.tagName) + ":" + Math.round(n.getBoundingClientRect().right))));
    if (process.env.MEASURE) console.log(t, JSON.stringify(await page.evaluate(() => {
      const q = s => document.querySelector(s), cs = n => getComputedStyle(n), rgb = c => (c.match(/[d.]+/g) || []).map(Number);
      const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const bgOf = n => { for (; n; n = n.parentElement) { const c = rgb(cs(n).backgroundColor); if (c.length >= 3 && (c[3] === undefined || c[3] > 0.9)) return c; } return [6, 6, 8]; };
      let worst = [99, ''], low = 0;
      for (const n of document.querySelectorAll('body *')) {
        if (!n.offsetParent || !n.childNodes.length || ![...n.childNodes].some(c => c.nodeType === 3 && c.textContent.trim())) continue;
        const c = rgb(cs(n).color), b = bgOf(n), l1 = lum(c), l2 = lum(b), r = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
        if (r < 4.5) { low++; if (r < worst[0]) worst = [+r.toFixed(2), (n.className || n.tagName) + ':' + n.textContent.trim().slice(0, 24)]; }
      }
      const td = q('.mon-table td.col-ltp') || q('.mon-table td'), r0 = q('tr.mon-row');
      const lefts = [...new Set([...document.querySelectorAll('.desk-left > .mon-section:not([hidden]), .desk-right > .mon-section:not([hidden])')].map(n => Math.round(n.getBoundingClientRect().left)))];
      const chips = [...document.querySelectorAll('.mon-chip,.verdict-chip,.q-chip,.pk-chip,.scan-badge,.pk-badge')].filter(n => n.offsetParent).map(n => parseFloat(cs(n).fontSize));
      const btns = [...document.querySelectorAll('.q-actions .btn, .dock-tf, .density-ctl button, .compact-topbar .icon-btn')].filter(n => n.offsetParent).map(n => Math.round(n.getBoundingClientRect().height));
      return {bodyFs: cs(document.body).fontSize, rowH: r0 && Math.round(r0.getBoundingClientRect().height), ltpFs: td && cs(td).fontSize, ltpW: td && cs(td).fontWeight, padPanel: cs(q('.mon-active')).paddingTop, columns: lefts.length, lefts, minChip: Math.min(...chips), minBtnH: Math.min(...btns), lowContrast: low, worst, appW: Math.round(q('#app').getBoundingClientRect().width), vw: innerWidth, barH: Math.round(q('.compact-topbar').getBoundingClientRect().height), hov: document.documentElement.scrollWidth - innerWidth};
    })));
    if (process.env.WIDE) console.log(await page.evaluate(() => [...document.querySelectorAll('.compact-topbar *')].filter(n => n.getBoundingClientRect().right > innerWidth + 1).map(n => (n.className || n.id || n.tagName) + ':' + Math.round(n.getBoundingClientRect().right)).slice(0, 8).join(' | ')));
    if (process.env.TOUR) {
      await page.waitForSelector('#lm-tour'); await sleep(900);
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-tour1.png`)});
      await page.click('#lm-tour .lm-primary'); await sleep(500);
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-tour2.png`)});
      await page.click('#lm-tour .lm-primary'); await sleep(500);
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-tour3.png`)});
      await page.click('#lm-tour .lm-primary'); await sleep(300);
      assert.equal(await page.locator('#lm-tour').count(), 0);
      await page.click('#lm-caret'); await sleep(200);
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-menu.png`)});
      await page.click('#lm-menu button:first-child'); await sleep(300);
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-discipline.png`)});
      await page.keyboard.press('Escape');
      await page.click('#lm-caret'); await page.click('#lm-menu button:nth-child(2)'); await page.waitForSelector('#lm-tour');
      await page.keyboard.press('Escape');
      if (await page.locator('#scanner-panel .ph-btn').isVisible()) { await page.locator('#scanner-panel .ph-btn').click(); await sleep(300); await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-scanner-help.png`)}); }
    } else {
      await page.evaluate(() => { try { localStorage.setItem('mia.tour.done', '1'); } catch {} }); await page.evaluate(() => document.getElementById('lm-tour')?.remove());
      await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}.png`)});
      if (process.env.FULL) await page.screenshot({path: path.join(SHOTS, `${tag0}-${t}-full.png`), fullPage: true});
    }
    console.log(t, 'errors:', errs.length ? errs : 'none', 'meter:', await page.locator('#risk-meter').innerText().catch(() => '?'));
    await ctx.close();
  }
  await browser.close(); server.close();
})();
