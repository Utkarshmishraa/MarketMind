// T-1270: the Desk shows the one alert service's own kinds (orchestrator/alerts/kinds.py, T-1187). SIMULATED fixture only
// (desk-fixture.cjs, page clock fixed at 11:30 IST); the monitor answer gets two extra feed rows the way
// orchestrator/alerts/feed.py now lists them (service kind, severity, alert_detail):
//   SIGNAL_INVALIDATED  inbox type IDEA_CANCELLED, kind SIGNAL_INVALIDATED: "idea cancelled: NIFTY broke 24,500 (closed …)"
//   MONITORING_FAILED   no inbox row, subject monitor:desk: "monitoring failed: your open positions could not be read"
// Each shows on the alert line with its own label, the severity tone (t-act for action) and its plain line; the monitoring
// failure also raises an fx banner like WATCH_LOST. Fails on the old Desk: the invalidated idea read "idea cancelled" with
// no level, and the monitoring failure had no tag and no banner. Run (WSL, after 15:45): node tests/e2e/desk-service-alert-kinds-ui.cjs
const assert = require('node:assert/strict');
const {createServer, T0} = require('./desk-fixture.cjs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test');
let browser, base;
const failures = [];
const iso = minAgo => new Date(T0 - minAgo * 60000).toISOString();
const INVALIDATED = {event_id: 'SIM-ev-inv', category: 'OPTION_IDEA', status: 'ALERT_ONLY', event_at: iso(3), title: 'SIMULATED idea',
  symbol: 'NIFTY', segment: 'FNO', event_type: 'IDEA_CANCELLED', idea_id: 'SIM-IDEA-NOT-ON-DESK', position_id: null,
  alert_id: 'SIM-a-inv', alert_key: 'SIM-a-inv', alert_state: 'FIRING', fire_no: 1, reports: 1, acked: false,
  kind: 'SIGNAL_INVALIDATED', severity: 'action', tier: 'info',
  alert_detail: {reason: 'UNDERLYING_INVALIDATION', invalidation: 24500, underlying: 24480.5}};
const MONITORING = {event_id: 'monitor:SIM', category: 'MONITOR', status: 'ALERT_ONLY', event_at: iso(1), title: 'Desk monitoring failed',
  symbol: null, event_type: 'MONITORING_FAILED', position_id: null, idea_id: null,
  alert_id: 'SIM-a-mon', alert_key: 'SIM-a-mon', alert_state: 'FIRING', fire_no: 1, reports: 2, acked: false,
  kind: 'MONITORING_FAILED', severity: 'action', tier: 'info', alert_detail: {causes: ['POSITIONS_UNREADABLE']}};

