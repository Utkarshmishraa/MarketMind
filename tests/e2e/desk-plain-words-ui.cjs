// T-1473 (owner 23 Oct 21:00: "on UI we still have no understandable text, can we get them removed and put meaningful
// context instead"). SIMULATED fixture (desk-fixture.cjs), page clock fixed, 1366x768. The Desk list, every row's case
// file, and every Review section (details opened) must show no internal code in visible text: no SCREAMING_CASE or
// snake_case word (TRACKER_PNL_CONTRACT_V1, net_since_entry, instrument_token, time_stop ...), no UNCALIBRATED /
// UNVALIDATED, no "name match", "not measured", "unversioned". The rule and the words are the ONE shared map
// (mia/web/lib/ui-core/plain-words.js, loaded by the Desk as /ui-core/plain-words.js). Tickers, CE / PE, GTT, LTP, P&L,
// IST, SHADOW, OI, VIX and F&O have no underscore and pass. Fails on the old code (Review › Your closed trades read
// "P&L basis gross: SINCE_ENTRY_FILLS_FIFO_V1 · charges: MIA_ESTIMATE_COSTS_YAML", the plan exit rule
// "early_exit.yaml time_stop.last_exit_ist", Scanner "thresholds are UNCALIBRATED configuration values").
// Run (WSL): node tests/e2e/desk-plain-words-ui.cjs   env: PLAYWRIGHT_MODULE. Exit 0 = passed.
const assert = require('node:assert/strict');
const http = require('node:http');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');

const found = new Map();
async function scan(page, where) {
  const rows = await page.evaluate(() => {
    const rx = new RegExp(globalThis.MIA_PLAIN.FORBIDDEN_SOURCE, 'g'), out = [];
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const text = n.textContent || '', el = n.parentElement;
      if (!text.trim() || !el || el.closest('script,style,noscript,template') || el.getClientRects().length === 0) continue;
      if (getComputedStyle(el).visibility === 'hidden') continue;
      for (const m of text.matchAll(rx)) out.push({token: m[0], text: text.trim().slice(0, 140)});
    }
    return out;
  });
  for (const r of rows) found.set(`${r.token}|${r.text}`, `${r.token} @ ${where}: "${r.text}"`);
}

(async () => {
  const {server} = createServer();
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${server.address().port}/`;
  const get = p => new Promise(r => http.get(base + p, res => { res.resume(); res.on('end', r); }));
  // every optional fixture block on: cash rows, linked position, bearish idea, options to watch, extra rows
  for (const f of ['__fixture/t603?on=1', '__fixture/t612?on=1', '__fixture/t652?on=1', '__fixture/t1220?on=1', '__fixture/extra?on=1', '__fixture/approachdup?on=1']) await get(f);
  const browser = await chromium.launch({headless: true});
  const errors = [];
  try {
    const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
    await ctx.clock.setFixedTime(new Date(T0));
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(`${base}?desk=v2`, {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#desk-v2 .dv-row', {timeout: 30000});
    await page.waitForFunction(() => typeof globalThis.MIA_PLAIN?.plainText === 'function', null, {timeout: 10000});   // the Desk loads the shared plain words
    await scan(page, 'Desk list');
    const rows = await page.locator('#desk-v2 .dv-row').count();
    for (let i = 0; i < rows; i++) {
      const row = page.locator('#desk-v2 .dv-row').nth(i);
      if (!(await row.isVisible())) continue;
      await row.click({timeout: 3000}).catch(() => undefined);
      await page.evaluate(() => document.querySelectorAll('#desk-v2 details').forEach(d => { d.open = true; }));
      await scan(page, `Desk row ${i + 1} case file`);
      await page.keyboard.press('Escape');
    }
    await page.locator('.dv-viewseg button', {hasText: 'Review'}).click({timeout: 20000});
    const navs = await page.locator('.dv-rnav button').count();
    assert.ok(navs > 5, `Review lists its sections (${navs})`);
    for (let i = 0; i < navs; i++) {
      const nav = page.locator('.dv-rnav button').nth(i);
      const id = await nav.getAttribute('data-section');
      await nav.click();
      await page.waitForFunction(sid => {
        const sec = document.querySelector(`.dv-rsec[data-section="${sid}"]`);
        return sec && !/Loading|Reading/.test(sec.textContent || '');
      }, id, {timeout: 8000}).catch(() => undefined);
      await page.evaluate(() => document.querySelectorAll('details').forEach(d => { d.open = true; }));
      await scan(page, `Review › ${id}`);
    }
    await ctx.close();
  } finally { await browser.close(); server.close(); }
  const list = [...found.values()];
  list.forEach(l => console.log(`[FOUND] ${l}`));
  assert.deepEqual(list, [], 'Desk: internal codes on screen');
  assert.deepEqual(errors, [], 'Desk: page errors');
  console.log('desk-plain-words-ui: all assertions passed');
})().catch(e => { console.error(e.message || e); process.exit(1); });