async function page(width = 1366, height = 768) {
  const ctx = await browser.newContext({viewport: {width, height}, timezoneId: 'Asia/Kolkata'});
  await ctx.clock.setFixedTime(new Date(T0));
  const p = await ctx.newPage();
  await p.route('**/api/orchestrator/monitor?**', async r => {
    const resp = await r.fetch(); const j = await resp.json();
    j.alerts = [...(j.alerts || []), INVALIDATED, MONITORING];
    await r.fulfill({response: resp, json: j});
  });
  await p.goto(`${base}?desk=v2`);
  await openLoose(p);
  await p.waitForSelector('.ui-drawer[data-open="true"] .dv-alertline [data-kind]', {timeout: 15000});
  return {ctx, p};
}
// T-1348 / T-1401: the alerts on no row are one state line over the case card; its click opens their list in the drawer
async function openLoose(p) {
  await p.waitForSelector('[data-testid="loose-alerts"]:not([hidden])', {timeout: 15000});
  await p.waitForSelector('.ui-kpis', {state: 'attached', timeout: 15000});
  if (!(await p.locator('.ui-drawer[data-open="true"] .dv-alertline').count())) await p.locator('[data-testid="loose-alerts"]').click();
}
async function check(label, fn) {
  try { await fn(); console.log(`[PASS] ${label}`); } catch (e) { console.log(`[FAIL] ${label}: ${e.message}`); failures.push(label); }
}
(async () => {
  const f = createServer();
  await new Promise(r => f.server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${f.server.address().port}/`;
  browser = await chromium.launch({headless: true});
  try {
    await check('FUNCTIONAL: signal invalidated has its own label, the action tone and "<underlying> broke <level>"', async () => {
      const {ctx, p} = await page();
      const tag = p.locator('.dv-alertline [data-kind="SIGNAL_INVALIDATED"]');
      assert.equal(await tag.count(), 1);
      assert.equal((await tag.locator('.dv-kindlabel').textContent()).trim(), 'Idea cancelled');
      assert.match(await tag.textContent(), /idea cancelled: NIFTY broke 24,500(\.00)? \(closed 24,480\.5/);
      assert.ok(await tag.evaluate(n => n.classList.contains('t-act') && n.classList.contains('k-signal-invalidated')));
      await ctx.close();
    });
    await check('FUNCTIONAL: monitoring failed has its own label, plain reason and a banner', async () => {
      const {ctx, p} = await page();
      const tag = p.locator('.dv-alertline [data-kind="MONITORING_FAILED"]');
      assert.equal(await tag.count(), 1);
      assert.equal((await tag.locator('.dv-kindlabel').textContent()).trim(), 'Monitoring failed');
      assert.match(await tag.textContent(), /monitoring failed: your open positions could not be read/);
      assert.match(await tag.textContent(), /×2/);   // the service's report count
      assert.ok(await tag.evaluate(n => n.classList.contains('t-act') && n.classList.contains('k-monitoring-failed')));
      await p.waitForSelector('.fx-banner-item', {state: 'attached', timeout: 10000});   // alerts-fx's line (the web shell's Alert box shows it)
      const banners = await p.locator('.fx-banner-item').allTextContents();
      assert.ok(banners.some(t => /MONITORING FAILED: approved trades are not being watched/.test(t)), JSON.stringify(banners));
      await ctx.close();
    });
    await check('UX: the two kinds read apart at a glance (different label, the failure has a dashed edge) and fit at 1366 and 390 px', async () => {
      // T-1401 / T-1394 spec 3.6: on a phone (390) the Desk hides its loose-alerts button; the alert lines are the shell's Alert
      // bottom bar and sheet there, so the phone case asserts the Desk keeps them out of its own page and adds no sideways
      // scroll; the tag geometry is measured at 1366 where the Desk shows them (its drawer)
      {
        const ctx = await browser.newContext({viewport: {width: 390, height: 844}, timezoneId: 'Asia/Kolkata'});
        await ctx.clock.setFixedTime(new Date(T0));
        const p = await ctx.newPage();
        await p.route('**/api/orchestrator/monitor?**', async r => {
          const resp = await r.fetch(); const j = await resp.json();
          j.alerts = [...(j.alerts || []), INVALIDATED, MONITORING];
          await r.fulfill({response: resp, json: j});
        });
        await p.goto(`${base}?desk=v2`);
        await p.waitForSelector('[data-testid="loose-alerts"]', {state: 'attached', timeout: 15000});
        await p.waitForSelector('.ui-kpis', {state: 'attached', timeout: 15000});
        assert.equal(await p.locator('[data-testid="loose-alerts"]').isVisible(), false, '390px: the Desk shows no loose-alerts button on a phone');
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true, '390px: no sideways scroll');
        await ctx.close();
      }
      for (const [w, h] of [[1366, 768]]) {
        const {ctx, p} = await page(w, h);
        // T-1401: the alert line lives in the drawer page() opened; the tags are measured once its 0.2 s slide-in has ended
        // (measured mid-slide they sat right of the window: the gate's "a tag is cut off" at 1366 on cfcd0612)
        await p.waitForFunction(() => { const d = document.querySelector('.ui-drawer[data-open="true"]'); return d && getComputedStyle(d).transform === 'none' && d.getBoundingClientRect().right <= innerWidth + 1; });
        const s = await p.evaluate(() => {
          const inv = document.querySelector('.dv-alertline [data-kind="SIGNAL_INVALIDATED"]');
          const mon = document.querySelector('.dv-alertline [data-kind="MONITORING_FAILED"]');
          const box = n => n.getBoundingClientRect();
          return {invBorder: getComputedStyle(inv).borderStyle, monBorder: getComputedStyle(mon).borderStyle,
            monColor: getComputedStyle(mon).color, invColor: getComputedStyle(inv).color,
            overflow: [inv, mon].some(n => box(n).right > innerWidth + 1 || box(n).width === 0)};
        });
        assert.equal(s.monBorder, 'dashed', JSON.stringify(s));
        assert.notEqual(s.invBorder, 'dashed', JSON.stringify(s));
        assert.equal(s.monColor, s.invColor, 'same severity, same tone token');
        assert.equal(s.overflow, false, `${w}px: a tag is cut off`);
        await ctx.close();
      }
    });
    await check('UX: a monitoring failure the service resolved leaves the Desk (no stale tag)', async () => {
      const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      await ctx.clock.setFixedTime(new Date(T0));
      const p = await ctx.newPage();
      await p.route('**/api/orchestrator/monitor?**', async r => {
        const resp = await r.fetch(); const j = await resp.json();
        j.alerts = [...(j.alerts || []), INVALIDATED];   // the feed lists only open alerts: MONITORING_FAILED resolved
        await r.fulfill({response: resp, json: j});
      });
      await p.goto(`${base}?desk=v2`);
      await openLoose(p);
      await p.waitForSelector('.dv-alertline [data-kind="SIGNAL_INVALIDATED"]', {timeout: 15000});
      assert.equal(await p.locator('[data-kind="MONITORING_FAILED"]').count(), 0);
      await ctx.close();
    });
    await check('T-1335 FUNCTIONAL + UX: "harder to exit" sits on its open position with the read facts, no banner', async () => {
      const ctx = await browser.newContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      await ctx.clock.setFixedTime(new Date(T0));
      const p = await ctx.newPage();
      const WORSE = {event_id: 'SIM-liq', category: 'PERSONAL_TRADE', status: 'ALERT_ONLY', event_at: iso(2), title: 'SIMULATED leg',
        symbol: 'NIFTY', event_type: 'LIQUIDITY_WORSENED', position_id: 'p3', tradingsymbol: 'NIFTY26O1325150CE', idea_id: null,
        alert_id: 'SIM-a-liq', alert_key: 'SIM-a-liq', alert_state: 'FIRING', fire_no: 1, reports: 3, acked: false,
        kind: 'LIQUIDITY_WORSENED', severity: 'action', tier: 'info',
        alert_detail: {read: 'FRESH', age_s: 4, verdict: 'THIN', bid: 9.0, spread_pct: 5.26, volume_lots: 240, oi_lots: 900,
          limits: {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 500}}};
      await p.route('**/api/orchestrator/monitor?**', async r => {
        const resp = await r.fetch(); const j = await resp.json();
        j.alerts = [...(j.alerts || []), WORSE];
        await r.fulfill({response: resp, json: j});
      });
      await p.goto(`${base}?desk=v2`);
      await p.waitForSelector('.dv-row[data-key="pos:p3"]', {timeout: 15000});
      await p.locator('.dv-row[data-key="pos:p3"]').click();
      await p.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'pos:p3');
      // the fact may sit in a card waiting behind "More (n)" (T-1348): read the case's text, shown or not
      await p.waitForFunction(() => /harder to exit: bid 9\.00 · spread 5\.3% \(max 2%\)/.test(document.querySelector('.dv-case').textContent));
      const banners = await p.locator('.fx-banner-item').allTextContents();
      assert.ok(!banners.some(t => /exit:/i.test(t) && /harder/i.test(t)), `no banner for the liquidity watch: ${JSON.stringify(banners)}`);
      await ctx.close();
    });
    // last: its acknowledgement is stored by the fixture server for every later page
    await check('T-1348 audit UX: the loose-alerts chip is amber and pulsing while it holds an unacknowledged ACTION alert; acknowledged, it stops', async () => {
      const {ctx, p} = await page();
      const chip = p.locator('[data-testid="loose-alerts"]');
      const look = () => chip.evaluate(n => ({tone: n.dataset.tone || '', anim: getComputedStyle(n).animationName, color: getComputedStyle(n).color,
        act: getComputedStyle(document.body).getPropertyValue('--dv-act').trim()}));
      const on = await look();
      assert.equal(on.tone, 'action', JSON.stringify(on));
      assert.equal(on.anim, 'dv-pulse', JSON.stringify(on));
      // its Acknowledge button (also Shift+A) acknowledges the ACTION alerts (CRITICAL one by one): the chip stops pulsing
      // (or leaves with its alerts)
      await p.locator('.ui-drawer .dv-looseack').click();
      await p.waitForFunction(() => { const n = document.querySelector('[data-testid="loose-alerts"]'); return n.hidden || n.dataset.tone !== 'action'; }, null, {timeout: 10000});
      if (!(await chip.evaluate(n => n.hidden))) assert.equal((await look()).anim, 'none');
      await ctx.close();
    });
  } finally { await browser.close(); f.server.close(); }
  if (failures.length) { console.error(`FAILED ${failures.length}: ${failures.join('; ')}`); process.exit(1); }
  console.log('desk-service-alert-kinds-ui: all passed');
})().catch(e => { console.error(e); process.exit(1); });
