// T-389.16 browser test of desk v2 (desk-v2.js + desk-model.js + desk-format.js) against SIMULATED fixtures (no Kite, no
// orders, no live data). Serves the real dashboard files plus a fixture API on a spare port; headless Chromium at 1366x768,
// 1920x1080 and 390x844. Checks: the switch (old layout stays the default), five lanes, fixed 52 px rows, layout shift 0
// across 20 polls, hover freeze, no Approve on watch / pick / observed / TEST / BLOCKED / HELD rows, keys (j/k/a/f/t/Esc,
// none while typing), the chart overlay (no instance and no candle request until opened, then ONE instance), the
// critical banner + Show, the phone read-only layout, and the section-12 budgets that are measurable here.
// Run (WSL): node tests/e2e/desk-v2-a-ui.cjs (b, c: the other parts; T-883)   env: PLAYWRIGHT_MODULE, SHOTS. Exit 0 = all passed.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const PW = process.env.PLAYWRIGHT_MODULE || '/opt/marketmind/mia/web/node_modules/@playwright/test';
const SHOTS = process.env.SHOTS || path.join(require('node:os').tmpdir(), 'desk-v2-shots');
const BUDGET = {renderMs: 4, domNodes: 3000};   // section 12: poll diff + patch <= 4 ms for 100 rows; DOM <= 3,000 nodes
const sleep = ms => new Promise(r => setTimeout(r, ms));
let browser = null;
// A context whose page clock is frozen (Date.now / new Date); timers keep running, so polling still works.
async function frozenContext(opts, at = T0) {
  const ctx = await browser.newContext(opts);
  await ctx.clock.setFixedTime(new Date(at));
  return ctx;
}
// The status strip with realistic header widths (SIMULATED index values as the header shows them): rows, clipped pills.
async function stripFits(page) {
  await page.evaluate(() => { const set = (id, t) => { const n = document.getElementById(id); if (n) n.textContent = t; };
    set('nifty-price', '25,184.30'); set('nifty-change', '+103.20'); set('bn-price', '56,512.85'); set('bn-change', '−212.40'); set('pstatus-fyers', ''); const d = document.getElementById('dot-fyers'); if (d) d.className = 'dot dot-green'; window.MIA_DESK_V2.render(true); });
  return page.evaluate(() => {
    const s = document.querySelector('.dv-strip'), kids = [...s.children].filter(n => n.offsetParent !== null);
    const tops = new Set(kids.map(n => Math.round(n.getBoundingClientRect().top + n.getBoundingClientRect().height / 2)));
    const clipped = kids.filter(n => n.scrollWidth > n.clientWidth + 1 && n.classList.contains('dv-pill')).map(n => n.textContent);
    return {rows: tops.size, height: Math.round(s.getBoundingClientRect().height), clipped, used: Math.round(kids.reduce((w, n) => w + n.getBoundingClientRect().width, 0)), widths: kids.map(n => [n.className, Math.round(n.getBoundingClientRect().width), n.scrollWidth])};
  });
}
const {createServer, T0, istAt, iso} = require('./desk-fixture.cjs');
// T-883: the cases of the old single script (~210 s alone, ~310 s under the release gate's load: its critical path),
// verbatim and in their old order, each registered under a name. The parts desk-v2-a-ui.cjs / -b / -c (the gate's
// tests/e2e/*-ui.cjs glob runs them in parallel, each with its own fixture server on its own listen(0) port and its own
// browser) each run a disjoint list of names; tests/ops/test_t883_desk_v2_split_guard.py pins that the union of the parts'
// lists is exactly the pre-split case list, every name once. Each case starts from the fixture's defaults and leaves them.
let server, posts, requests, detailCalls, resetAcks, BASE, fetchFixture;
const errors = [], external = [], measures = {};
const CASES = [];
const C = (name, fn) => CASES.push({name, fn});

C('switch', async () => {
    // 1) one layout (owner 21 Oct cleanup): the Desk opens by default, and ?desk=v1 no longer opens an old layout
    {
      const page = await (await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'})).newPage();
      page.on('pageerror', e => errors.push(`default: ${e}`));
      await page.goto(BASE, {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row', {timeout: 60000});
      assert.equal(await page.locator('#app').isVisible(), false, 'the Desk is the page');
      await page.goto(BASE + '?desk=v1', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row', {timeout: 60000});
      assert.equal(await page.locator('#app').isVisible(), false, '?desk=v1 opens the Desk too');
      assert.equal(await page.locator('#triggered-ideas, tr.mon-row, #dv-try').count(), 0, 'no old-layout panel or switch button');
      assert.equal(await page.evaluate(() => { try { return localStorage.getItem('mia.desk'); } catch { return 'blocked'; } }), null, 'nothing is remembered');
      await page.context().close();
      console.log('[ok] switch');
    }
});
C('framed', async () => {
    // framed (the web page): ?desk=v2 inside a cross-site frame renders the desk (not blank) and fits the frame; before
    // the first /monitor answer the lanes say "Loading…", never "No open trades"
    {
      const page = await (await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'})).newPage();
      page.on('pageerror', e => errors.push(`framed: ${e}`));
      await page.evaluate(() => 0).catch(() => {});
      await fetchFixture('/__fixture/slowmon?on=1');
      const parent = BASE.replace('127.0.0.1', 'localhost');
      await page.goto(`${parent}__frame?src=${encodeURIComponent(BASE)}`, {waitUntil: 'domcontentloaded'});   // 9 Oct: no query, as the web page frames it
      const frame = await (await page.waitForSelector('#f')).contentFrame();
      await frame.waitForSelector('#desk-v2 .dv-lane');
      const early = await frame.locator('.dv-lane[data-lane="active"] .dv-lane-empty').textContent();
      assert.match(early, /Loading/, `before the first poll: ${early}`);
      await frame.waitForSelector('#desk-v2 .dv-row[data-key^="pos:"]', {timeout: 15000});
      const box = await frame.evaluate(() => { const r = document.getElementById('desk-v2').getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), sw: document.documentElement.scrollWidth, ih: innerHeight, rows: document.querySelectorAll('.dv-row').length, framed: document.body.classList.contains('embedded-workspace')}; });
      measures['framed desk'] = box;
      assert.ok(box.framed && box.rows > 10 && box.h > 400 && box.h <= box.ih + 1 && box.sw <= 1201, `framed desk: ${JSON.stringify(box)}`);
      // T-531 D5: in the frame the shell already shows phase/clock, Kite, SHADOW and the refresh time: the desk hides its copies
      // (the Desk / Review, Live / TEST, refresh and ? controls stay). At the 1200 px test frame the remaining pills still take
      // two rows; the duplicates are gone and the strip never takes three.
      const fstrip = await frame.evaluate(() => { const kids = [...document.querySelector('.dv-strip').children].filter(n => n.offsetParent !== null);
        return {rows: new Set(kids.map(n => Math.round(n.getBoundingClientRect().top + n.getBoundingClientRect().height / 2))).size,
          dup: ['.dv-phase', '.dv-kite', '.dv-modepill', '.dv-refreshed', '.dv-tourslot', '.dv-readonly', '.dv-insight']   /* T-1141 */.filter(q => document.querySelector(`.dv-strip > ${q}`)?.offsetParent),
          keep: ['.dv-viewseg', '.dv-help'].filter(q => document.querySelector(`.dv-strip ${q}`)?.offsetParent).length}; });
      measures['framed strip'] = fstrip;
      assert.ok(fstrip.rows <= 2 && !fstrip.dup.length && fstrip.keep === 2, `T-531 D5 framed strip: ${JSON.stringify(fstrip)}`);
      // T-909: framed, the app's top bar holds the ONE sound button: the desk shows no sound control of its own
      const fsound = await frame.evaluate(() => ({ctl: document.querySelectorAll('#fx-ctl, .fx-sound, button.sound-btn, .fx-volume, [aria-label="Alert volume"]').length,
        bar: document.querySelector('.dv-soundbar')?.hidden}));
      assert.deepEqual(fsound, {ctl: 0, bar: true}, `T-909 framed desk: no sound control ${JSON.stringify(fsound)}`);
      // 9 Oct 2026: the AI assistant in the framed case file: opening a row with an MIA idea asks once; the answer carries the AI chip
      // the frozen clock keeps the CRITICAL flash on forever; the assistant waits during it, so move past the flash first
      await page.clock.setFixedTime(new Date(T0 + 120000));
      await frame.locator('.dv-row[data-key^="wait:"]').first().click();
      await frame.locator('#desk-ai .dai-top button', {hasText: 'Show'}).click();   // T-886 step 10: the AI panel is one line until opened
      await frame.waitForSelector('#desk-ai .ai-chip', {timeout: 40000}).catch(async e => { throw new Error(`${e.message} · panel: ${await frame.evaluate(() => [document.getElementById('desk-ai')?.textContent, document.querySelector('#fx-banner')?.className, Boolean(document.querySelector('.alarm-active')), Date.now(), JSON.stringify(window.MIA_DESK_AI.core.state), window.MIA_DESK_AI.core.queue.length])}`); });
      const ai = await frame.evaluate(() => ({text: document.getElementById('desk-ai').textContent, chip: document.querySelector('#desk-ai .ai-chip').title,
        inCase: Boolean(document.querySelector('.dv-case #desk-ai')), inSide: Boolean(document.querySelector('.dv-case .dv-side > #desk-ai')), buttons: [...document.querySelectorAll('#desk-ai button')].map(b => b.textContent)}));
      assert.ok(ai.inCase && ai.inSide && ai.chip === 'AI-written — please verify.' && /SIMULATED rule reason/.test(ai.text), `framed AI: ${JSON.stringify(ai)}`);
      assert.doesNotMatch(ai.buttons.join(' '), /approve|reject|size|order/i);
      assert.equal(requests.filter(r => r.startsWith('/api/orchestrator/desk/ai/explain?idea_id=i-w1')).length, 1, 'asked once for this idea');
      await frame.locator('#desk-ai input').fill('Which risk checks applied?');
      await frame.locator('#desk-ai button[type="submit"]').click();
      await frame.waitForFunction(() => /SIMULATED answer/.test(document.getElementById('desk-ai').textContent));
      // rehearsal 9 Oct: the answer box shows about 8 lines (was ~3 at 118 px) and keeps a FIXED height (CLS 0)
      const out = await frame.evaluate(() => { const o = document.querySelector('#desk-ai .dai-out'); const cs = getComputedStyle(o);
        return {h: o.getBoundingClientRect().height, lh: parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4, fixed: o.style.height === '' && cs.height.endsWith('px')}; });
      assert.ok(out.h >= 7.5 * out.lh && out.h <= 9 * out.lh && out.fixed, `AI answer box: ${JSON.stringify(out)}`);
      // T-531: selecting rows never scrolls the desk box itself (only the page may, in this 640 px frame)
      assert.equal(await frame.evaluate(() => document.getElementById('desk-v2').scrollTop), 0, 'framed: the desk box never scrolls');
      await page.screenshot({path: path.join(SHOTS, 'v2-framed-1366.png')});
      await fetchFixture('/__fixture/slowmon?on=0');
      await page.context().close();
      console.log('[ok] framed');
    }
});
C('T-546', async () => {
    {   // T-546 (BLOCKER, user 9 Oct ~13:10: "the entire section of idea details are getting hidden below half the screen ...
      // watchlist and myTrades and To approve section should be kept on left and right and clicking on any of those should
      // load the data in the center"). Supersedes the T-520 regions (watchlist + alert rail ABOVE the case file, which put the
      // case file at ~y=780 of 908). Three columns at 1200 px and wider: LEFT lanes, CENTRE case file from the top, RIGHT
      // header row + banners + alert lines + watchlist cards (one column). No page scroll; 1180 px and the phone stay stacked.
      await fetchFixture('/__fixture/watchrows?n=7');
      for (const vp of [{width: 1366, height: 768}, {width: 1673, height: 908}, {width: 1920, height: 1080}, {width: 1180, height: 900}, {width: 390, height: 844}]) {
        const tag = `T-546 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`layout ${tag}: ${e}`));
        await page.addInitScript(() => {
          try { localStorage.setItem('mia-dw-collapsed', '0'); } catch { /* preference only */ }
          window.__cls2 = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls2 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row');
        await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7);
        // T-846: on the wide desk the watchlist cards sit under the list; T-1341 (owner 22 Oct ~14:00: "watchlist can stay
        // open instead"): the fold starts OPEN (was folded)
        if (vp.width >= 1200) {
          assert.match(await page.locator('#dv-wcards-toggle').textContent(), /Watchlist \(7\)/);
          assert.equal(await page.locator('#dv-wcards-toggle').getAttribute('aria-expanded'), 'true', `T-1341 ${vp.width}: the watchlist cards start open under the list`);
          await page.waitForFunction(() => document.querySelector('#dv-watchpanel').getBoundingClientRect().height > 0);
        }
        await fetchFixture('/__fixture/flood?on=1');   // an alert line exists (T-846: it sits in the strip above the case file)
        await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'));
        await page.waitForSelector('.dv-alertline:not([hidden])');
        await sleep(600);
        const geo = () => page.evaluate(() => {
          const R = s => { const n = document.querySelector(s); if (!n) return null; const r = n.getBoundingClientRect(); return {l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height)}; };
          const panel = document.querySelector('#dv-watchpanel').getBoundingClientRect();
          const cards = [...document.querySelectorAll('#dv-watchpanel .dw-row')].map(n => n.getBoundingClientRect());
          const parentIs = c => ['.dv-alertline', '.dv-noticeline'].every(s => document.querySelector(s)?.parentNode?.classList.contains(c));
          const right = document.querySelector('.dv-right');
          return {three: document.getElementById('desk-v2').classList.contains('dv-3col'), list: R('.dv-listcol'), strip: R('.dv-strip'), watch: R('#dv-watchpanel'), rail: R('.dv-rail'),
            kase: R('.dv-case'), right: R('.dv-right'), head: R('.dv-case .dv-casehead'), why: R('.dv-case .dv-why'), decbar: R('.dv-case .dv-hdec'), flow: R('.dv-case .dv-flow'),
            ih: innerHeight, iw: innerWidth, ov: document.documentElement.scrollWidth - innerWidth, docH: document.documentElement.scrollHeight,
            cardCols: new Set(cards.map(c => Math.round(c.left))).size, cardH: cards.length ? Math.round(cards[0].height) : 0,
            inRight: ['.dv-rail', '.dv-hdrrow'].every(s => right.contains(document.querySelector(s))),
            alerts: R('.dv-alertbar'), alertsOutside: ['.dv-fxbanners', '.dv-banners'].every(s => document.querySelector('.dv-alertbar').contains(document.querySelector(s))),
            panelInList: document.querySelector('.dv-listcol').contains(document.querySelector('#dv-watchpanel')),
            linesInRail: parentIs('dv-rail'), linesInList: parentIs('dv-listcol'),
            listBelowWatch: document.querySelector('.dv-listcol').getBoundingClientRect().top >= panel.bottom - 1};
        });
        const g = await geo();
        console.log(`[layout ${tag}] ${JSON.stringify({three: g.three, list: g.list, kase: g.kase, right: g.right, watch: g.watch, docH: g.docH, cardCols: g.cardCols, cardH: g.cardH})}`);
        assert.ok(g.ov <= 1, `${tag}: no horizontal scroll (${g.ov}px)`);
        if (vp.width >= 1200) {
          assert.equal(g.three, true, `${tag}: the wide desk layout`);
          // T-846 (owner 16 Oct: one list, details on one side): LEFT = the one list | CENTRE = the strip above the case file;
          // no third column. The list and the strip start just under the top strip; the list and the case run to the bottom.
          assert.ok(g.list.r <= g.kase.l && g.list.r <= g.right.l, `${tag}: list | centre side by side ${JSON.stringify({list: g.list, kase: g.kase, right: g.right})}`);
          assert.ok(Math.abs(g.right.l - g.kase.l) <= 1 && Math.abs(g.right.r - g.kase.r) <= 1 && g.right.b <= g.kase.t, `${tag}: the context strip sits above the case file, same width ${JSON.stringify({right: g.right, kase: g.kase})}`);
          assert.ok(g.kase.r >= g.iw - 16, `${tag}: no third column: the case file runs to the right edge (${g.kase.r} of ${g.iw})`);
          for (const [k, r] of Object.entries({list: g.list, right: g.right})) assert.ok(r.t >= (g.alerts?.b || g.strip.b) && r.t <= (g.alerts?.b || g.strip.b) + 12, `${tag}: ${k} starts just under the strip ${JSON.stringify(r)} strip ${JSON.stringify(g.strip)}`);
          for (const [k, r] of Object.entries({list: g.list, kase: g.kase})) assert.ok(r.b <= g.ih && r.b >= g.ih - 16, `${tag}: ${k} runs to the bottom of the viewport ${JSON.stringify(r)}`);
          assert.ok(g.kase.w > g.list.w * 2, `${tag}: the case file is the wide column (${g.kase.w} vs list ${g.list.w})`);
          assert.ok(g.docH <= g.ih + 2, `${tag}: no page-level vertical scroll (document ${g.docH}, viewport ${g.ih})`);
          assert.ok(g.inRight && g.linesInRail && g.alertsOutside, `${tag}: context and alert summary stay above the case; urgent banners have their full-width row`);
          assert.ok(g.panelInList && g.watch.l >= g.list.l && g.watch.r <= g.list.r && g.cardCols === 1, `${tag}: the watch cards stack in one column under the list (${g.cardCols})`);
          assert.ok(!(await page.locator('.dv-lane[data-lane="approve"] .dv-row', {hasText: /APPROACHING/}).count()), `${tag}: no APPROACHING row in To approve`);
          if (vp.width === 1920) { const sf = await stripFits(page); assert.equal(sf.rows, 1, `1920: strip one row ${JSON.stringify(sf)}`); }
          // a click (or Enter / Space) on a To-approve row, a My-trades row and a watch card loads it into the centre, with
          // the header, "Why am I seeing this" and the decision bar inside the viewport, and no card modal
          const mineKey = await page.evaluate(() => document.querySelector('.dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp)')?.dataset.key);
          assert.ok(mineKey, `${tag}: a My-trades row exists in the fixture`);
          for (const [what, act, wantKey, approve] of [
            ['To-approve row', () => page.locator('.dv-row[data-key="q:25100"]').click(), 'q:25100', true],
            ['My-trades row', () => page.locator(`.dv-row[data-key="${mineKey}"]`).click(), mineKey, false],
            ['watch card', () => page.locator('#dv-watchpanel .dw-row[data-key="wl:i-s2"] .dw-hit').click(), 'dw:wl:i-s2', false],
            ['watch card (Space)', async () => { await page.locator('#dv-watchpanel .dw-row[data-key="wl:i-25100"] .dw-hit').focus(); await page.keyboard.press(' '); }, 'q:25100', true],
            ['My-trades row (Enter)', async () => { await page.locator(`.dv-row[data-key="${mineKey}"]`).focus(); await page.keyboard.press('Enter'); }, mineKey, false]]) {
            await act();
            await page.waitForFunction(k => window.MIA_DESK_V2.state.selected === k && document.querySelector('.dv-case .dv-casehead'), wantKey);
            await sleep(150);
            const c = await geo();
            assert.equal(await page.locator('.dw-modal:not([hidden])').count(), 0, `${tag}: a ${what} opens no card modal (the centre replaces it)`);
            assert.ok(c.head.t >= c.kase.t && c.head.t <= c.kase.t + 2 && c.head.b <= c.ih, `${tag}: ${what}: the case header is at the top of the centre ${JSON.stringify({head: c.head, kase: c.kase})}`);
            if (c.why) assert.ok(c.why.b <= c.ih && c.why.t >= c.kase.t, `${tag}: ${what}: "Why am I seeing this" visible ${JSON.stringify(c.why)}`);
            assert.ok(c.flow.t < c.ih - 60, `${tag}: ${what}: steps start on screen (${c.flow.t})`);
            if (approve) {
              const ap = page.locator('.dv-case .dv-hdec button', {hasText: /^Track this trade$/}), rj = page.locator('.dv-case .dv-hdec button', {hasText: /^Reject/});
              assert.equal(await ap.count(), 1, `${tag}: ${what}: one Approve in the case header (T-611.4)`);
              const [a, r] = [await ap.boundingBox(), await rj.first().boundingBox()];
              assert.ok(a && r && [a, r].every(b => b.y >= c.kase.t && b.y + b.height <= c.ih && b.x >= c.kase.l && b.x + b.width <= c.kase.r), `${tag}: ${what}: Approve / Reject inside the viewport ${JSON.stringify({a, r})}`);
              assert.equal(await page.locator('.dv-step[data-step="decision"] button', {hasText: /^Track this trade$/}).count(), 1, `${tag}: step 5 keeps its Track this trade`);
            }
            if (c.decbar) assert.ok(c.decbar.b <= c.ih, `${tag}: ${what}: the decision bar is inside the viewport`);
            assert.ok(c.docH <= c.ih + 2, `${tag}: ${what}: still no page scroll (${c.docH})`);
            if (what === 'To-approve row' && [1366, 1673].includes(vp.width)) await page.screenshot({path: path.join(SHOTS, `t546-desk-${vp.width}-approve.png`)});
            if (what === 'watch card' && vp.width === 1673) await page.screenshot({path: path.join(SHOTS, 't546-desk-1673-card.png')});
          }
          // the T-525 modal stays reachable from the card's own Charts button
          await page.locator('#dv-watchpanel .dw-row[data-key="wl:i-25100"] .dw-charts').click();
          await page.locator('.dw-modal:not([hidden])').waitFor();
          assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'q:25100', `${tag}: Charts also selects its case`);
          await page.keyboard.press('Escape');
          await page.waitForSelector('.dw-modal', {state: 'hidden'});
          // T-886: URGENT lines use an auto-height full-width alert bar; the case header stays visible.
          // T-524 (T-520 review edge case): THREE stacked URGENT/CRITICAL banners with the watchlist open (7 cards) on the
          // shortest desk screen: the case header and the Approve / Reject bar stay inside the viewport and the page never grows.
          const before = (await geo()).head;
          await page.evaluate(() => { for (let i = 0; i < 3; i += 1) { const b = document.createElement('div'); b.className = 'dv-banner is-crit t546-urgent'; b.textContent = `URGENT ${i + 1} (SIMULATED test banner: stop hit on a SIMULATED position, check your broker app)`; document.getElementById('dv-fxbanners').appendChild(b); } });
          await sleep(100);
          const after = await geo();
          assert.ok(after.head.t >= before.t && after.head.b <= after.ih && after.docH <= after.ih + 2, `${tag}: three URGENT banners remain visible above an on-screen case header without page scroll (${before.t} -> ${after.head.t}, doc ${after.docH})`);
          assert.ok(!(await page.locator('#dv-watchpanel').evaluate(n => n.hidden || n.classList.contains('is-collapsed'))), `${tag}: T-524 the watchlist is open`);
          const ap524 = await page.locator('.dv-case .dv-hdec button', {hasText: /^Track this trade$/}).boundingBox(), rj524 = await page.locator('.dv-case .dv-hdec button', {hasText: /^Reject/}).first().boundingBox();
          assert.ok(ap524 && rj524 && [ap524, rj524].every(b => b.y >= after.kase.t && b.y + b.height <= after.ih), `${tag}: T-524 Approve / Reject visible with three banners ${JSON.stringify({ap524, rj524})}`);
          await page.evaluate(() => document.querySelectorAll('.t546-urgent').forEach(n => n.remove()));
          // CLS 0 across polls (ages, P&L, alert lines and the card order change on every poll)
          await page.mouse.move(vp.width - 5, vp.height - 5);
          await page.evaluate(() => { window.__cls2 = 0; });
          for (let i = 0; i < 10; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
          await sleep(300);
          const cls2 = await page.evaluate(() => window.__cls2);
          assert.ok(cls2 < 0.001, `${tag}: CLS ${cls2} across polls (list + case file)`);
          measures[`${tag} CLS`] = cls2;
          await page.locator('.dv-row[data-key="q:25100"]').click();
          await sleep(150);
          if (vp.width === 1673) await page.screenshot({path: path.join(SHOTS, 'desk-layout-1673-idea.png')});
        } else {
          assert.equal(g.three, false, `${tag}: stacked layout below 1200 px`);
          assert.ok(g.linesInList, `${tag}: alert lines stay in the list column`);
          assert.ok(g.listBelowWatch, `${tag}: watchlist above the lanes (the stacked order)`);
        }
        if (vp.width !== 1180) await page.screenshot({path: path.join(SHOTS, `desk-layout-${vp.width}.png`), fullPage: vp.width <= 700});
        await fetchFixture('/__fixture/flood?on=0');
        await ctx.close();
      }
      await fetchFixture('/__fixture/watchrows?n=0');
      console.log('[ok] T-546 / T-846 one list + wide case file (supersedes T-520 regions and the T-606 right column)');
    }
});
C('T-611', async () => {
    {   // T-611 -> T-886 step 9 (owner 16 Oct: "details visible without reading long text"; spec docs/reviews/2026-10/
      // desk-ui-reramp-spec-2026-10-16.md 2.1-2.5, 5): the case file is a fixed ticket and a facts grid. At 1366x768, 1536x730 and
      // 1673x908: the ticket (with Approve / Reject on an idea) is on screen without scrolling; one fact card per step that applies,
      // every line of it inline; 2 card columns under 1100 px of case width, 3 from 1100 px; keys 2 / 3 bring their card into view
      // and flash it without moving the ticket, Esc clears it; one POST per ticket Approve click (it clicks step 5's own button,
      // T-520); CLS 0. Replaces the T-611.2 box / detail-row assertions (the boxes and the detail row no longer exist on the desk).
      for (const vp of [{width: 1366, height: 768}, {width: 1536, height: 730}, {width: 1673, height: 908}]) {
        const tag = `T-611 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => { window.__cls3 = 0; try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls3 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ } });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key^="pos:"]');
        for (const key of ['q:25100', 'pos:p3', 'wait:w1']) {
          await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
          await page.waitForFunction(k => window.MIA_DESK_V2.state.selected === k && document.querySelector('.dv-case .dv-ticket') && document.querySelector('.dv-case .dv-facts'), key);
          await sleep(200);
          const m = await page.evaluate(() => {
            const R = n => { const r = n.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };
            const kase = R(document.querySelector('.dv-case')), head = R(document.querySelector('.dv-case .dv-casehead')), ticket = R(document.querySelector('.dv-case .dv-ticket'));
            const row = window.MIA_DESK_V2.model().byKey.get(window.MIA_DESK_V2.state.selected);
            const steps = window.MIA_DESK_MODEL.caseSteps(row, window.MIA_DESK_V2.api.src(), {now: Date.now()});
            return {kase, head, ticket, ih: innerHeight, cards: [...document.querySelectorAll('.dv-case .dv-factcard')].map(n => n.dataset.step),
              want: steps.filter(s => !s.na && (s.lines.length || s.actions.length)).map(s => s.id),
              // T-891 (b): an Idea level the ticket shows large (SL / T1 / T2) is named on the ticket's levels row instead of the card
              missing: steps.filter(s => !s.na).flatMap(s => s.lines.filter(l => !document.querySelector(`.dv-factcard[data-step="${s.id}"] [data-key="${CSS.escape(l.k)}"]`) && !(s.id === 'idea' && (document.querySelector('.dv-ticket .dv-levels')?.dataset.keys || '').split('|').includes(l.k))).map(l => `${s.id}:${l.k}`)),
              cols: Number(document.querySelector('.dv-case .dv-fcols')?.dataset.cols), caseW: kase.w,
              factsTop: R(document.querySelector('.dv-case .dv-facts')).t,
              dec: [...document.querySelectorAll('.dv-case .dv-hdec button')].map(b => ({label: b.textContent, ...R(b)})),
              small: [...document.querySelectorAll('.dv-case .dv-factcard *, .dv-case .dv-ticket *')].filter(n => n.offsetParent && n.childNodes.length && [...n.childNodes].some(c => c.nodeType === 3 && c.textContent.trim()) && parseFloat(getComputedStyle(n).fontSize) < 12).map(n => `${n.className}:${getComputedStyle(n).fontSize}`)};
          });
          assert.deepEqual(m.cards, m.want, `${tag} ${key}: one fact card per step that applies`);
          assert.deepEqual(m.missing, [], `${tag} ${key}: every line of every step is a label in its card`);
          assert.ok(m.ticket.t >= m.kase.t - 1 && m.ticket.b <= m.ih && m.ticket.r <= m.kase.r + 0.5, `${tag} ${key}: the ticket is on screen without scrolling ${JSON.stringify(m.ticket)}`);
          assert.ok(m.factsTop < m.ih - 60, `${tag} ${key}: the facts start on screen (${m.factsTop})`);
          // T-891 (a): the packer picks 2 or 3 columns (3 allowed from 900 px of case width), whichever leaves less empty space
          assert.ok(m.cols >= 2 && m.cols <= (m.caseW >= 900 ? 3 : 2), `${tag} ${key}: ${m.cols} card columns at a ${Math.round(m.caseW)} px case column`);
          assert.deepEqual(m.small, [], `${tag} ${key}: T-622 no case-file text below 12 px`);
          if (key === 'q:25100') {
            assert.deepEqual(m.dec.map(d => d.label), ['Track this trade', 'Reject'], `${tag}: Approve / Reject in the ticket`);
            assert.ok(m.dec.every(d => d.b <= m.head.b && d.t >= m.kase.t && d.r <= m.kase.r), `${tag}: the decision buttons sit inside the ticket header ${JSON.stringify(m.dec)}`);
            assert.ok(m.head.h <= 92, `${tag}: header ${Math.round(m.head.h)} px (three short lines at most)`);
          } else assert.equal(m.dec.length, 0, `${tag} ${key}: no decision buttons on a ${key} row`);
          if (vp.width === 1366) assert.ok(m.caseW >= 900, `${tag}: T-846 the case file takes the old right column's width (${Math.round(m.caseW)} px)`);
          if ([1366, 1673].includes(vp.width) && key !== 'wait:w1') await page.screenshot({path: path.join(SHOTS, `t611-${vp.width}-${key.replace(/[^a-z0-9]/gi, '_')}.png`)});
        }
        // T-622 on a fresh page (no gesture yet, so the one sound button says "Enable sound"): it sits inside the sound row and the
        // right column, none overlaps the bias chip, the row never scrolls or clips; no desk text below 12 px
        const snd = await page.evaluate(() => {
          const right = document.querySelector('.dv-strip').getBoundingClientRect(), sb = document.querySelector('.dv-soundbar'), sr = sb.getBoundingClientRect();   // T-854: the sound group lives in the top strip
          const chip = document.querySelector('.dv-hdrrow .dw-slot').getBoundingClientRect();
          const ctl = [...sb.querySelectorAll('#fx-ctl > *')].filter(n => n.offsetParent !== null && getComputedStyle(n).display !== 'none').map(n => [n.className, n.getBoundingClientRect()]);
          return {enable: Boolean(sb.querySelector('#fx-ctl[data-sound="blocked"]')), bad: ctl.filter(([, r]) => r.right > sr.right + 0.5 || r.bottom > sr.bottom + 0.5 || r.right > right.right + 0.5 || (r.top < chip.bottom - 1 && r.bottom > chip.top + 1 && r.left < chip.right - 1 && r.right > chip.left + 1)).map(([c]) => c),
            cut: sb.scrollWidth > sb.clientWidth + 1 || sb.scrollHeight > sb.clientHeight + 1,
            small: [...document.querySelectorAll('#desk-v2 *')].filter(n => n.offsetParent && [...n.childNodes].some(c => c.nodeType === 3 && c.textContent.trim()) && parseFloat(getComputedStyle(n).fontSize) < 12).map(n => `${n.tagName}.${n.className}:${getComputedStyle(n).fontSize}`).slice(0, 8)};
        });
        assert.deepEqual({bad: snd.bad, cut: snd.cut}, {bad: [], cut: false}, `${tag}: T-622 sound controls fit (Enable sound shown: ${snd.enable}) ${JSON.stringify(snd)}`);
        measures[`${tag} T-622 text < 12 px`] = snd.small;
        // key 2 brings the Idea card into view and flashes it; the ticket never moves; the card carries every line
        await page.evaluate(() => window.MIA_DESK_V2.select('q:25100'));
        await page.waitForSelector('.dv-case .dv-factcard[data-step="idea"]');
        const t0 = (await page.locator('.dv-ticket').boundingBox()).y;
        await page.mouse.click(5, vp.height - 5);   // focus out of the case file onto the page
        await page.keyboard.press('2');
        await page.waitForSelector('.dv-factcard.is-flash[data-step="idea"]');
        assert.equal((await page.locator('.dv-ticket').boundingBox()).y, t0, `${tag}: key 2 never moves the ticket`);
        assert.equal(await page.locator('.dv-boxdetail, .dv-box').count(), 0, `${tag}: no step box and no detail row on the desk`);
        // T-882: no 1R, so the level line is checked up to its rupees per lot (the R wording is a reported code issue)
        // T-891 (b): the stop and its rupees per lot are the ticket's STOP cell; the Idea card keeps side, entry mechanics, horizon
        assert.match(await page.locator('.dv-ticket [data-field="stop"]').innerText(), /80\.00\s+−₹1,300\/lot/, `${tag}: the ticket shows the stop with its loss per lot`);
        assert.match(await page.locator('.dv-factcard[data-step="idea"]').innerText(), /stop-limit · limit a little above[\s\S]*OPTION · may carry/, `${tag}: the Idea card shows what the ticket lacks`);
        assert.doesNotMatch(await page.locator('.dv-factcard[data-step="idea"]').innerText(), /80\.00|130\.00/, `${tag}: the Idea card does not repeat the ticket's levels`);
        await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'));
        await sleep(400);
        await page.evaluate(() => window.MIA_DESK_V2.render(true));
        assert.equal(await page.locator('.dv-factcard[data-step="idea"]').count(), 1, `${tag}: the Idea card survives a poll rebuild`);
        await page.keyboard.press('3');
        await page.waitForSelector('.dv-factcard.is-flash[data-step="evidence"]');
        assert.equal(await page.locator('.dv-factcard.is-flash').count(), 1, `${tag}: one card flashed at a time`);
        await page.keyboard.press('Escape');
        await page.waitForSelector('.dv-factcard.is-flash', {state: 'detached'});
        // the ticket Approve clicks step 5's own button: one POST per click (T-520 in-flight guard)
        if (vp.width === 1366) {
          const n0 = posts.filter(p => /\/inbox\/25100\/approve$/.test(p.path)).length;
          await page.locator('.dv-case .dv-hdec button', {hasText: /^Track this trade$/}).click();
          await sleep(400);
          assert.equal(posts.filter(p => /\/inbox\/25100\/approve$/.test(p.path)).length - n0, 1, `${tag}: one decision POST per header click`);
          assert.match(await page.locator('.dv-case .dv-hdec .dv-state').textContent(), /recorded only, nothing is ordered/, `${tag}: the result shows next to the header buttons`);
        }
        // CLS 0 with polls while a card is flashed
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p3'));
        await page.keyboard.press('6');
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await page.evaluate(() => { window.__cls3 = 0; });
        for (let i = 0; i < 10; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
        await sleep(300);
        const cls3 = await page.evaluate(() => window.__cls3);
        assert.ok(cls3 < 0.001, `${tag}: CLS ${cls3} across polls with a card flashed`);
        measures[`${tag} CLS`] = cls3;
        if ([1366, 1673].includes(vp.width)) await page.screenshot({path: path.join(SHOTS, `t611-${vp.width}-pos-open6.png`)});
        await page.keyboard.press('Escape');
        await ctx.close();
      }
      console.log('[ok] T-611 / T-886 case file as ticket + facts grid (1366, 1536, 1673)');
    }
});
C('T-603', async () => {
    {   // T-603 (user 9 Oct ~18:40 "options buying ideas and equity buying ideas are getting mixed up"; ~18:50 a third tab
      // for option selling): desk tabs from a registry. Option buying (default) lists only option rows, Equity only cash
      // rows, Option selling only short options; every tab badge counts that tab; switching keeps each tab's selection
      // and list scroll (remembered per browser, and the page renders without storage); alerts show on every tab; the
      // watch cards follow the tab with honest units; [ / ] switch tabs; the T-546 three columns hold; CLS 0.
      await fetchFixture('/__fixture/t603?on=1');
      await fetchFixture('/__fixture/watchrows?n=7');
      await fetchFixture('/__fixture/flood?on=1');
      const SHOT603 = process.env.SHOTS_T603 || SHOTS;
      fs.mkdirSync(SHOT603, {recursive: true});
      for (const vp of [{width: 1366, height: 768}, {width: 1673, height: 908}]) {
        const tag = `T-603 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => {
          try { localStorage.setItem('mia-dw-collapsed', '0'); localStorage.setItem('mia-desk-wcards-open', '1'); } catch { /* preference only */ }
          window.__cls3 = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls3 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
        await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7);
        await sleep(400);
        const tabNow = () => page.evaluate(() => document.querySelector('.dv-dtab[aria-selected="true"]')?.dataset.tab);
        assert.equal(await tabNow(), 'optbuy', `${tag}: Option buying is the default tab`);
        assert.deepEqual(await page.locator('.dv-dtab').evaluateAll(ns => ns.map(n => n.querySelector('.dv-dlabel').textContent)), ['Opt buy', 'Opt sell', 'Equity', 'Other', 'All types']);
        assert.equal(await page.locator('.dv-chip[data-filter="all"] span').nth(1).textContent(), 'All rows', `${tag}: row filter is distinct from instrument tabs`);
        assert.deepEqual(await page.locator('.dv-stagebtn .dv-stagel').evaluateAll(ns => ns.map(n => n.textContent)),
          ['Watch', 'Trig', 'Appr', 'Wait', 'Open', 'End'], `${tag}: compact stage names fit the strip`);
        // 15 Oct live: 1px padding ran labels and counts together ("Watch0Trigger0") and a fixed tab height let two-line
        // labels overlap the "Other / All types" row. Each stage button keeps a readable gap; the rows never overlap.
        await page.locator('.dv-tabmenu > summary').click();
        const layout = await page.evaluate(() => {
          const btns = [...document.querySelectorAll('.dv-stagebtn')];
          const gaps = btns.map(b => { const l = b.querySelector('.dv-stagel'), n = b.querySelector('.dv-stagen');
            return l && n ? n.getBoundingClientRect().left - l.getBoundingClientRect().right : 99; });
          // clear space between one button's count and the next button's label (the "Watch0Trigger0" defect)
          const between = btns.slice(1).map((b, i) => b.querySelector('.dv-stagel').getBoundingClientRect().left - btns[i].querySelector('.dv-stagen').getBoundingClientRect().right);
          const strip = document.querySelector('.dv-stagestrip'), used = btns.reduce((s, b) => s + b.getBoundingClientRect().width, 0);
          const main = [...document.querySelectorAll('.dv-desktabs > .dv-dtab')].map(n => n.getBoundingClientRect().bottom);
          const small = document.querySelector('.dv-dtabs-small').getBoundingClientRect().top;
          return {minGap: Math.min(...gaps), minBetween: Math.min(...between), stripW: strip.clientWidth, fill: used / strip.clientWidth, overlap: Math.max(...main) - small};
        });
        // the six names and counts need ~374 px: a 380 px strip (1366x768) keeps 1 px spacing; >= 420 px gets 2/3 px, >= 480 px 4/6 px
        assert.ok(layout.minGap >= (layout.stripW >= 480 ? 4 : layout.stripW >= 420 ? 2 : 1) && layout.minBetween >= (layout.stripW >= 480 ? 12 : layout.stripW >= 420 ? 6 : 2), `${tag}: stage labels and counts are separated (${JSON.stringify(layout)})`);
        assert.ok(layout.fill >= 0.99, `${tag}: the stage buttons share the strip's width, never bunched at the left (${JSON.stringify(layout)})`);
        await page.locator('.dv-tabmenu > summary').click();
        assert.ok(layout.overlap <= 0, `${tag}: instrument tabs never overlap the Other / All types row (${JSON.stringify(layout)})`);
        assert.match(await page.locator('.dv-dtab[data-tab="all"]').getAttribute('title'), /Every instrument type and every row/, `${tag}: All types tab scope is explicit`);
        assert.equal(await page.locator('#desk-v2 .dv-seg button', {hasText: /^(F&O|Stocks)$/}).count(), 0, `${tag}: the F&O / Stocks chips are replaced by the tabs`);
        const listed = () => page.evaluate(() => [...document.querySelectorAll('.dv-lane .dv-row:not(.dv-closedgrp):not(.is-gone)')].map(n => [n.dataset.key, window.MIA_DESK_V2.model().byKey.get(n.dataset.key)?.tab]));
        const cards = () => page.locator('#dv-watchpanel .dw-row').evaluateAll(ns => ns.map(n => n.dataset.key));
        // Option buying: option rows only (positions, waiting, option ideas, index plan / watch, observed)
        const opt = await listed();
        assert.ok(opt.length > 10 && opt.every(([, t]) => t === 'optbuy'), `${tag}: Option buying lists only option rows ${JSON.stringify(opt.filter(([, t]) => t !== 'optbuy'))}`);
        assert.ok(!opt.some(([k]) => /^(q:S\d|pos:pINFY|pos:pSHORT|pick:)/.test(k)), `${tag}: no cash or short-option row on Option buying`);
        assert.ok((await cards()).every(k => k !== 'wl:simtcs') && (await cards()).length === 7, `${tag}: option watch cards only`);
        // badges: each tab's count equals its rows that need you (To approve + open alerts) and is shown on the tab
        const badges = () => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.dv-dtab')].map(n => [n.dataset.tab, n.querySelector('.dv-dbadge').textContent])));
        const want = await page.evaluate(() => Object.fromEntries(Object.entries(window.MIA_DESK_V2.model().tabs).map(([k, v]) => [k, String(v.count)])));
        const got = await badges();
        assert.deepEqual(got, want, `${tag}: badges = model counts`);
        assert.equal(got.equity, '2', `${tag}: Equity badge counts its two stock ideas`);
        assert.equal(got.optsell, '0', `${tag}: no option-selling idea or alert`);
        assert.equal(Number(got.all), Number(got.optbuy) + Number(got.optsell) + Number(got.equity) + Number(got.other), `${tag}: All = the sum`);
        // Stage counts are jumps to the matching lane; they do not reclassify watched paper ideas as trades.
        const activeStage = page.locator('.dv-stagebtn[data-stage="active"]');
        assert.match(await activeStage.getAttribute('aria-label'), /Jump to the left-hand My trades lane/);
        await activeStage.click();
        const activeVisible = await page.locator('.dv-list').evaluate(list => {
          const box = list.getBoundingClientRect(), lane = document.querySelector('.dv-lane[data-lane="active"]').getBoundingClientRect();
          return lane.top >= box.top - 1 && lane.top < box.bottom;
        });
        assert.equal(activeVisible, true, `${tag}: Open trades count jumps into the left-hand My trades lane`);
        // alerts on this tab
        assert.equal(await page.locator('.dv-banner.is-crit').count() > 0 && await page.locator('.dv-alertline:not([hidden])').count(), 1, `${tag}: CRITICAL banner + alert line on Option buying`);
        // selection + scroll of Option buying (T-612: the Active positions are in the left list again, so the list scroll is
        // the one kept per tab here)
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        await page.evaluate(() => { document.querySelector('.dv-list').scrollTop = 180; });
        await sleep(400);
        const optScroll = await page.evaluate(() => document.querySelector('.dv-list').scrollTop);
        assert.ok(optScroll > 100, `${tag}: the Option buying list scrolls (${optScroll})`);
        await page.screenshot({path: path.join(SHOT603, `t603-options-${vp.width}.png`)});
        // Equity: cash rows only (BUY and SELL ideas, the NSE position, the stock picks), the stock watch card with its price
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        await page.waitForFunction(() => document.querySelector('.dv-dtab[aria-selected="true"]')?.dataset.tab === 'equity');
        const eq = await listed();
        assert.ok(eq.length && eq.every(([, t]) => t === 'equity'), `${tag}: Equity lists only cash rows ${JSON.stringify(eq)}`);
        for (const k of ['q:S1', 'q:S2', 'pos:pINFY', 'pick:1']) assert.ok(eq.some(([x]) => x === k), `${tag}: Equity shows ${k}`);
        assert.deepEqual(await page.locator('.dv-lane[data-lane="approve"] .dv-row').evaluateAll(ns => ns.map(n => n.dataset.key).sort()), ['q:S1', 'q:S2'], `${tag}: Equity To approve`);
        assert.deepEqual(await cards(), ['wl:simtcs'], `${tag}: Equity watch cards`);
        const card = await page.locator('#dv-watchpanel .dw-row[data-key="wl:simtcs"]').textContent();
        assert.match(card, /SIMTCS stock price ₹4,012\.50/); assert.match(card, /Levels · price ₹/); assert.doesNotMatch(card, /premium ₹/, `${tag}: a cash card shows no premium`);
        assert.equal(await page.locator('.dv-banner.is-crit').count() > 0 && await page.locator('.dv-alertline:not([hidden])').count(), 1, `${tag}: CRITICAL banner + alert line on Equity too`);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected === 'pos:p0'), false, `${tag}: the Option buying selection is not carried to Equity`);
        // T-871 (owner 16 Oct: equity = which stock to BUY, with stop, target and horizon): the tab offers no SELL and a
        // Flash idea reads SHORT TERM (0-10 sessions), never intraday (old label: 'FLASH (intraday)')
        await page.locator('.dv-row[data-key="q:S1"]').click();
        await page.waitForFunction(() => /SIMS1/.test(document.querySelector('.dv-case .dv-casehead')?.textContent || ''));
        const s1case = await page.locator('.dv-case').textContent();
        assert.match(s1case, /SHORT TERM \(0-10 sessions\)/, `${tag}: T-871 a Flash stock idea shows its horizon`);
        assert.doesNotMatch(s1case, /FLASH \(intraday\)/, `${tag}: T-871 Flash is never labelled intraday`);
        await page.locator('.dv-row[data-key="q:S2"]').click();
        await page.waitForSelector('.dv-case .dv-casehead');
        await sleep(200);
        await page.screenshot({path: path.join(SHOT603, `t603-equity-${vp.width}.png`)});
        // My trades: the tab's instruments, "show all" for every open trade
        assert.deepEqual(await page.locator('.dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp)').evaluateAll(ns => ns.map(n => n.dataset.key)), ['pos:pINFY']);
        await page.locator('.dv-mineall').click();
        assert.ok(await page.locator('.dv-lane[data-lane="active"] .dv-row[data-key="pos:p0"]').count(), `${tag}: "show all" lists the option trades too`);
        await page.locator('.dv-mineall').click();
        // back to Option buying: its selection and scroll are where they were
        await page.locator('.dv-dtab[data-tab="optbuy"]').click();
        await sleep(200);
        const back = await page.evaluate(() => ({sel: window.MIA_DESK_V2.state.selected, top: document.querySelector('.dv-list').scrollTop}));
        assert.equal(back.sel, 'pos:p0', `${tag}: Option buying selection kept`);
        assert.ok(Math.abs(back.top - optScroll) <= 2, `${tag}: Option buying scroll kept (${back.top} vs ${optScroll})`);
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'q:S2', `${tag}: Equity selection kept`);
        // Option selling: the short option position only; the honest empty state for ideas
        await page.locator('.dv-dtab[data-tab="optsell"]').click();
        assert.deepEqual((await listed()).map(([k]) => k), ['pos:pSHORT'], `${tag}: Option selling lists the short option only`);
        assert.match(await page.locator('.dv-lane[data-lane="approve"] .dv-lane-empty').textContent(), /^No option-selling ideas yet/);
        if (vp.width === 1673) await page.screenshot({path: path.join(SHOT603, `t603-option-selling-${vp.width}.png`)});
        // keyboard: ] / [ switch tabs; j still moves the selection
        await page.locator('.dv-list').focus();
        await page.keyboard.press(']');
        assert.equal(await tabNow(), 'equity', `${tag}: ] goes to the next tab`);
        await page.keyboard.press('['); await page.keyboard.press('[');
        assert.equal(await tabNow(), 'optbuy', `${tag}: [ goes back`);
        await page.locator('.dv-list').focus();
        await page.keyboard.press('j');
        assert.notEqual(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p0', `${tag}: j still moves the selection`);
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        // a banner Show for a row of another tab moves the desk to that tab (simulated: select a cash row from Option buying)
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:pINFY', {scroll: true}));
        assert.equal(await tabNow(), 'equity', `${tag}: selecting a row of another tab switches to it`);
        await page.locator('.dv-dtab[data-tab="optbuy"]').click();
        // a NEW item on the hidden Equity tab: its badge goes up and pulses once
        const pulses0 = await page.evaluate(() => window.MIA_DESK_V2.stats.tabPulses || 0);
        await fetchFixture('/__fixture/t603?on=1&more=1');
        await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'));
        await page.waitForFunction(() => document.querySelector('.dv-dtab[data-tab="equity"] .dv-dbadge').textContent === '3');
        assert.equal(await page.evaluate(() => (window.MIA_DESK_V2.stats.tabPulses || 0)), pulses0 + 1, `${tag}: one pulse for the new hidden-tab item`);
        assert.equal(await page.evaluate(() => document.querySelector('.dv-dtab[data-tab="equity"]').classList.contains('is-pulse')), true, `${tag}: the Equity tab pulses`);
        assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.dv-dtab[data-tab="equity"] .dv-dbadge')).animationIterationCount), '1', `${tag}: once`);
        await fetchFixture('/__fixture/t603?on=1');
        // T-546 three columns still hold with the tab row (columns start under the strip, no page scroll)
        const g = await page.evaluate(() => { const R = s => document.querySelector(s).getBoundingClientRect(); return {strip: R('.dv-alertbar').bottom || R('.dv-strip').bottom, list: R('.dv-listcol').top, kase: R('.dv-case').top, right: R('.dv-right').top, tabs: R('.dv-desktabs'), docH: document.documentElement.scrollHeight, ih: innerHeight, ov: document.documentElement.scrollWidth - innerWidth}; });
        assert.ok([g.list, g.right].every(t => t >= g.strip && t <= g.strip + 12) && g.kase > g.right && g.docH <= g.ih + 2 && g.ov <= 1, `${tag}: T-886 list + context below the full-width alert bar, case below context ${JSON.stringify(g)}`);
        // T-785 (owner 15 Oct 09:14): the old fixed 62 px block made two-line tab labels overlap the Other / All row; the
        // first row now grows with its labels. Still bounded (one extra label line at most) and never overlapping (T-785
        // checks below); the three columns and the no-page-scroll rule above still hold with the taller block.
        assert.equal(g.tabs.height, 32, `${tag}: T-886 three main tabs and the overflow menu fit one 32px row`);
        const fonts = await page.locator('.dv-dtab .dv-dlabel, .dv-dtab .dv-dbadge').evaluateAll(ns => Math.min(...ns.map(n => parseFloat(getComputedStyle(n).fontSize))));
        assert.ok(fonts >= 12, `${tag}: tab fonts >= 12 px (T-509) (${fonts})`);
        const clip = await page.locator('.dv-dtab .dv-dlabel').evaluateAll(ns => ns.filter(n => n.scrollHeight > n.clientHeight + 1 || n.scrollWidth > n.clientWidth + 1).map(n => n.textContent));
        assert.deepEqual(clip, [], `${tag}: no tab label is cut`);
        // CLS 0 across polls on each tab (badges, ages and P&L change every poll)
        for (const t of ['optbuy', 'equity']) {
          if (['other', 'all'].includes(t) && !(await page.locator('.dv-tabmenu').getAttribute('open'))) await page.locator('.dv-tabmenu > summary').click();
          await page.locator(`.dv-dtab[data-tab="${t}"]`).click();
          await page.mouse.move(vp.width - 5, vp.height - 5);
          await sleep(200);
          await page.evaluate(() => { window.__cls3 = 0; });
          for (let i = 0; i < 8; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
          await sleep(300);
          const c = await page.evaluate(() => window.__cls3);
          measures[`${tag} CLS ${t}`] = c;
          assert.ok(c < 0.001, `${tag}: CLS ${c} across polls on ${t}`);
        }
        // remembered per browser: a reload opens the last tab with its selection
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        await page.locator('.dv-row[data-key="q:S1"]').click();
        await page.mouse.move(vp.width - 5, vp.height - 5);   // the hover freeze holds new rows while the pointer is over the list
        await page.reload({waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:S1"]', {timeout: 15000}).catch(async e => { throw new Error(`${e.message} errs=${JSON.stringify(errors.slice(-3))} state=${await page.evaluate(() => JSON.stringify({tab: window.MIA_DESK_V2?.state.tab, sel: window.MIA_DESK_V2?.state.selected, ls: (() => { try { return localStorage.getItem('mia-dv-tabs'); } catch { return 'x'; } })(), rows: [...document.querySelectorAll(".dv-row")].map(n => n.dataset.key).slice(0, 30), mon: Boolean(window.MIA_DESK_V2?.api.data().monitor), empt: [...document.querySelectorAll(".dv-lane-empty")].map(n => n.textContent), hasV2: Boolean(document.getElementById("desk-v2")), poll: window.MIA_DESK_POLL?.stats?.()}))} reqs=${JSON.stringify(requests.slice(-8))}`); });
        await sleep(300);
        assert.equal(await tabNow(), 'equity', `${tag}: the tab is remembered`);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'q:S1', `${tag}: its selection is remembered`);
        await ctx.close();
      }
      {   // without storage (blocked site data): the desk still renders, on the default tab, and switching works
        const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`T-603 no storage: ${e}`));
        await page.addInitScript(() => { const boom = () => { throw new Error('SIMULATED: storage blocked'); }; Storage.prototype.getItem = boom; Storage.prototype.setItem = boom; });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
        assert.equal(await page.evaluate(() => document.querySelector('.dv-dtab[aria-selected="true"]').dataset.tab), 'optbuy');
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        await page.waitForSelector('.dv-row[data-key="q:S1"]');
        await ctx.close();
      }
      await fetchFixture('/__fixture/t603?on=0');
      await fetchFixture('/__fixture/watchrows?n=0');
      await fetchFixture('/__fixture/flood?on=0');
      console.log('[ok] T-603 desk tabs (Option buying / Option selling / Equity / Other / All types)');
    }
});
C('T-612', async () => {
    {   // T-612 (user 9 Oct ~20:05, Q1-Q8; supersedes the T-606 columns): the desk = ideas and alerts at every stage. On every
      // desk tab at 1366x768, 1536x730 and 1673x908: the LEFT column = the stage strip, then To approve, Approved · waiting,
      // Active (open positions: the idea-linked one and the personal ones, tracked with their alerts) and Ended today (a fold,
      // collapsed by default, ideas in the time order they first fired, label + time + reason, paper results); the RIGHT column
      // = context / sound, banners, alert lines, Watching, the watchlist cards. No closed trade, no closed fold, no P&L pill
      // or P&L figure anywhere on the desk. The stage strip counts = the lanes; a click goes to the lane. j / k walk the left
      // lanes then the right column. CLS 0.
      await fetchFixture('/__fixture/t603?on=1');
      await fetchFixture('/__fixture/t612?on=1');
      await fetchFixture('/__fixture/watchrows?n=7');
      await fetchFixture('/__fixture/flood?on=1');
      const SHOT612 = process.env.SHOTS_T612 || SHOTS;
      fs.mkdirSync(SHOT612, {recursive: true});
      for (const vp of [{width: 1366, height: 768}, {width: 1536, height: 730}, {width: 1673, height: 908}]) {
        const tag = `T-612 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => {
          try { localStorage.setItem('mia-dw-collapsed', '0'); localStorage.setItem('mia-desk-wcards-open', '1'); } catch { /* preference only */ }
          window.__cls7 = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls7 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
        await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7);
        await sleep(400);
        const where = () => page.evaluate(() => {
          const R = n => { if (!n || n.offsetParent === null) return null; const r = n.getBoundingClientRect(); return {t: Math.round(r.top), b: Math.round(r.bottom), l: Math.round(r.left), r: Math.round(r.right), h: Math.round(r.height)}; };
          const lanesIn = s => [...document.querySelectorAll(`${s} .dv-lane`)].map(n => n.dataset.lane);
          const strip = document.querySelector('.dv-stagestrip');
          return {left: lanesIn('.dv-listcol'), right: lanesIn('.dv-right'), stripFirst: strip && strip.closest('.dv-listtools')?.previousElementSibling?.classList.contains('dv-desktabs') && strip.closest('.dv-listcol') !== null,
            stage: R(strip), stageCut: [...[...strip.querySelectorAll('.dv-stagebtn')].filter(b => b.scrollWidth > b.clientWidth + 1).map(b => b.dataset.stage), ...(strip.scrollWidth > strip.clientWidth + 1 ? [`strip ${strip.scrollWidth}/${strip.clientWidth}`] : [])],
            stageTops: new Set([...strip.querySelectorAll('.dv-stagebtn')].map(b => Math.round(b.getBoundingClientRect().top))).size,
            counts: Object.fromEntries([...strip.querySelectorAll('.dv-stagebtn')].map(b => [b.dataset.stage, Number(b.querySelector('.dv-stagen').textContent)])),
            closed: document.querySelectorAll('#desk-v2 .dv-row[data-key^="closed:"], #desk-v2 .dv-closedgrp').length,
            stripText: document.querySelector('.dv-strip').textContent, metrics: [...document.querySelectorAll('.dv-lane[data-lane="active"] .dv-rmetric')].map(n => n.textContent),
            rail: R(document.querySelector('.dv-rail')), watching: R(document.querySelector('.dv-lane[data-lane="watching"]')), panel: R(document.getElementById('dv-watchpanel')),
            kase: R(document.querySelector('.dv-case')), list: R(document.querySelector('.dv-listcol')), docH: document.documentElement.scrollHeight, ih: innerHeight, ov: document.documentElement.scrollWidth - innerWidth};
        });
        const rowsOf = lane => page.locator(`.dv-lane[data-lane="${lane}"] .dv-row:not(.is-gone)`).evaluateAll(ns => ns.map(n => n.dataset.key));
        const model = () => page.evaluate(() => Object.fromEntries(window.MIA_DESK_V2.model().lanes.map(l => [l.id, l.total])));
        for (const t of ['optbuy', 'optsell', 'equity', 'other', 'all']) {
          if (['other', 'all'].includes(t) && !(await page.locator('.dv-tabmenu').getAttribute('open'))) await page.locator('.dv-tabmenu > summary').click();
          await page.locator(`.dv-dtab[data-tab="${t}"]`).click();
          await page.waitForFunction(id => document.querySelector('.dv-dtab[aria-selected="true"]')?.dataset.tab === id, t);
          await sleep(150);
          const w = await where(), lanes = await model();
          // T-846 (owner 16 Oct, supersedes the T-606 / T-612 right column): ONE list holds every lane in lifecycle order
          assert.deepEqual(w.left, ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended'], `${tag} ${t}: the one list = To approve, Approved · waiting, Active, Watching, Ended today`);
          assert.deepEqual(w.right, [], `${tag} ${t}: no lane outside the list`);
          assert.ok(w.stripFirst, `${tag} ${t}: the stage strip sits at the top of the left column, under the tabs`);
          assert.ok(w.stage.h <= 28 && w.stageTops === 1 && !w.stageCut.length, `${tag} ${t}: stage strip one line, <= 28 px, no count cut ${JSON.stringify([w.stage, w.stageCut])}`);
          for (const id of ['approve', 'waiting', 'active', 'ended']) assert.equal(w.counts[id], lanes[id], `${tag} ${t}: the ${id} count = its lane`);
          assert.equal(w.closed, 0, `${tag} ${t}: no closed trade and no closed fold on the desk`);
          assert.doesNotMatch(w.stripText, /P&L|Net [−+-]?₹|Back ₹/, `${tag} ${t}: no P&L pill and no P&L figure in the strip`);
          assert.ok(w.metrics.every(m => !/₹/.test(m)), `${tag} ${t}: Active rows show R, never ₹ P&L ${JSON.stringify(w.metrics)}`);
          assert.ok(!w.watching || (w.watching.l >= w.list.l - 1 && w.watching.r <= w.list.r + 1), `${tag} ${t}: Watching sits in the list column ${JSON.stringify([w.watching, w.list])}`);
          assert.ok(w.docH <= w.ih + 2 && w.ov <= 1, `${tag} ${t}: no page scroll`);
        }
        // Option buying: the personal open positions and the idea-linked one are in Active, tracked with their alerts
        await page.locator('.dv-dtab[data-tab="optbuy"]').click();
        await sleep(150);
        const active = await rowsOf('active');
        assert.ok(active.includes('pos:p3') && active.includes('pos:pLINK'), `${tag}: personal (p3) and linked (pLINK) open positions in Active ${active}`);
        assert.match(await page.locator('.dv-row[data-key="pos:p3"]').textContent(), /personal ·.*STOP REACHED/s, `${tag}: the personal position shows its stop alert`);
        assert.match(await page.locator('.dv-row[data-key="pos:pLINK"] .dv-rsub').textContent(), /^MIA idea · /, `${tag}: the linked position says it comes from an MIA idea`);
        assert.match(await page.locator('.dv-row[data-key="pos:pLINK"] .dv-rsub').textContent(), /triggered 10:55 IST ·.*opened 11:00/, `${tag}: linked active idea shows the original trigger separately from the open time`);
        assert.match(await page.locator('.dv-row[data-key="wait:w1"] .dv-rsub').textContent(), /triggered 10:50 IST · approved 11:10/, `${tag}: waiting idea shows trigger and approval times separately`);
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        await sleep(150);
        assert.match(await page.locator('.dv-row[data-key="appr:i-approach"] .dv-rsub').textContent(), /approaching since 11:18 IST/, `${tag}: approaching idea shows its transition time`);
        assert.match(await page.locator('.dv-row[data-key="appr:i-watch"] .dv-rsub').textContent(), /watching since 11:08 IST/, `${tag}: watch-only idea shows its watch state time`);
        await page.locator('.dv-dtab[data-tab="optbuy"]').click();
        await sleep(150);
        // Ended today: folded by default; the strip's Ended count opens it; rows in first-fired order with label, time and reason
        assert.equal(await page.locator('.dv-lane[data-lane="ended"]').getAttribute('data-folded'), '1', `${tag}: Ended today is folded by default`);
        assert.match(await page.locator('.dv-lane[data-lane="ended"] [data-testid="ended-summary"]').textContent(), /\d+ lapsed · \d+ rejected/, `${tag}: the fold head counts by label`);
        await page.locator('.dv-stagebtn[data-stage="ended"]').click();
        await page.waitForFunction(() => document.querySelector('.dv-lane[data-lane="ended"]').dataset.folded === '0');
        const order = async () => page.evaluate(() => window.MIA_DESK_V2.model().lanes.find(l => l.id === 'ended').rows.map(r => r.key).join());
        const o1 = await order();
        for (let i = 0; i < 3; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/inbox?mode=live&limit=200'); }); await sleep(250); }
        assert.equal(await order(), o1, `${tag}: Ended today keeps its order across 3 polls`);
        const ended = await page.evaluate(() => window.MIA_DESK_V2.model().lanes.find(l => l.id === 'ended').rows.map(r => ({k: r.key, at: r.sortAt, sub: r.sub, flags: r.flags})));
        assert.ok(ended.every((r, i) => !i || r.at >= ended[i - 1].at), `${tag}: oldest first fired first`);
        assert.ok(ended.every(r => /^(LAPSED|REJECTED|SKIPPED|EXPIRED|STOPPED|T\d ✓|TARGET ✓|CLOSED|TIME EXIT)( \d\d:\d\d)?/.test(r.sub)), `${tag}: every ended row starts with its label and time ${JSON.stringify(ended.slice(0, 3))}`);
        const paper = ended.find(r => r.k === 'end:i-paper');
        assert.ok(paper && paper.flags.includes('PAPER') && /paper: T1 ✓/.test(paper.sub), `${tag}: the unapproved idea's result is a labelled paper outcome in Ended today ${JSON.stringify(paper)}`);
        assert.equal(active.some(k => /paper/.test(k)), false, `${tag}: a paper idea is never Active (Q8)`);
        // the strip's Watch count scrolls the list to the watch stage; Active to its lane
        await page.locator('.dv-stagebtn[data-stage="active"]').click();
        await sleep(200);
        assert.ok(await page.evaluate(() => { const l = document.querySelector('.dv-lane[data-lane="active"]').getBoundingClientRect(), c = document.querySelector('.dv-list').getBoundingClientRect(); return l.top >= c.top - 1 && l.top < c.bottom; }), `${tag}: Active scrolled into view`);
        // j / k: the lanes of the one list in stage order
        // owner 18 Oct (approve-to-track U-3): My trades first, then To decide, then Tracked · waiting
        const decideKeys = await rowsOf('approve');
        await page.locator(`.dv-row[data-key="${active[active.length - 1]}"]`).click();
        await page.keyboard.press('j');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), decideKeys[0], `${tag}: j steps from My trades into To decide`);
        await page.keyboard.press('g'); await page.keyboard.press('1');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), active[0], `${tag}: g then 1 = My trades`);
        await page.keyboard.press('g'); await page.keyboard.press('6');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), ended[0].k, `${tag}: g then 6 = Ended today (T-1341: Hard to exit is lane 3, Watching lane 5 of the one list)`);
        await page.waitForSelector('.dv-case .dv-factcard[data-step="alert"]');   // T-886: a fact card (was the step box)
        assert.match(await page.locator('.dv-case .dv-kind').textContent(), /Ended today · read-only/);
        assert.equal(await page.locator('.dv-case .dv-hdec').count(), 0, `${tag}: an ended idea has no decision buttons`);
        // CLS 0 across polls
        await page.locator('.dv-row[data-key="q:25100"]').click();
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await sleep(200);
        await page.evaluate(() => { window.__cls7 = 0; });
        for (let i = 0; i < 8; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
        await sleep(300);
        const c7 = await page.evaluate(() => window.__cls7);
        measures[`${tag} CLS`] = c7;
        assert.ok(c7 < 0.001, `${tag}: CLS ${c7} across polls`);
        if ([1366, 1673].includes(vp.width)) {   // fixture screenshots for docs/designs/screens/2026-10-09-t612 (SIMULATED data, no live P&L)
          await page.evaluate(() => { document.querySelector('.dv-list').scrollTop = 0; document.querySelector('.dv-right').scrollTop = 0; });
          await sleep(200);
          await page.screenshot({path: path.join(SHOT612, `after-${vp.width}-idea.png`)});
          await page.locator('.dv-row[data-key="pos:p3"]').scrollIntoViewIfNeeded();
          await page.locator('.dv-row[data-key="pos:p3"]').click();
          await sleep(300);
          await page.screenshot({path: path.join(SHOT612, `after-${vp.width}-personal-position.png`)});
        }
        await ctx.close();
      }
      await fetchFixture('/__fixture/acks?reset=1');
      {   // SAFETY (T-612.3, the expert's named acceptance): a stop alert on a PERSONAL open position still raises the CRITICAL
        // banner, the tab-title count and the siren; a stop alert whose position has closed still banners and counts. This
        // fails on a naive removal of the old My-trades lane (the banner and the title were built from that lane's rows).
        const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`T-612 safety: ${e}`));
        await page.addInitScript(() => {   // records every oscillator (alerts-fx.js plays the siren through Web Audio)
          window.__osc = [];
          class FakeCtx {
            constructor() { this.state = 'suspended'; this.currentTime = 0; this.destination = {}; }
            resume() { if (window.__gesture) this.state = 'running'; return Promise.resolve(); }
            createGain() { return {gain: {setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {}, value: 1}, connect() {}}; }
            createOscillator() { const o = {type: 'sine', frequency: {value: 0, setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {}}, connect() {}, start() { window.__osc.push({f: o.frequency.value, type: o.type}); }, stop() {}}; return o; }
            createDynamicsCompressor() { const p = () => ({value: 0, setValueAtTime() {}}); return {threshold: p(), knee: p(), ratio: p(), attack: p(), release: p(), connect() {}}; }
          }
          window.AudioContext = FakeCtx; window.webkitAudioContext = FakeCtx;
          addEventListener('pointerdown', () => { window.__gesture = true; }, true);
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="pos:p3"]');
        await page.waitForSelector('.dv-banner.is-crit');
        const s1 = await page.evaluate(() => ({banners: [...document.querySelectorAll('.dv-banner.is-crit')].map(n => n.textContent), title: document.title,
          lane: window.MIA_DESK_V2.model().byKey.get('pos:p3')?.lane, personal: window.MIA_DESK_V2.model().byKey.get('pos:p3')?.src.source}));
        assert.equal(s1.lane, 'active'); assert.equal(s1.personal, 'PERSONAL');
        assert.ok(s1.banners.some(t => /CRITICAL.*SIMULATED NIFTY 13th w OCT 25150 CE · stop hit/.test(t)), `safety: the personal position's stop alert raises the CRITICAL banner ${JSON.stringify(s1.banners)}`);
        assert.ok(s1.banners.some(t => /CRITICAL.*SIMULATED NIFTY 13th w OCT 24900 PE · stop hit.*· CLOSED/.test(t))   /* T-886 spec 3: the closed-position sentence is the CLOSED chip; the banner itself must still show */, `safety: a stop alert on a position that closed still banners ${JSON.stringify(s1.banners)}`);
        assert.match(s1.title, /^\(2\) Orchestrator desk$/, `safety: the tab title counts both CRITICAL alerts (${s1.title})`);
        await page.locator('#fx-ctl .fx-sound').click();   // "Enable sound": the browser's one gesture; the stop siren then plays
        await sleep(1500);
        const osc = await page.evaluate(() => window.__osc.slice());
        assert.ok(osc.length >= 4 && osc.some(o => o.f === 620 && o.type === 'sawtooth'), `safety: the stop siren played (${osc.length} tones ${JSON.stringify(osc.slice(0, 2))})`);
        assert.match(await page.locator('.dv-row[data-key="pos:p3"]').getAttribute('class'), /fx-critical/, 'safety: the personal position row flashes as CRITICAL');
        // acknowledge the closed position's alert: its banner and its count go, the open position's stay
        const closedBanner = page.locator('.dv-banner.is-crit', {hasText: '24900 PE'});
        await closedBanner.locator('button', {hasText: 'Acknowledge'}).click();
        await page.waitForFunction(() => document.title === '(1) Orchestrator desk');
        assert.equal(await page.locator('.dv-banner.is-crit', {hasText: '25150 CE'}).count(), 1, 'safety: the open position keeps its banner');
        await ctx.close();
      }
      {   // below 1200 px (and on the phone) the stacked single column keeps the old order with the new lanes; no fold buttons
        const ctx = await frozenContext({viewport: {width: 1180, height: 900}, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`T-612 1180: ${e}`));
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
        assert.deepEqual(await page.locator('.dv-list .dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane)), ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended'], 'T-612 1180: stacked order');
        // T-1341: only Hard to exit folds in the stacked layout (folded by default on every layout); no other fold button
        assert.deepEqual(await page.locator('.dv-lanefold:visible').evaluateAll(ns => ns.map(n => n.closest('.dv-lane').dataset.lane)), ['hardexit'], 'T-612 1180: no other fold buttons in the stacked layout');
        await ctx.close();
      }
      await fetchFixture('/__fixture/t603?on=0');
      await fetchFixture('/__fixture/t612?on=0');
      await fetchFixture('/__fixture/watchrows?n=0');
      await fetchFixture('/__fixture/flood?on=0');
      console.log('[ok] T-612 desk = ideas and alerts at every stage (stage strip, Active, Ended today, no closed trades, no P&L) + the CRITICAL safety test');
    }
});
C('T-652', async () => {
    {   // T-652 (user 10 Oct ~00:40, "buy sell options are coming together"): a bearish option idea posted with payload side SELL
      // is a long put. Its lane row, case header and idea box say "BUY PE · bearish", never SELL; the entry is "premium above"
      // and Target 1 is a profit per lot, as for a CE (old code: "premium below", SL +₹1,300, T1 −₹1,950). 1366x768, SIMULATED.
      await fetchFixture('/__fixture/t652?on=1');
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-652: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      const row = page.locator('.dv-row[data-key="q:PE652"]');
      await row.waitFor();
      const sub = await row.locator('.dv-rsub').textContent();
      assert.match(sub, /^BUY PE · bearish · /, `T-652: the lane row names the long put (${sub})`);
      assert.doesNotMatch(await row.textContent(), /SELL/, 'T-652: no SELL on the long-put row');
      assert.match(await page.locator('.dv-row[data-key="q:25100"] .dv-rsub').textContent(), /^BUY CE · bullish · /, 'T-652: a CE idea reads BUY CE · bullish');
      assert.match(await page.locator('.dv-row[data-key="wait:w1"] .dv-rsub').textContent(), /^BUY CE · bullish · triggered .* · approved /, 'T-652: the approved, waiting option idea names its side and retains both trigger and approval time');
      await row.click();
      await page.waitForSelector('.dv-case .dv-factcard[data-step="idea"]');
      assert.equal(await page.locator('.dv-casehead .dv-sidetag').textContent(), 'BUY PE · bearish', 'T-652: the case header names the side');
      assert.doesNotMatch(await page.locator('.dv-casehead').textContent(), /SELL/, 'T-652: no SELL in the case header');
      assert.match(await page.locator('.dv-ticket [data-field="direction"]').textContent(), /▼ BUY PE · bearish/, 'T-886: the ticket direction carries the down glyph');
      // T-886: the Idea fact card (visible) and the step's full node (its source text) replace the box + detail row
      const ideaText = (await page.locator('.dv-factcard[data-step="idea"] .dv-fchead, .dv-factcard[data-step="idea"] .dv-frows').allInnerTexts()).join(' ') + (await page.locator('.dv-step[data-step="idea"]').textContent());
      assert.match(ideaText, /BUY PE · bearish/, 'T-652: the idea box chip says BUY PE · bearish');
      assert.match(ideaText, /premium above 100\.00|premium trades above 100\.00/, 'T-652: the entry is premium ABOVE');
      assert.match(ideaText, /\+₹1,950/, 'T-652: Target 1 is a profit per lot ((130 − 100) × 65)');
      assert.doesNotMatch(ideaText, /SELL|premium below|premium trades below/, `T-652: no SELL and no "below" entry in the long-put idea box (${ideaText.slice(0, 300)})`);
      if (process.env.SHOTS) await page.screenshot({path: path.join(SHOTS, 't652-long-put-1366.png')});
      await ctx.close();
      await fetchFixture('/__fixture/t652?on=0');
      console.log('[ok] T-652 a bearish option idea reads BUY PE · bearish (row, case header, idea box), entry above, targets a profit');
    }
});
C('T-527', async () => {
    {   // T-527 (user 9 Oct 11:25): the case file keeps its scroll position across polls and forced re-renders (1366x768)
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`case scroll: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await page.locator('.dv-row[data-key="q:25100"]').click();
      await page.waitForSelector('.dv-case .dv-factcard');
      // T-886: the facts grid fills the pane; the side cards (AI, events, context) under it make the case body scroll
      // T-892: cards keep their content height, so the DOM-last card (Decision) need not be the lowest: scroll past the lowest card
      const scroller = await page.evaluate(() => { const b = document.querySelector('.dv-case .dv-casebody'); return b && b.scrollHeight > b.clientHeight + 20 ? '.dv-case .dv-casebody' : '.dv-case'; });
      const before = await page.evaluate(s => { const b = document.querySelector(s); const low = Math.max(...[...document.querySelectorAll('.dv-case .dv-facts .dv-factcard')].map(n => n.getBoundingClientRect().bottom)); b.scrollTop += low - b.getBoundingClientRect().bottom + 60; return b.scrollTop; }, scroller);
      assert.ok(before > 50, `T-527: the case file scrolls (${scroller} scrollTop ${before})`);
      for (let i = 0; i < 3; i += 1) {
        await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); });
        await sleep(250);
        await page.evaluate(() => window.MIA_DESK_V2.render(true));   // a forced rebuild of the case file, as a poll that changed its inputs
        await sleep(100);
      }
      const after = await page.evaluate(s => { const b = document.querySelector(s); const steps = [...document.querySelectorAll('.dv-case .dv-facts .dv-factcard')]; const last = steps.at(-1).getBoundingClientRect(), box = b.getBoundingClientRect();
        return {top: b.scrollTop, lastInView: last.bottom > box.top && last.top < Math.min(box.bottom, innerHeight)}; }, scroller);
      assert.ok(Math.abs(after.top - before) <= 2, `T-527: case file scrollTop kept across polls (${before} -> ${after.top})`);
      assert.ok(after.lastInView, 'T-527: the last step stays in view');
      await page.locator('.dv-row[data-key="q:25150"]').click();
      assert.ok(await page.evaluate(s => document.querySelector(s).scrollTop, scroller) <= 2, 'T-527: another row opens at the top');
      await ctx.close();
      console.log('[ok] T-527 case file scroll kept');
    }
});
C('T-531', async () => {
    {   // T-531 (user 9 Oct: "cards should be aligned and must look good with all the required details on one side and targets on
      // the other"; audit docs/reviews/2026-10/t529-live-ui-audit.md D2-D8, D10). 1366x768 and 1920x1080, 7 SIMULATED cards,
      // NO saved panel preference (D4: expanded by default at 1366).
      await fetchFixture('/__fixture/watchrows?n=7');
      for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
        const tag = `T-531 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => {
          try { localStorage.removeItem('mia-dw-collapsed'); localStorage.setItem('mia-desk-wcards-open', '1'); } catch { /* preference only */ }   // T-846: the cards fold open
          window.__cls3 = 0; window.__cls3e = [];
          const desc = n => n ? `${n.nodeName}${n.id ? '#' + n.id : ''}.${String(n.className || '').split(' ').slice(0, 2).join('.')}` : '?';
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls3 += e.value; window.__cls3e.push({v: +e.value.toFixed(4), at: Math.round(e.startTime), src: e.sources.map(s => [desc(s.node), [s.previousRect.x, s.previousRect.y, s.previousRect.width, s.previousRect.height].map(Math.round), [s.currentRect.x, s.currentRect.y, s.currentRect.width, s.currentRect.height].map(Math.round)])}); } }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row');
        await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7, null, {timeout: 20000})
          .catch(async e => { throw new Error(`${tag}: D4 the watchlist is not expanded by default: ${e.message} · ${await page.evaluate(() => document.querySelector('#dv-watchpanel')?.className)}`); });
        await sleep(800);
        const m = await page.evaluate(() => {
          const panel = document.querySelector('#dv-watchpanel');
          const cards = [...panel.querySelectorAll('.dw-row')].map(n => {
            const r = n.getBoundingClientRect(), left = n.querySelector('.dw-left'), right = n.querySelector('.dw-levels');
            const lr = left && left.getBoundingClientRect(), rr = right && right.getBoundingClientRect();
            const cut = [...n.querySelectorAll('.dw-pval, .dw-trigv, .dw-lvv, .dw-lvwhy, .dw-lvhead, .dw-lv i, .dw-trigrow i, .dw-stage, .dw-track, .dw-charts')].filter(x => x.scrollWidth > x.clientWidth + 1 || x.getBoundingClientRect().right > (x.closest('.dw-left') || n).getBoundingClientRect().right + 0.5).map(x => `${x.className}:${x.textContent}`);
            const chk = n.querySelector('.dw-check'), trig = n.querySelector('.dw-trigrow');
            return {key: n.dataset.key, top: Math.round(r.top), h: Math.round(r.height), slots: right ? [...right.querySelectorAll('.dw-lv')].map(x => x.dataset.v) : [],
              rightOfLeft: Boolean(lr && rr && rr.left >= lr.right - 0.5 && Math.abs(rr.top - lr.top) <= 1), cut,
              checkFits: chk ? chk.scrollHeight <= chk.clientHeight + 1 && chk.scrollWidth <= chk.clientWidth + 1 : false,
              ellipsis: [chk, trig].map(x => x && getComputedStyle(x).textOverflow).filter(t => t === 'ellipsis').length,
              rows: right ? [...right.children].map(x => Math.round(x.getBoundingClientRect().top - rr.top)) : [],
              lrows: left ? [...left.querySelectorAll(':scope > .dw-rtop, .dw-val, .dw-trigrow, .dw-check')].map(x => Math.round(x.getBoundingClientRect().top - lr.top)) : []};
          });
          const chip = document.querySelector('.dw-chiptext'), ctxt = document.querySelector('.dv-ctxtext');
          return {collapsed: panel.classList.contains('is-collapsed'), cards, ov: document.documentElement.scrollWidth - innerWidth,
            docH: document.documentElement.scrollHeight, ih: innerHeight,
            tall: [...document.querySelectorAll('body *')].filter(n => { const cs = getComputedStyle(n); return cs.position === 'absolute' && n.getBoundingClientRect().bottom > innerHeight + 1; }).slice(0, 8).map(n => `${n.tagName}.${String(n.className).slice(0, 30)}#${n.id}:${Math.round(n.getBoundingClientRect().bottom)}:${n.parentElement.className}`),
            chipCut: chip.scrollWidth > chip.clientWidth + 1, ctxCut: ctxt.scrollWidth > ctxt.clientWidth + 1, ctx: ctxt.textContent, chip: chip.textContent,
            caseH: Math.round(document.querySelector('.dv-case').getBoundingClientRect().height), caseBottom: Math.round(document.querySelector('.dv-case').getBoundingClientRect().bottom)};
        });
        console.log(`[${tag}] ${JSON.stringify({collapsed: m.collapsed, docH: m.docH, caseH: m.caseH, heights: [...new Set(m.cards.map(c => c.h))], rowsR: m.cards[0]?.rows, rowsL: m.cards[0]?.lrows})}`);
        assert.equal(m.collapsed, false, `${tag}: D4 watchlist expanded by default`);
        assert.ok(m.ov <= 1, `${tag}: no horizontal page scroll (${m.ov}px)`);
        const byTop = new Map();
        for (const c of m.cards) byTop.set(c.top, [...(byTop.get(c.top) || []), c.h]);
        for (const [top, hs] of byTop) assert.ok(new Set(hs).size === 1, `${tag}: every card in the row at y=${top} has the same height ${hs}`);
        assert.ok(new Set(m.cards.map(c => c.h)).size === 1, `${tag}: one card height ${m.cards.map(c => c.h)}`);
        for (const c of m.cards) {
          assert.deepEqual(c.slots, ['Stop', 'Target 1', 'Target 2', 'Target 3', 'Invalidation'], `${tag}: ${c.key} right column has every level slot`);
          assert.ok(c.rightOfLeft, `${tag}: ${c.key} levels column sits to the right of the details`);
          assert.deepEqual(c.cut, [], `${tag}: ${c.key} nothing clipped horizontally ${JSON.stringify(c.cut)}`);
          assert.ok(c.checkFits, `${tag}: ${c.key} the Check line fits its two lines`);
          assert.equal(c.ellipsis, 0, `${tag}: ${c.key} no ellipsis on the trigger / Check`);
          assert.deepEqual(c.rows, [0, 18, 36, 54, 72, 90], `${tag}: ${c.key} levels on the 18 px rhythm`);
          assert.deepEqual(c.lrows, [0, 18, 36, 54, 72], `${tag}: ${c.key} details on the same rhythm (left rows face the levels)`);
        }
        const txt = await page.locator('#dv-watchpanel .dw-row[data-key="wl:i-s1"] .dw-levels').textContent();
        assert.match(txt, /Stop—set at entry.*Void if ▼25,120 pts/, `${tag}: an APPROACHING card says why its premium levels are not set yet ${txt}`);
        assert.doesNotMatch(txt, /Invalid\./, `${tag}: T-842 the invalidation level never reads as a status ${txt}`);
        assert.match(await page.locator('#dv-watchpanel .dw-row[data-key="plan:CE"] .dw-levels').textContent(), /T325,400 pts.*Void if—not in plan/);
        assert.ok(!m.chipCut && !m.ctxCut, `${tag}: D7 the context and bias chips are not cut ${JSON.stringify({ctx: m.ctx, chip: m.chip})}`);
        assert.ok(m.docH <= m.ih + 1, `${tag}: D10 the page itself never scrolls (document ${m.docH} > ${m.ih}) ${JSON.stringify(m.tall)}`);
        assert.ok(m.caseBottom <= m.ih + 1, `${tag}: D10 the case file ends inside the viewport (${m.caseBottom})`);
        await page.screenshot({path: path.join(SHOTS, `t531-desk-${vp.width}.png`)});
        await page.locator('#dv-watchpanel .dw-row').first().screenshot({path: path.join(SHOTS, `t531-card-${vp.width}.png`)});
        // CLS 0 across polls (distances, ages and the server order change on every poll)
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await page.evaluate(() => { window.__cls3 = 0; window.__cls3t = Math.round(document.timeline.currentTime); window.__cls3e = []; });
        for (let i = 0; i < 10; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
        await sleep(300);
        const cls3 = await page.evaluate(() => window.__cls3);
        assert.ok(cls3 < 0.001, `${tag}: CLS ${cls3} across polls (reset at ${await page.evaluate(() => window.__cls3t)} ms: ${await page.evaluate(() => JSON.stringify(window.__cls3e))})`);
        measures[`${tag} CLS`] = cls3;
        if (vp.width === 1366) {   // T-541 superseded by T-612 (Q4): the fixture's closed trade is not on the desk, folded or not
          assert.equal(await page.locator('#desk-v2 .dv-closedgrp, #desk-v2 .dv-row[data-key^="closed:"]').count(), 0, 'T-612: no closed fold and no closed row');
          await page.locator('.dv-lane[data-lane="active"] .dv-row').last().scrollIntoViewIfNeeded();
          assert.deepEqual(await page.evaluate(() => [document.getElementById('desk-v2').scrollTop, document.scrollingElement.scrollTop]), [0, 0], 'T-531 D10: rows scrolled into view never scroll the desk or the page');
        }
        if (vp.width === 1920) {   // D8: a long "budget used UNAVAILABLE: no stop set on <position>" pill keeps the strip on one row
          await fetchFixture('/__fixture/riskday?mode=unavailable');
          await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/risk-day'));
          // T-882: no daily budget; the strip pill shows the open risk (UNAVAILABLE here), never a P&L figure
          await page.waitForFunction(() => /Open risk UNAVAILABLE/.test(document.querySelector('.dv-strip').textContent));
          const strip = await stripFits(page);
          const budget = await page.evaluate(() => { const n = document.querySelector('.dv-strip .dv-budget'); return {title: n.title, text: n.textContent}; });
          measures[`${tag} strip, budget UNAVAILABLE`] = strip;
          assert.equal(strip.rows, 1, `${tag}: D8 strip stays one row with the long budget pill ${JSON.stringify(strip)}`);
          assert.ok(strip.clipped.every(t => /Open risk UNAVAILABLE/.test(t)), `${tag}: only the capped open-risk pill may shorten ${JSON.stringify(strip.clipped)}`);   // T-882
          assert.ok(budget.title.startsWith(budget.text), `${tag}: the capped pill's full text is in its title ${JSON.stringify(budget)}`);
          await page.screenshot({path: path.join(SHOTS, 't531-strip-1920-budget-unavailable.png'), clip: {x: 0, y: 0, width: 1920, height: 60}});
          await fetchFixture('/__fixture/riskday?mode=ok');
        }
        await ctx.close();
      }
      await fetchFixture('/__fixture/watchrows?n=0');
      console.log('[ok] T-531 two-column watch cards, D3-D8, D10');
    }
});
// T-883 (root cause of the release gate's "T-531 1366x768: CLS 0.18 across polls" and "T-531 1920x1080: CLS 0.027 across
// polls", seen only under load): desk-v2.js showed the desk once desk-v2.css had loaded, but the watch cards' desk-watch.css
// and the alert bar's alerts-fx.css are loaded by their own scripts; when one landed late it restyled the visible desk and
// moved it. Each sheet is HELD by the test (released by the test, no timer): while it is held the desk stays hidden, and
// once it is released and applied nothing visible has moved. Fails on the old desk-v2.js (desk visible, CLS > 0).
C('T-883', async () => {
  await fetchFixture('/__fixture/watchrows?n=7');
  await fetchFixture('/__fixture/flood?on=1');
  for (const [sheet, vp] of [['desk-watch.css', {width: 1366, height: 768}], ['alerts-fx.css', {width: 1920, height: 1080}]]) {
    const tag = `T-883 ${sheet} ${vp.width}x${vp.height}`;
    const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`${tag}: ${e}`));
    await page.addInitScript(() => {
      try { localStorage.removeItem('mia-dw-collapsed'); localStorage.setItem('mia-desk-wcards-open', '1'); } catch { /* preference only */ }
      window.__cls883 = 0; window.__cls883e = [];
      try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls883 += e.value; window.__cls883e.push([+e.value.toFixed(4), e.sources.map(s => s.node ? `${s.node.nodeName}.${String(s.node.className || '').split(' ')[0]}` : '?')]); } }).observe({type: 'layout-shift'}); } catch { /* no API */ }
    });
    let release, requested;
    const held = new Promise(r => { release = r; }), asked = new Promise(r => { requested = r; });
    await page.route(`**/${sheet}`, async route => { requested(); await held; await route.continue(); });
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await asked;
    await page.waitForSelector('#desk-v2 .dv-row', {state: 'attached'});
    await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7 && document.querySelector('.dv-alertbar'), null, {timeout: 20000});
    const hidden = await page.evaluate(() => getComputedStyle(document.getElementById('desk-v2')).visibility);
    assert.equal(hidden, 'hidden', `${tag}: the desk stays hidden while ${sheet} is loading`);
    await page.evaluate(() => { window.__cls883 = 0; window.__cls883e = []; });
    release();
    await page.waitForSelector('#desk-v2 .dv-row');   // visible: every desk stylesheet has applied
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    const cls = await page.evaluate(() => [window.__cls883, window.__cls883e]);
    measures[`${tag} CLS when the sheet lands`] = cls[0];
    assert.ok(cls[0] < 0.001, `${tag}: CLS ${cls[0]} when ${sheet} landed ${JSON.stringify(cls[1])}`);
    assert.equal(await page.evaluate(() => document.getElementById('desk-v2').dataset.cssLoad || ''), '', `${tag}: no stylesheet failed`);
    await ctx.close();
  }
  await fetchFixture('/__fixture/flood?on=0');
  await fetchFixture('/__fixture/watchrows?n=0');
  console.log('[ok] T-883 the desk is shown only when its late stylesheets have applied (CLS 0 when they land)');
});
C('T-937', async () => {
  // T-937 (T-452 audit: the framed Desk on a phone shifted 0.109 while it loaded; 0.25 framed / 0.45 stand-alone with these
  // fixture rows): from navigation until every first answer has landed (the rows, the desk-watch panel, the alert banners,
  // the strip pills), nothing drawn moves. The phone draws the desk hidden under its loading mask and shows it in one frame
  // once each load-time source answered (data-boot hold -> ready, never the 8 s timeout). Framed as the web page frames it
  // at a 390 px phone (366 px after the host's padding) and stand-alone at 390 x 844.
  const parent = BASE.replace('127.0.0.1', 'localhost');
  for (const [tag, framed] of [['T-937 framed 366x780 in 390x844', true], ['T-937 stand-alone 390x844', false]]) {
    const ctx = await frozenContext({viewport: {width: 390, height: 844}, timezoneId: 'Asia/Kolkata'});
    await ctx.addInitScript(() => {   // every frame: the layout shifts from the first paint on (buffered)
      window.__cls937 = 0; window.__cls937e = [];
      try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls937 += e.value; window.__cls937e.push([+e.value.toFixed(4), Math.round(e.startTime), e.sources.map(s => s.node ? `${s.node.nodeName}#${s.node.id || ''}.${String(s.node.className || '').split(' ')[0]}` : '?')]); } }).observe({type: 'layout-shift', buffered: true}); } catch { /* no API */ }
    });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`${tag}: ${e}`));
    let fr = page;
    if (framed) {
      await page.goto(`${parent}__frame?src=${encodeURIComponent(BASE)}&w=366&h=780`, {waitUntil: 'domcontentloaded'});
      fr = await (await page.waitForSelector('#f')).contentFrame();
    } else await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    // settled: the rows and the watchlist answer are in and the desk is no longer held, then two painted frames
    await fr.waitForFunction(() => document.getElementById('desk-v2')?.dataset.boot !== 'hold' && document.querySelector('#desk-v2 .dv-row') && window.MIA_DESK_WATCH?.payload?.() && !document.getElementById('dv-watchpanel').hidden, null, {timeout: 20000});
    await fr.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    const v = await fr.evaluate(() => ({cls: window.__cls937, shifts: window.__cls937e, boot: document.getElementById('desk-v2').dataset.boot,
      phone: document.body.classList.contains('desk-v2-phone'), mask: document.querySelectorAll('.dv-bootmask').length,
      shown: ['.dv-strip', '.dv-hdrrow', '#dv-watchpanel', '.dv-banners', '.dv-list'].map(q => [q, getComputedStyle(document.querySelector(q)).visibility]),
      rows: document.querySelectorAll('#desk-v2 .dv-row').length, sw: document.documentElement.scrollWidth, iw: innerWidth}));
    measures[`${tag} boot CLS`] = v.cls;
    assert.ok(v.cls < 0.001, `${tag}: boot CLS ${v.cls} ${JSON.stringify(v.shifts)}`);
    assert.equal(v.boot, 'ready', `${tag}: shown once every first answer landed, not on the timeout`);
    assert.ok(v.phone && v.mask === 0 && v.rows > 10 && v.sw <= v.iw, `${tag}: phone desk shown, mask gone, no page scroll ${JSON.stringify(v)}`);
    assert.deepEqual(v.shown.filter(([, s]) => s !== 'visible'), [], `${tag}: every region visible after the boot`);
    await page.screenshot({path: path.join(SHOTS, `v2-${framed ? 'framed-' : ''}390-boot.png`)});
    await ctx.close();
  }
  // wider screens never hold (their rows are fixed-height and their late regions have reserved boxes)
  {
    const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`T-937 1366: ${e}`));
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#desk-v2 .dv-row');
    assert.deepEqual(await page.evaluate(() => [document.getElementById('desk-v2').dataset.boot, document.querySelectorAll('.dv-bootmask').length]), ['off', 0], 'T-937: no boot hold at 1366');
    await ctx.close();
  }
  console.log('[ok] T-937 the phone desk (framed and stand-alone, 390 px) is shown at its settled geometry: boot CLS 0');
});
C('T-966', async () => {
  // T-966 (owner 17 Oct: "Desk page is still too slow to load and load with data"). With live-like answer times (17 Oct
  // measurements after the server fix: monitor 0.8 s, ideas 2 s, inbox 1 s, plan 0.9 s, NIFTY card / watch 0.6 s), the
  // first read of every source a visible Desk card needs is issued at the desk's boot, together, and every visible card is
  // filled within 3 s of opening, at 1366 and 1920. desk-v2.js answers 0.6 s late so alerts-fx.js (inserted by
  // trade-alarm.js) runs first, as it does from the browser cache: its /monitor subscription waits 1.5 s by design, and the
  // desk joining it waited too (old desk-poll.js: /monitor issued ~0.9 s after the other boot reads, rows ~1 s later).
  const LAT = {'/desk-v2.js': 600, '/api/orchestrator/': 150, '/api/orchestrator/monitor': 800, '/api/orchestrator/ideas?': 2000,
    '/api/orchestrator/inbox?': 1000, '/api/orchestrator/premarket-plan': 900, '/api/orchestrator/nifty-context': 600,
    '/api/orchestrator/desk/watch': 600, '/api/orchestrator/alerts/history': 700};
  const BOOT = {monitor: '/api/orchestrator/monitor?mode=live&view=desk', plan: '/api/orchestrator/premarket-plan', niftyCtx: '/api/orchestrator/nifty-context',
    watch: '/api/orchestrator/desk/watch', picks: '/api/orchestrator/picks', observed: '/api/orchestrator/observed-signals',
    riskDay: '/api/orchestrator/risk-day'};   // (session/mode is read earlier by alert-acks.js: same source, sooner)
  await fetchFixture(`/__fixture/latency?ms=${encodeURIComponent(JSON.stringify(LAT))}`);
  try {
    for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
      const tag = `T-966 ${vp.width}x${vp.height}`;
      const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`${tag}: ${e}`));
      const issued = {};
      let t0 = 0;
      page.on('request', r => { const u = r.url().replace(/^https?:\/\/[^/]+/, ''); if (!(u in issued)) issued[u] = Date.now() - t0; });
      t0 = Date.now();
      await page.goto(BASE + '?desk=v2', {waitUntil: 'commit'});
      // filled: the rows (monitor), the NIFTY context line, the NIFTY bias chip and watchlist (desk/watch), Today's plan,
      // the picks and the observed signal in Watching
      await page.waitForFunction(() => {
        const d = document.getElementById('desk-v2'); const m = window.MIA_DESK_V2?.model?.();
        if (!d || !m || !d.querySelector('.dv-skeleton')?.hidden || !d.querySelector('.dv-row')) return false;
        if (/loading/i.test(d.querySelector('.dv-ctxtext')?.textContent || 'loading') || /loading/i.test(document.querySelector('.dw-chiptext')?.textContent || 'loading')) return false;
        if (!window.MIA_DESK_WATCH?.payload?.()) return false;
        const keys = new Set(m.rows.map(r => r.key));
        return ['plan:today', 'pick:1', 'obs:o1'].every(k => keys.has(k));
      }, null, {timeout: 15000, polling: 50});
      const filled = Date.now() - t0;
      const at = Object.fromEntries(Object.entries(BOOT).map(([k, u]) => [k, issued[u]]));
      const missing = Object.keys(at).filter(k => at[k] === undefined);
      const spread = Math.max(...Object.values(at)) - Math.min(...Object.values(at));
      measures[`${tag} filled ms`] = filled; measures[`${tag} boot reads issued (ms after open)`] = at;
      assert.deepEqual(missing, [], `${tag}: every visible card's source is read at boot`);
      assert.ok(spread <= 300, `${tag}: the boot reads start together (spread ${spread} ms ${JSON.stringify(at)}); old desk-poll.js held /monitor for alerts-fx.js's 1.5 s delay`);
      assert.ok(filled <= 3000, `${tag}: every visible card filled within 3 s (${filled} ms; reads issued ${JSON.stringify(at)})`);
      assert.equal(await page.evaluate(() => document.getElementById('desk-v2').dataset.boot), 'off', `${tag}: no boot hold on a wide screen`);
      await ctx.close();
    }
  } finally { await fetchFixture('/__fixture/latency?ms=%7B%7D'); }
  console.log('[ok] T-966 every visible card filled within 3 s with live-like latencies; boot reads start together');
});
C('T-525', async () => {
    {   // T-525 (user 9 Oct 10:30 / 11:00), T-546: a card opens its case file in the centre; its Charts button opens the modal with both charts; stable order; Current / Stop / T1; Track
      await fetchFixture('/__fixture/watchrows?n=7');
      const vp = {width: 1673, height: 908};
      const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`cards: ${e}`));
      await page.addInitScript(() => { try { localStorage.setItem('mia-dw-collapsed', '0'); localStorage.setItem('mia-desk-wcards-open', '1'); } catch { /* preference only */ } });
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7);
      const order = () => page.evaluate(() => [...document.querySelectorAll('#dv-watchpanel .dw-row')].map(n => n.dataset.key).join(','));
      const first = await order();
      for (let i = 0; i < 5; i += 1) {
        await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'));
        await sleep(150);
        assert.equal(await order(), first, `T-525: card order stable across polls (poll ${i + 1})`);
      }
      // T-531: Stop / T1 now sit in the card's right column (.dw-levels), its unit in the column head
      const vals = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('#dv-watchpanel .dw-row')].map(n => [n.dataset.key, [...['Underlying', 'Premium'].map(k => n.querySelector(`.dw-val[data-v="${k}"]`)?.textContent ?? null),
        ...['Stop', 'Target 1'].map(k => n.querySelector(`.dw-levels .dw-lv[data-v="${k}"]`)?.textContent ?? null), n.querySelector('.dw-lvhead')?.textContent ?? null]])));
      const all = Object.values(vals);
      assert.ok(all.every(v => /^NIFTY \(index\)/.test(v[0]) && /^Stop/.test(v[2]) && /^T1/.test(v[3]) && /^Levels · (premium ₹|index pts)$/.test(v[4])), `T-525: every card shows the labelled underlying, Stop and T1 with the unit ${JSON.stringify(vals)}`);
      assert.equal(vals['wl:i-s1'][1], 'SIMULATED NIFTY OCT 25100 CE premium ₹53.10 · 4 s', 'T-525: the contract premium is its own labelled price');
      assert.match(vals['wl:i-s1'][0], /^NIFTY \(index\) 25,150\.5 pts/, 'T-525: the underlying is labelled (index)');
      assert.equal(vals['wl:i-s2'][1], 'SIMULATED NIFTY OCT 25200 CE premium: no quote yet', 'T-525: no premium quote: says so, never the underlying (T-619: short on the card, the full reason in its title)');
      assert.match(vals['wl:i-s2'][0], /no live price/);
      assert.equal(vals['plan:CE'][1], null, 'T-525: no contract, no premium line');
      assert.equal(vals['plan:CE'][3], 'T125,270 pts', 'T-525: the index plan target is in points');
      assert.equal(vals['plan:CE'][4], 'Levels · index pts', 'T-531: the plan card names index points in the column head');
      assert.ok(all.every(v => !v[1] || !/25,1\d\d\.\d/.test(v[1])), 'T-525: a premium line never carries the index value');
      await page.screenshot({path: path.join(SHOTS, 'desk-cards-1673.png')});
      const card = key => page.locator(`#dv-watchpanel .dw-row[data-key="${key}"] .dw-hit`);
      const modal = page.locator('.dw-modal:not([hidden])');
      for (const [key, deskKey, title, contract] of [['wl:i-25100', 'q:25100', /25100/, true], ['wl:i-s1', 'dw:wl:i-s1', /^SIMULATED NIFTY OCT 25100 CE$/, true],
        ['wl:i-s2', 'dw:wl:i-s2', /^SIMULATED NIFTY OCT 25200 CE$/, true], ['plan:CE', 'watch:W1', /levels$/, false], ['wl:i-s4', 'dw:wl:i-s4', /^SIMULATED NIFTY OCT 25400 CE$/, true]]) {
        await card(key).click();
        await page.waitForFunction(k => window.MIA_DESK_V2.state.selected === k, deskKey);
        assert.equal(await page.locator('.dw-modal:not([hidden])').count(), 0, `T-546: card ${key} click opens the case file in the centre, no modal`);
        await page.locator(`#dv-watchpanel .dw-row[data-key="${key}"] .dw-charts`).click();   // T-546: the modal opens from the card's Charts button
        await modal.waitFor();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), deskKey, `T-525: card ${key} selects ${deskKey}`);
        const h2 = await page.locator('.dv-case .dv-casehead h2').textContent();
        assert.match(h2, title, `T-525: card ${key} opens its case file (${h2})`);
        assert.match(await page.locator('.dv-case').textContent(), /Why am I seeing this/, `T-525: ${key} case has "Why am I seeing this"`);
        assert.equal(await modal.locator('.dw-chart').count(), 2, `T-525: ${key} modal has two chart slots`);
        await page.waitForFunction(() => [...document.querySelectorAll('.dw-modal .dw-chart')].every(n => n.dataset.state !== 'loading'), null, {timeout: 10000});
        const st = await page.evaluate(() => [...document.querySelectorAll('.dw-modal .dw-chart')].map(n => [n.dataset.state, n.querySelector('.dw-cstatus').textContent, n.querySelector('canvas') ? 1 : 0]));
        assert.ok(st.every(([state, text, canvas]) => (state === 'ok' && canvas) || (state === 'unavailable' && /UNAVAILABLE|No contract/.test(text))), `T-525: ${key} each chart is drawn or says why not ${JSON.stringify(st)}`);
        if (!contract) assert.match(st[1][1], /No contract on this card/, 'T-525: plan card says no contract');
        assert.match(await modal.locator('.dw-mvals').textContent(), /\((index|stock)\).*Stop \((premium|index)\).*Target 1 \((premium|index)\)/, `T-525: ${key} modal header labels each value`);
        if (deskKey === 'q:25100') {
          assert.equal(await modal.locator('.dw-mdecbar button', {hasText: /^Track this trade$/}).count(), 1, 'T-525: approvable card: the modal shows the decision bar');
          await page.screenshot({path: path.join(SHOTS, 'desk-cards-modal-idea.png')});
        } else assert.equal(await modal.locator('.dw-mdecbar').count(), 0, `T-525: ${key} not approvable: no decision bar`);
        if (key === 'wl:i-s1') await page.screenshot({path: path.join(SHOTS, 'desk-cards-modal-approaching.png')});
        if (key === 'plan:CE') await page.screenshot({path: path.join(SHOTS, 'desk-cards-modal-plan.png')});
        for (let t = 0; t < 6; t += 1) await page.keyboard.press('Tab');
        assert.ok(await page.evaluate(() => document.querySelector('.dw-modal').contains(document.activeElement)), `T-525: ${key} focus stays inside the modal`);
        await page.keyboard.press('Escape');
        await page.waitForSelector('.dw-modal', {state: 'hidden'});
        assert.equal(await page.evaluate(() => document.activeElement?.closest('.dw-row')?.dataset.key), key, `T-525: focus returns to card ${key}`);
      }
      await page.screenshot({path: path.join(SHOTS, 'desk-cards-case.png')});
      // Enter / Space on a focused card open its case file (T-546: no modal); Charts opens the modal; the backdrop closes it
      await card('wl:i-s5').focus(); await page.keyboard.press('Enter');
      await page.waitForFunction(() => window.MIA_DESK_V2.state.selected === 'dw:wl:i-s5');
      assert.equal(await page.locator('.dw-modal:not([hidden])').count(), 0, 'T-546: Enter on a card opens no modal');
      await page.locator('#dv-watchpanel .dw-row[data-key="wl:i-s5"] .dw-charts').click(); await modal.waitFor();
      await page.mouse.click(5, vp.height - 5); await page.waitForSelector('.dw-modal', {state: 'hidden'});
      await card('wl:i-s6').focus(); await page.keyboard.press(' ');
      await page.waitForFunction(() => window.MIA_DESK_V2.state.selected === 'dw:wl:i-s6');
      assert.equal(await page.locator('.dw-modal:not([hidden])').count(), 0, 'T-546: Space on a card opens no modal');
      await page.locator('#dv-watchpanel .dw-row[data-key="wl:i-s6"] .dw-charts').focus(); await page.keyboard.press('Enter'); await modal.waitFor();
      await page.keyboard.press('Escape'); await page.waitForSelector('.dw-modal', {state: 'hidden'});
      // Track pins a card first (this browser only) and survives a reload; nothing is written to the server
      const posts = []; page.on('request', r => { if (r.method() !== 'GET') posts.push(r.url()); });
      const lastKey = first.split(',').at(-1);
      await page.locator(`#dv-watchpanel .dw-row[data-key="${lastKey}"] .dw-track`).click();
      await page.waitForFunction(k => document.querySelector('#dv-watchpanel .dw-row')?.dataset.key === k, lastKey);
      assert.equal(await page.locator('#dv-watchpanel .dw-row[data-tracked="1"]').count(), 1);
      assert.equal(await page.locator('.dw-modal:not([hidden])').count(), 0, 'T-525: Track does not open the card');
      await page.reload({waitUntil: 'domcontentloaded'});
      await page.waitForFunction(() => document.querySelectorAll('#dv-watchpanel .dw-row').length === 7);
      assert.equal(await page.evaluate(() => document.querySelector('#dv-watchpanel .dw-row').dataset.key), lastKey, 'T-525: tracked card stays first after a reload');
      await page.screenshot({path: path.join(SHOTS, 'desk-cards-tracked.png')});
      console.log(`[T-525] non-GET requests during Track: ${JSON.stringify(posts)}`);
      assert.ok(!posts.some(u => /approve|reject|order|decision/i.test(u)), 'T-525: Track sends no decision or order');
      await ctx.close();
      await fetchFixture('/__fixture/watchrows?n=0');
      console.log('[ok] T-525 watchlist cards');
    }
});
C('T-602', async () => {
    {   // T-602: the desk polls /monitor?view=desk (each entry card's evidence left out) with ONE url shared by desk-v2,
      // alerts-fx and the live-price strip, and reads an idea's evidence from GET /inbox/{event_id} only when its case
      // file opens. While that read is in flight the case file says "loading", never "not in this payload"; a failed
      // read says UNAVAILABLE with the reason. Old behaviour: /monitor without view=desk and no /inbox/{id} read.
      await fetchFixture('/__fixture/detail?mode=slow');
      requests.length = 0;
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-602: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
      await sleep(800);
      const mon = requests.filter(r => r.startsWith('/api/orchestrator/monitor'));
      assert.ok(mon.length >= 1, 'T-602: the desk polls /monitor');
      assert.deepEqual([...new Set(mon)], ['/api/orchestrator/monitor?mode=live&view=desk'], `T-602: one shared /monitor url with view=desk, got ${JSON.stringify([...new Set(mon)])}`);
      assert.deepEqual(detailCalls, [], 'T-602: no evidence read before a card opens');
      const caseText = () => page.evaluate(() => document.querySelector('.dv-case')?.textContent || '');
      await page.locator('.dv-row[data-key="q:25100"]').click();
      await page.waitForFunction(() => /loading this card/i.test(document.querySelector('.dv-case')?.textContent || ''), null, {timeout: 5000});
      const loading = await caseText();
      assert.ok(!/not in this payload|no server sizing/i.test(loading), 'T-602: while loading the card never says the evidence is missing');
      await page.waitForFunction(() => /Stop 20 pts = 1\.20 ATR/.test(document.querySelector('.dv-case')?.textContent || ''), null, {timeout: 6000});
      const loaded = await caseText();
      // T-882: the server fit is by the Kite cash (43 lots in the fixture)
      assert.match(loaded, /Lots that fit: 43 \(by cash 43\)/, 'T-602: the server sizing arrives with the evidence read');
      assert.ok(!/loading this card/i.test(loaded), 'T-602: the loading text is gone once the evidence is in');
      assert.ok(detailCalls.filter(id => id === '25100').length >= 1 && detailCalls.every(id => id === '25100'), `T-602: only the open card is read, got ${JSON.stringify(detailCalls)}`);
      // a failed read: UNAVAILABLE with the reason, and the list still works
      await fetchFixture('/__fixture/detail?mode=fail');
      await page.locator('.dv-row[data-key="q:25150"]').click();
      await page.waitForFunction(() => /evidence read failed \(HTTP 503\)/.test(document.querySelector('.dv-case')?.textContent || ''), null, {timeout: 5000});
      await page.screenshot({path: path.join(SHOTS, 't602-detail-failed.png')});
      await fetchFixture('/__fixture/detail?mode=ok');
      await ctx.close();
      console.log('[ok] T-602 evidence on card open');
    }
});
C('T-585', async () => {
    {   // T-585: with desk v2 on, the hidden old layout starts no poll of its own (status / history / signals / NIFTY and
      // index reads, the health bar, the engine and index-context strips, the option-alert charts). Old behaviour: all
      // of these were requested at load and every 10-60 s although #app is display:none.
      const LEGACY = [/^\/api\/orchestrator\/status$/, /^\/api\/orchestrator\/history\?limit=(20|200)$/, /^\/api\/orchestrator\/signals$/,
        /^\/api\/orchestrator\/market\/nifty$/, /^\/api\/market\/indices$/, /^\/health$/, /^\/api\/orchestrator\/health$/,
        /^\/api\/orchestrator\/signal-engine$/];
      // T-886 step 7 (lead review): the denser list puts the Desk's own Evidence card on screen at load, and it reads the
      // selected row's market context once, by design. The legacy index strip reads NIFTY and BANKNIFTY together on a
      // timer, so it is caught by the BANKNIFTY read and by more than one context read in the window.
      const LEGACY_CTX = /^\/api\/orchestrator\/market-context/;
      requests.length = 0;
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-585: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await sleep(3000);
      const legacy = requests.filter(r => LEGACY.some(re => re.test(r)));
      assert.deepEqual(legacy, [], `T-585: legacy polls under desk v2: ${JSON.stringify(legacy)}`);
      const ctxReads = requests.filter(r => LEGACY_CTX.test(r));
      assert.ok(ctxReads.length <= 1 && !ctxReads.some(r => /symbol=BANKNIFTY/.test(r)), `T-585: the legacy index strip polls market context under desk v2: ${JSON.stringify(ctxReads)}`);
      assert.ok(await page.evaluate(() => typeof window.MIA_IST?.tick === 'function' && typeof window.MIA_CONTEXT?.evidence === 'function'),
        'T-585: the helpers desk v2 uses from the old scripts are still exported');
      const nodes = await page.evaluate(() => document.getElementsByTagName('*').length);
      console.log(`[T-585] DOM nodes under desk v2: ${nodes}`);
      await ctx.close();
      console.log('[ok] T-585 no legacy polls under desk v2');
    }
});
C('T-826', async () => {
    {   // T-826: when Insight cannot quote options (Kite session expired, e.g. a login inside the morning token flush)
      // the desk shows ONE banner with the cause; without it every option idea just read BLOCKED (16 Oct).
      await fetchFixture('/__fixture/quotefeed?state=UNAVAILABLE');
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-826: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await page.waitForFunction(() => /Option quotes unavailable: Kite session expired: log in to Kite again after 07:35 IST/.test(document.body.innerText), null, {timeout: 6000});
      await page.screenshot({path: path.join(SHOTS, 't826-quote-feed-banner.png')});
      await fetchFixture('/__fixture/quotefeed');
      await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'));
      await page.waitForFunction(() => !/Option quotes unavailable/.test(document.body.innerText), null, {timeout: 6000});
      await ctx.close();
      console.log('[ok] T-826 quote-feed banner');
    }
});
C('T-934', async () => {
  // T-934: use populated SIMULATED rows and a fixed browser clock to recheck the four old Desk readability findings.
  await fetchFixture('/__fixture/t652?on=1');
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-934: ${e}`));
  await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
  const bearish = page.locator('.dv-row[data-key="q:PE652"]');
  await bearish.waitFor();
  assert.match(await bearish.locator('.dv-rsub').textContent(), /^BUY PE · bearish · /, 'T-934: bearish side and instrument stay separated');
  await bearish.click();
  await page.waitForSelector('.dv-factcard[data-step="idea"]');
  assert.equal(await page.locator('.dv-casehead .dv-sidetag').textContent(), 'BUY PE · bearish', 'T-934: selected option direction remains readable');
  await page.locator('.dv-dtab[data-tab="equity"]').click();
  const watching = page.locator('.dv-lane[data-lane="watching"]');
  if (await watching.getAttribute('data-folded') === '1') await watching.locator('.dv-lanefold').click();
  await page.locator('.dv-row[data-key="pick:1"]').click();
  await page.waitForFunction(() => document.querySelector('.dv-casehead')?.textContent.includes('SIMSTK1'));
  const pickFacts = await page.locator('.dv-factcard[data-step="idea"] .dv-frow').allInnerTexts();
  assert.ok(pickFacts.some(text => /Score\s+not scored yet/.test(text)), `T-934: absent scan score is plain words (${pickFacts})`);
  await ctx.close();
  await fetchFixture('/__fixture/t652?on=0');

  // 21 Oct: the old layout's Supertrend card (dashboard.js) is removed with that layout; the index picker it shared lives in
  // Review > Markets (workspace.js, the same panel moved).
  const legacy = await (await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'})).newPage();
  legacy.on('pageerror', e => errors.push(`T-934 markets: ${e}`));
  const validIndices = ['NIFTY 50', 'NIFTY BANK', 'NIFTY FIN SERVICE', 'NIFTY MID SELECT', 'NIFTY NEXT 50', 'SENSEX', 'BANKEX'];
  const fixtureIndices = [...validIndices, 'G-SEC 2033', 'HANGSENG BEES-NAV', ...Array.from({length: 90}, (_, i) => `SIMULATED INDEX ${i + 1}`)];
  await legacy.route('**/api/orchestrator/watch/catalogue*', route => route.fulfill({json: {indices: fixtureIndices.map((symbol, i) => ({symbol, instrument_token: i + 1})), stocks: [], option_underlyings: [], membership: {quality: 'SIMULATED'}}}));
  await legacy.goto(BASE, {waitUntil: 'domcontentloaded'});
  await legacy.waitForSelector('#desk-v2 .dv-lane');
  await legacy.locator('.dv-viewseg button', {hasText: 'Review'}).click();
  await legacy.locator('.dv-rnav button[data-section="markets"]').click();
  await legacy.waitForFunction(() => document.querySelectorAll('#market-picker optgroup[label="Indices"] option').length > 0);
  const indexCount = await legacy.locator('#market-picker optgroup[label="Indices"] option').count();
  assert.equal(indexCount, validIndices.length, `T-934: the picker lists supported indices only (${indexCount})`);
  await legacy.context().close();
  console.log('[ok] T-934 populated Desk wording, score and index picker');
});
C('T-856', async () => {
    {   // T-856 (owner 16 Oct: CGPOWER OCT 850 CE twice in "To approve · one row per idea"): two pending events of ONE idea
      // (IDEA, then ACTIVATED) show as one row, on the newest event, which says how many earlier events it replaces.
      await fetchFixture('/__fixture/dupidea?on=1');
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-856: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100b"]');
      assert.equal(await page.locator('.dv-row[data-key="q:25100"]').count(), 0, 'T-856: the older event of the idea has no row of its own');
      assert.equal(await page.locator('.dv-row[data-key="q:25100b"]').count(), 1, 'T-856: one row for the idea, on its newest event');
      assert.match(await page.locator('.dv-row[data-key="q:25100b"] .dv-rsub').textContent(), /\+1 earlier event/, 'T-856: the row counts the older event');
      await fetchFixture('/__fixture/dupidea?on=0');
      await ctx.close();
      console.log('[ok] T-856 one row per idea');
    }
});
C('T-863', async () => {
    {   // T-863 (live 16 Oct: ADANIENT OCT 2650 PE twice under Watching, 'E 0.00 · SL 0.00'): an APPROACHING idea shows
      // ONE Watching row (its live notice while pending, else the idea row) with the level it approaches, never 0.00.
      await fetchFixture('/__fixture/t612?on=1');   // the /ideas list (with the APPROACHING idea i-approach)
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`T-863: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row[data-key]');
      // the page's own desk model (built in the browser from the polled fixture): the Watching rows of idea i-approach
      const rowsOf = () => page.evaluate(() => window.MIA_DESK_V2.model().rows
        .filter(r => r.lane === 'watching' && r.ideaId === 'i-approach').map(r => ({key: r.key, text: `${r.lvl || ''} | ${r.metric || ''}`})));
      await page.waitForFunction(() => window.MIA_DESK_V2?.model?.().rows?.some(r => r.ideaId === 'i-approach'));
      let rows = await rowsOf();
      assert.deepEqual(rows.map(r => r.key), ['appr:i-approach'], 'T-863: one row for the idea');
      assert.match(rows[0].text, /trigger 1,840\.00/, 'T-863: the idea row names the level it approaches');
      assert.doesNotMatch(rows[0].text, /(^|[^\d,.])0\.00|E 0\.00|SL 0\.00/, `T-863: no 0.00 entry or stop (${rows[0].text})`);
      await fetchFixture('/__fixture/approachdup?on=1');
      await page.waitForFunction(() => window.MIA_DESK_V2.model().rows.some(r => r.key === 'q:apdup'), null, {timeout: 20000});
      rows = await rowsOf();
      assert.deepEqual(rows.map(r => r.key), ['q:apdup'], 'T-863: the live notice is the ONE row (old code: notice + idea row)');
      assert.match(rows[0].text, /trigger 1,840\.00 · spot 1,850\.50/, 'T-863: the notice shows trigger and spot');
      await fetchFixture('/__fixture/approachdup?on=0');
      await fetchFixture('/__fixture/t612?on=0');
      await ctx.close();
      console.log('[ok] T-863 one Watching row per idea');
    }
});
    for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}, {width: 390, height: 844}]) C(`${vp.width}x${vp.height}`, async () => {
      const tag = `${vp.width}x${vp.height}`, phone = vp.width <= 700;
      resetAcks(); posts.length = 0;
      const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`${tag}: ${e}`));
      page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errors.push(`${tag}: ${m.text()}`); });
      page.on('request', r => { if (new URL(r.url()).origin !== new URL(BASE).origin) external.push(r.url()); });
      await page.addInitScript(() => {
        window.__cls = 0;
        try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: true}); } catch { /* no API */ }
      });
      requests.length = 0;
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await sleep(1200);
      // lanes, one row per subject, fixed row height
      const lanes = await page.locator('.dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane));
      // T-606: on the wide desk the left list holds To approve + waiting, the right column My trades, Watching, Done today
      // (document order: the right column comes first in the DOM); the phone keeps the five lanes in the list
      // T-612: the wide desk's left list = the idea lifecycle; the right column holds Watching
      if (phone) assert.deepEqual(lanes, ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended']);
      else {
        assert.deepEqual(await page.locator('.dv-list .dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane)), ['active', 'approve', 'hardexit', 'waiting', 'watching', 'ended'], `${tag}: T-846 one list holds every lane`);
        assert.deepEqual(await page.locator('.dv-right .dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane)), [], `${tag}: T-846 no lane outside the list`);
      }
      const keys = await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key));
      assert.equal(new Set(keys).size, keys.length, 'one row per subject');
      assert.equal(await page.locator('#app').isVisible(), false, 'the old layout is hidden in v2');
      // T-909 (owner 17 Oct): the stand-alone desk has ONE sound on / off button (no mute chip, volume, Sound test or entry-alarm
      // speaker); it is in v2's strip, none on the phone
      const snd = await page.evaluate(() => ({ctl: document.querySelectorAll('#fx-ctl').length, inV2: Boolean(document.querySelector('#desk-v2 .dv-soundbar #fx-ctl')),
        kids: [...document.querySelectorAll('#fx-ctl > *')].map(n => n.className),
        vis: (() => { const n = document.querySelector('#desk-v2 .dv-soundbar .fx-sound'); return n ? n.getBoundingClientRect().width > 0 : false; })(),
        other: document.querySelectorAll('.fx-mute, .fx-volume, .fx-test, .fx-enable, button.sound-btn, [aria-label="Alert volume"]').length,
        html: document.querySelector('.dv-soundbar')?.outerHTML.slice(0, 600)}));
      assert.equal(snd.ctl, 1, 'one sound control'); assert.deepEqual(snd.kids, ['fx-sound'], 'one button in it'); assert.equal(snd.other, 0, `${tag}: no other sound control ${snd.html}`);
      if (!phone) { assert.ok(snd.inV2, 'sound control inside desk v2'); assert.ok(snd.vis, `${tag}: the sound button is visible: ${snd.html}`); }
      // T-409 / U1: the NIFTY market-context card: one collapsed line in the header row, expandable, read-only
      await page.waitForFunction(() => /Trend up/.test(document.querySelector('.dv-ctxtext')?.textContent || ''));
      const ctx0 = await page.evaluate(() => { const l = document.querySelector('.dv-ctxline').getBoundingClientRect(), s = document.querySelector('.dv-strip').getBoundingClientRect();
        return {text: document.querySelector('.dv-ctxtext').textContent, h: Math.round(l.height), below: l.top >= s.bottom - 1, panel: document.querySelector('.dv-ctxpanel').hidden, age: document.querySelector('.dv-ctxage').textContent}; });
      assert.equal(ctx0.text, vp.width >= 1200 ? 'NIFTY · Trend up · R 25,250.00 · checks PASS' : 'NIFTY context · Trend up, next resistance 25,250.00 · checks PASS · staged NIFTY ideas: 1 agrees', `${tag}: ${JSON.stringify(ctx0)}`);
      // T-546: in the three-column right column the collapsed context is two fixed 18 px lines (42 px box) so it is not cut
      const three0 = await page.evaluate(() => document.getElementById('desk-v2').classList.contains('dv-3col'));
      assert.ok(ctx0.h <= (three0 ? 42 : 26) && ctx0.below && ctx0.panel, `${tag}: collapsed line(s) under the strip ${JSON.stringify(ctx0)}`);
      assert.match(ctx0.age, /^18 s old$/);
      await page.locator('.dv-ctxtoggle').click();
      await page.waitForSelector('.dv-ctxpanel:not([hidden]) .dv-ctxsec');
      const panelText = await page.locator('.dv-ctxpanel').textContent();
      assert.match(panelText, /Kite-derived/); assert.match(panelText, /Single live source: Kite/); assert.match(panelText, /report-only, never blocks/);
      assert.match(panelText, /H 25,230\.50 · L 25,010\.25 · C 25,120\.00/); assert.match(panelText, /AGREES/);
      assert.doesNotMatch(panelText.replace(/never approves, ranks/, ''), /approv|\brank/i, 'labels only, never approve / rank wording');
      assert.equal(await page.locator('.dv-ctxpanel button').count(), 0, 'the context card has no action button');
      const ctxOv = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(ctxOv <= 1, `${tag}: context panel overflow ${ctxOv}`);
      await page.screenshot({path: path.join(SHOTS, `v2-${tag}-nifty-context.png`)});
      await page.locator('.dv-ctxwhy').click();
      assert.match(await page.locator('.dv-ctxwhytext').textContent(), /context, not a signal.*staged NIFTY ideas are the alert source/);
      await page.locator('.dv-ctxwhy').click();
      await page.locator('.dv-ctxtoggle').click();
      assert.equal(await page.locator('.dv-ctxpanel').isHidden(), true, 'collapses again');
      // endpoint missing (404): "context unavailable", never blank
      await page.evaluate(async () => { await fetch('/__fixture/niftyctx?mode=404'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/nifty-context'); });
      await page.waitForFunction(() => /NIFTY context unavailable/.test(document.querySelector('.dv-ctxtext')?.textContent || ''));
      assert.match(await page.locator('.dv-ctxtext').textContent(), /HTTP 404/);
      await page.evaluate(async () => { await fetch('/__fixture/niftyctx?mode=ok'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/nifty-context'); });
      await page.waitForFunction(() => /Trend up/.test(document.querySelector('.dv-ctxtext')?.textContent || ''));
      assert.equal(requests.filter(r => r.startsWith('/api/orchestrator/nifty-context')).length >= 1, true);
      // 9 Oct 2026: the stable NIFTY bias chip sits in the same one-line header row; the watchlist panel has a fixed height
      await page.waitForFunction(() => /calls side since 10:05/.test(document.querySelector('.dw-chiptext')?.textContent || ''));
      const dw0 = await page.evaluate(() => ({row: Math.round(document.querySelector('.dv-hdrrow').getBoundingClientRect().height),
        chip: document.querySelector('.dw-chip').textContent, panel: document.querySelector('#dv-watchpanel').hidden ? null : Math.round(document.querySelector('#dv-watchpanel').getBoundingClientRect().height)}));
      // T-531 D7: on the desk the header row is two fixed 26 px lines (context; bias chip + sound), one line on the phone
      // T-546: in the three-column right column the context line is two lines, so the row is a fixed 72 px (42 + 4 + 26)
      // T-619 / T-622: in the narrower right column (clamp 340-450 px) the row is fixed (136 px): context, bias chip,
      // sound controls on two lines; no control overlaps another and none is cut or sticks out of the column
      assert.ok(dw0.row <= (phone ? 26 : vp.width >= 1200 ? 136 : 56), `${tag}: header row height fixed ${JSON.stringify(dw0)}`);
      if (!phone) {
        const ov = await page.evaluate(() => {
          const right = (document.querySelector('#desk-v2.dv-3col > .dv-right') || document.getElementById('desk-v2')).getBoundingClientRect();
          const kids = [...document.querySelectorAll('.dv-hdrrow .dv-ctxline, .dv-hdrrow .dw-chip, .dv-hdrrow .dw-why, .dv-hdrrow .dv-soundlabel, .dv-hdrrow #fx-ctl > *')]
            .filter(n => n.offsetParent !== null && getComputedStyle(n).display !== 'none').map(n => ({n: n.className || n.tagName, r: n.getBoundingClientRect(), cut: n.scrollWidth > n.clientWidth + 1 && getComputedStyle(n).overflow === 'hidden'}));
          const hit = [];
          for (let i = 0; i < kids.length; i += 1) for (let j = i + 1; j < kids.length; j += 1) {
            const a = kids[i].r, b = kids[j].r;
            if (a.width && b.width && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1 && !kids[i].n.includes('fx-ctl') && !kids[j].n.includes('fx-ctl')) hit.push(`${kids[i].n} x ${kids[j].n}`);
          }
          const out = kids.filter(k => k.r.width && (k.r.right > right.right + 1 || k.r.left < right.left - 1)).map(k => k.n);
          const sb = document.querySelector('.dv-soundbar'), sbCut = sb && !sb.hidden ? sb.scrollWidth > sb.clientWidth + 1 || sb.scrollHeight > sb.clientHeight + 1 : false;
          return {hit, out, sbCut};
        });
        assert.deepEqual(ov, {hit: [], out: [], sbCut: false}, `${tag}: T-622 header row controls never overlap or overflow ${JSON.stringify(ov)}`);
      }
      assert.match(dw0.chip, /Checks: 2\/2 pass · Market Insight: 1 disagrees/);
      if (phone || vp.width <= 1180) assert.ok([30, 148, 190].includes(dw0.panel), `${tag}: fixed watchlist height (collapsed on short screens) ${JSON.stringify(dw0)}`);
      else assert.ok(dw0.panel === 30 || await page.evaluate(() => { const r = document.querySelector('#dv-watchpanel .dw-rows'); return r.scrollHeight <= r.clientHeight + 1; }), `${tag}: T-520 card grid, no inner scroll ${JSON.stringify(dw0)}`);
      await page.locator('.dw-chip').click();
      const pop = await page.locator('.dw-pop').textContent();
      assert.match(pop, /UNPROVEN.*not advice/); assert.match(pop, /0\.35 R/); assert.match(pop, /Kite-derived \(not independent\)/);
      await page.locator('.dw-chip').click();
      assert.equal(await page.locator('.dw-pop').isHidden(), true);
      if (dw0.panel === 30) await page.locator('.dw-collapse').click();   // open it once (a user action), then check the line
      assert.match(await page.locator('#dv-watchpanel').textContent(), /Check: 2\.50% \(₹3\.00\) to the trigger/);   // T-531: the card's short Check line
      if (dw0.panel === 30) await page.locator('.dw-collapse').click();
      // no chart instance and no candle request before the chart is opened (user 7 Oct)
      assert.deepEqual(requests.filter(r => /^\/api\/.*chart/.test(r) && !/catalogue/.test(r)), [], 'no candle request before the chart is opened');
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.stats.chartInstances), 0);
      assert.equal(await page.locator('.dv-chartarea').count(), 0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `${tag}: horizontal overflow ${overflow}px`);
      if (!phone) {
        const heights = await page.locator('.dv-lane[data-lane="active"] .dv-row').evaluateAll(ns => ns.map(n => Math.round(n.getBoundingClientRect().height)));
        assert.ok(heights.every(h => h === 64), `${tag}: fixed 64 px rows (T-531: name, sub, levels) ${heights}`);
        // T-531 D6: every "My trades" row shows avg / SL / T1 in full (not cut)
        const lv = await page.locator('.dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp) .dv-rlvl').evaluateAll(ns => ns.map(n => [n.textContent, n.scrollWidth <= n.clientWidth + 1]));
        assert.ok(lv.length && lv.every(([t, fits]) => /^avg \d+\.\d\d · SL \d+\.\d\d · T1 \d+\.\d\d$/.test(t) && fits), `${tag}: T-531 D6 levels line ${JSON.stringify(lv.slice(0, 3))}`);
        const idl = await page.locator('.dv-lane[data-lane="approve"] .dv-row .dv-rlvl').evaluateAll(ns => ns.map(n => [n.textContent, n.scrollWidth <= n.clientWidth + 1]));
        assert.ok(idl.length && idl.every(([t, fits]) => /^E \d/.test(t) && /SL \d/.test(t) && /T1 \d/.test(t) && fits), `${tag}: T-531 D6 idea levels line ${JSON.stringify(idl.slice(0, 3))}`);
        // critical banner, selected on load; Show needs a click
        assert.match(await page.locator('.dv-banner.is-crit').first().textContent(), /CRITICAL.*stop hit/i);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3', 'first unacknowledged CRITICAL row is selected on load');
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p0');
        await page.locator('.dv-banner.is-crit button', {hasText: 'Show'}).click();
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p3');
        // seven steps, N/A held in place on a personal trade
        const steps = await page.locator('.dv-case .dv-step').evaluateAll(ns => ns.map(n => `${n.dataset.step}:${n.dataset.state}`));
        assert.deepEqual(steps.map(s => s.split(':')[0]).sort(), ['alert', 'decision', 'evidence', 'idea', 'outcome', 'risk', 'trade'], 'all seven steps are in the case file');
        // T-886 (was T-611.2 boxes + chip row): the steps with lines are fact cards in reading order; the ones that do not
        // apply have no card (their full step nodes stay in the case file, hidden)
        assert.deepEqual(await page.locator('.dv-case .dv-factcard').evaluateAll(ns => ns.map(n => n.dataset.step)), ['alert', 'risk', 'trade'], 'personal trade: cards 1, 4, 6');
        assert.equal(await page.locator('.dv-case .dv-boxchip, .dv-case .dv-box').count(), 0, 'personal trade: no step chips or boxes on the desk');
        assert.ok(steps.includes('idea:na') && steps.includes('evidence:na'), steps.join());
        assert.match(await page.locator('.dv-casehead .dv-sym').textContent(), /^NIFTY26O1325150CE$/, 'Kite symbol printed beside Copy');
        assert.equal(await page.locator('.dv-step[data-step="alert"] button', {hasText: /snooze/i}).count(), 0, 'CRITICAL is never snoozable');
        // teaching pattern 1: "why?" opens one sentence from the rule behind the state, with its source; nothing opens by itself
        assert.equal(await page.locator('.dv-whytext').isHidden(), true);
        await page.locator('.dv-whybtn').click();
        assert.match(await page.locator('.dv-whytext').textContent(), /reached the rule stop, so it is CRITICAL.*Source: alerts\.yaml tiers\.critical/);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-critical.png`)});
        // layout shift 0 across 20 polls (every poll changes LTP / P&L / ages) and rows never move
        const before = await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key).join());
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await page.evaluate(() => { window.__cls = 0; });
        for (let i = 0; i < 20; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
        await sleep(300);
        const cls = await page.evaluate(() => window.__cls);
        // 22 Oct (owner rule: tests check behaviour, not a frozen layout): the Ended list shows as many rows as fit, so a
        // panel that finishes loading late can leave one row fewer at the end. What must hold: no row MOVES - the rows
        // present after the polls are in the same order as before (the shorter list is a prefix of the longer one) and
        // at most the tail is cut; the CLS check below still catches any visible shift.
        const after = await page.locator('.dv-row').evaluateAll(ns => ns.map(n => n.dataset.key).join());
        const [a, b] = [after.split(','), before.split(',')];
        const common = Math.min(a.length, b.length);
        assert.deepEqual(a.slice(0, common), b.slice(0, common), 'rows keep their order across polls');
        assert.ok(Math.abs(a.length - b.length) <= 2, `only the fitted tail may change across polls: ${b.length} -> ${a.length}`);
        assert.ok(cls < 0.001, `${tag}: CLS ${cls} across 20 polls`);
        measures[`${tag} CLS(20 polls)`] = cls;
        // 9 Oct 2026 clarity pass: one plain sentence + key figures + price ladder first; the full lines closed under
        // Details, whose open state survives the rebuild on each poll
        const trade = page.locator('.dv-step[data-step="trade"]');
        // T-886: the facts grid shows every line of step 6 inline (no box to open); the step's full node is its source
        assert.match(await page.locator('.dv-factcard[data-step="trade"]').innerText(), /Fills[\s\S]*LTP[\s\S]*Current stop[\s\S]*Targets/, 'T-886: the My trade card shows every line');
        assert.match(await page.locator('.dv-factcard[data-step="risk"]').innerText(), /If stop fills[\s\S]*−₹650/, 'T-886: the risk card leads with the loss at the current stop');
        assert.doesNotMatch(await page.locator('.dv-case').innerText(), /P&L|open profit|open loss/, 'T-612.7 / T-886: no P&L anywhere visible in the case file');
        // T-612.7 (user Q3): no P&L on the desk: no open-profit words, no P&L card, no rupees on the ladder's Now rung
        assert.match(await trade.locator('.dv-lead').textContent(), /^You bought 1 lot \(65 qty\) at ₹100\.00 \(average\)\. It is now ₹11\d\.00 \(\+[\d.]+ trade R\)\.$/);
        assert.deepEqual(await trade.locator('.dv-cardk dt').allTextContents(), ['Entry ₹', 'Now ₹', 'Stop ₹', 'Target ₹', 'Trade R now']);
        assert.deepEqual(await trade.locator('.dv-ladder li').evaluateAll(ns => ns.map(n => n.dataset.kind)), ['target', 'now', 'entry', 'stop']);
        assert.equal(await trade.locator('.dv-ladder li[data-kind="now"] .num').last().textContent(), '', 'the Now rung shows no rupee P&L');
        // T-882: no 1R: the lead gives the rupee loss at the stop only, no R and no "1 R = your planned risk"
        assert.match(await page.locator('.dv-step[data-step="risk"] .dv-lead').textContent(), /^If the price falls to the stop ₹90\.00, you lose about ₹650 before charges\.$/);
        assert.match(await trade.textContent(), /Fills.*LTP.*Current stop.*Targets/s, 'every line is still in the step');
        assert.doesNotMatch(await trade.textContent(), /P&L|open profit|open loss/, 'T-612.7: no P&L in the My trade step');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-position-steps.png`)});
        // T-886: the long plain sentences are not rendered on the desk (spec 3); the step nodes holding them stay hidden
        assert.equal(await page.locator('.dv-case .dv-lead:visible, .dv-case details.dv-details:visible').count(), 0, 'T-886: no plain sentence or Details on the desk');
        // an unchanged poll writes nothing in the list except age labels (the second line of a row carries the quote age)
        const writes = await page.evaluate(async () => {
          let n = 0; const seen = []; const mo = new MutationObserver(l => { const real = l.filter(m => !(m.target.closest ? m.target.closest(".dv-rsub") : m.target.parentNode?.closest(".dv-rsub"))); n += real.length; real.slice(0, 3).forEach(m => seen.push(m.type + ":" + (m.target.className || m.target.parentNode?.className) + ":" + (m.attributeName || "") + ":" + String(m.target.textContent).slice(0, 30))); }); mo.observe(document.querySelector(".dv-list"), {subtree: true, childList: true, characterData: true, attributes: true});
          window.MIA_DESK_V2.render(false); await new Promise(r => setTimeout(r, 50)); mo.disconnect(); return {n, seen: seen.slice(0, 8)};
        });
        assert.equal(writes.n, 0, `${tag}: an unchanged render wrote ${writes.n} DOM mutations in the list: ${JSON.stringify(writes.seen)}`);
        // T-883: the deterministic half of the render budget. 15 unchanged renders in one page task force no layout
        // (Chromium's own LayoutCount): a render that reads geometry after a write (layout thrash), the usual way a desk
        // render gets slow, fails here on any machine and under any load. (Each render does recalculate style once, on a
        // clean tree; that count is kept in the measures.)
        const cdp = await ctx.newCDPSession(page);
        await cdp.send('Performance.enable');
        const counts = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.filter(x => ['LayoutCount', 'RecalcStyleCount'].includes(x.name)).map(x => [x.name, x.value]));
        const c0 = await counts();
        await page.evaluate(() => new Promise(r => setTimeout(() => { for (let i = 0; i < 15; i += 1) window.MIA_DESK_V2.render(false); r(); }, 0)));
        const c1 = await counts();
        await cdp.detach();
        measures[`${tag} style recalcs in 15 unchanged renders`] = c1.RecalcStyleCount - c0.RecalcStyleCount;
        assert.equal(c1.LayoutCount - c0.LayoutCount, 0, `${tag}: 15 unchanged renders forced ${c1.LayoutCount - c0.LayoutCount} layouts`);
        // budgets: render time, DOM size. The 4 ms is a CPU-speed budget: under the gate's parallel load the VM's clocks
        // (wall and thread CPU alike: a WSL2 guest counts hypervisor steal as running) stretch a 2.6 ms render to 5-7 ms;
        // T-883 measured it and left it unchanged (isolation proposed on the board ticket).
        const st = await page.evaluate(() => { const s = window.MIA_DESK_V2.stats; const rows = window.MIA_DESK_V2.model().rows.length; const t = []; for (let i = 0; i < 15; i += 1) { const a = performance.now(); window.MIA_DESK_V2.render(false); t.push(performance.now() - a); } t.sort((x, y) => x - y); return {median: t[7], rows, nodes: document.getElementsByTagName('*').length, max: s.maxRenderMs}; });
        measures[`${tag} render median ms (${st.rows} rows)`] = Number(st.median.toFixed(2));
        measures[`${tag} DOM nodes`] = st.nodes;
        assert.ok(st.rows >= 100, `fixture has ${st.rows} rows`);
        assert.ok(st.median <= BUDGET.renderMs, `${tag}: render median ${st.median.toFixed(2)} ms > ${BUDGET.renderMs}`);
        assert.ok(st.nodes <= BUDGET.domNodes, `${tag}: ${st.nodes} DOM nodes`);
        // hover freeze: a new row never lands under the pointer; the pill shows it
        await page.locator('.dv-row[data-key="pos:p5"]').hover();
        await page.evaluate(async () => { await fetch('/__fixture/extra?on=1'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); });
        await sleep(300);
        assert.equal(await page.locator('.dv-row[data-key="pos:p20"]').count(), 0, 'no new row lands under the pointer');
        assert.match(await page.locator('.dv-newpill').textContent(), /1 new/);
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await sleep(300);
        assert.equal(await page.locator('.dv-row[data-key="pos:p20"]').count(), 1, 'the new row appears when the pointer leaves');
        assert.equal(await page.locator('.dv-newpill').isHidden(), true);
        await page.evaluate(() => fetch('/__fixture/extra?on=0'));
        // keyboard: j / k move the selection, typing in a field never triggers keys
        await page.locator('.dv-row[data-key="pos:p11"]').click();
        await page.locator('.dv-list').focus();
        await page.keyboard.press('j');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p10');
        await page.keyboard.press('k');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p11');
        await page.keyboard.press('t');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.filter), 'critical', 't cycles the tier filter');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true, 'the filter key never opens the chart');
        await page.keyboard.press('Escape');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.filter), 'all');
        // ideas: Approve only on a DECIDE row, never on BLOCKED / HELD / watch / pick / observed
        await page.locator('.dv-row[data-key="q:25100"]').click();
        const approveCount = () => page.locator('.dv-step[data-step="decision"] button', {hasText: /^Track this trade/}).count();
        assert.equal(await approveCount(), 1);
        // T-852: a PASS card whose only UNAVAILABLE check is informational (no backtest statistics) reads DECIDE
        assert.match(await page.locator('.dv-row[data-key="q:25100"]').getAttribute('aria-label'), /DECIDE/, 'T-852: an informational UNAVAILABLE check never relabels a PASS card');
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-rsub').textContent(), /now 112\.00 \(\+12\.0%\)/);
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-tags').textContent(), /CHASE/);
        // T-882: checked up to the rupees per lot (no 1R; the R wording is a reported code issue)
        assert.match(await page.locator('.dv-step[data-step="idea"]').textContent(), /SL 80\.00 \(−20\.00 = −₹1,300\/lot/);
        // T-602: the case file reads its evidence (sizing) from GET /inbox/{id} after the click; wait for that read to
        // finish (the documented LOADING state ends) before reading the step, or a loaded machine races it (16 Oct gate)
        await page.waitForFunction(() => !/Loading this card/.test(document.querySelector('.dv-step[data-step="risk"]')?.textContent || 'Loading this card'), null, {timeout: 15000});
        const riskText = await page.locator('.dv-step[data-step="risk"]').textContent();
        // T-882: the server block fits by the Kite cash only; no daily budget line, the open risk at the stops instead
        assert.match(riskText, /Lots that fit: 43 \(by cash 43\)\. Binding: cash\./);   // T-400 server block
        assert.match(riskText, /Open risk at the stops ₹1,724\.28/);
        // T-882: no personal 1R exists, so the case file never says "1R" or "R unknown" (idea and risk steps)
        const caseAll = await page.locator('.dv-case').textContent();
        assert.doesNotMatch(caseAll, /1R|1 R =|R unknown|your planned risk|by risk|by capital/, 'T-882: no 1R wording in the case file');
        assert.doesNotMatch(riskText, /Daily budget[^,]*₹|\(3 R\)|by risk \d|by capital \d|−₹1,260/);
        assert.match(riskText, /48\.6 % after costs/); assert.doesNotMatch(riskText, /higher after costs/);
        assert.match(riskText, /Theta.*UNAVAILABLE: IV unavailable/);
        assert.match(await page.locator('.dv-step[data-step="evidence"]').textContent(), /bid 101\.00 \/ ask 101\.50/);
        assert.match(await page.locator('.dv-casehead').textContent(), /exp 27th Oct/, 'monthly name carries the expiry date');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-idea.png`)});
        // tokens v1.1 light theme (html[data-theme=light], the v2 pages' switch): same layout, light surfaces
        const darkBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
        await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'light'));
        assert.equal(await page.evaluate(() => getComputedStyle(document.body).backgroundColor), 'rgb(246, 247, 249)', 'light bg token');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-idea-light.png`)});
        await page.evaluate(() => document.documentElement.removeAttribute('data-theme'));
        assert.equal(darkBg, 'rgb(14, 17, 22)', 'dark bg token');
        for (const key of ['q:25200', 'q:25250', 'watch:W1', 'pick:1', 'obs:o1', 'plan:today']) {
          // T-603: a stock pick lives on the Equity tab; the option / index rows on Option buying
          await page.locator(`.dv-dtab[data-tab="${key === 'pick:1' ? 'equity' : 'optbuy'}"]`).click();
          await page.locator(`.dv-row[data-key="${key}"]`).click();
          assert.equal(await approveCount(), 0, `${key}: no Approve`);
          assert.equal(await page.locator('.dv-case button', {hasText: /anyway/i}).count(), 0, `${key}: no Approve anyway`);
        }
        // 9 Oct (user, INOXWIND pick): plain sentence + key cards, ONE muted line for the steps that do not apply,
        // the market-context card never an empty header, the AI panel open with the pick's own figures
        await page.locator('.dv-dtab[data-tab="equity"]').click();
        await page.locator('.dv-row[data-key="pick:1"]').click();
        assert.match(await page.locator('.dv-step[data-step="idea"] .dv-lead').textContent(), /^Watch only: if SIMSTK1 rises above ₹101\.00 \(its 20-day high\), the rule would BUY with a stop at ₹95\.00 \(₹6\.00 below, risk per share\) and a first target at ₹110\.00\. Nothing to approve now\.$/);
        assert.deepEqual(await page.locator('.dv-step[data-step="idea"] .dv-cards dt').allTextContents(), ['Trigger ₹', 'Stop ₹', 'Target ₹', 'Distance now', 'Score']);
        assert.equal(await page.locator('.dv-step[data-state="na"]:visible, .dv-box[data-state="na"], .dv-boxchip[data-state="na"]').count(), 0, 'no N/A cards on a pick (T-611: their step bodies stay closed inside the case file)');
        // T-886 spec 3: the N/A sentence is the tooltip of one muted "Observe-only" chip in the ticket's basis row
        assert.equal(await page.locator('.dv-ticket [data-testid="na-chip"]').textContent(), 'Watch only');
        assert.match(await page.locator('.dv-ticket [data-testid="na-chip"]').getAttribute('title'), /^Steps 3–6 · Evidence, risk, decision and your trade don't apply to a watch-only pick\.$/);
        if (await page.locator('#desk-ai.is-min').count()) await page.locator('#desk-ai .dai-top button', {hasText: 'Show'}).click();   // T-886 step 10: one line until opened
        await page.waitForSelector('#desk-ai [data-testid="ai-own"]', {timeout: 3000});
        assert.equal(await page.locator('#desk-ai.is-empty').count(), 0, 'AI panel not collapsed on a pick');
        assert.match(await page.locator('[data-testid="ai-own"]').textContent(), /computed, not AI.*Watch only: if SIMSTK1.*ask about this pick below/);
        await page.locator('.dv-side [data-testid="ctx-msg"]').scrollIntoViewIfNeeded();   // T-520: the card waits until it is on screen (1366x768 + banners: below the fold)
        await page.waitForFunction(() => {   // either Insight's block is visible, or the card says "unavailable" (T-886: the reason is its tooltip)
          const m = document.querySelector('.dv-side [data-testid="ctx-msg"]');
          return Boolean(document.querySelector('.dv-side .ctx-block:not([hidden])')) || Boolean(m && !m.hidden && m.textContent === 'Context: UNAVAILABLE' && /^Market context unavailable: .+/.test(m.title));
        }, null, {timeout: 9000});
        // typing in an input never fires a desk key
        await page.locator('.dv-dtab[data-tab="optbuy"]').click();
        await page.locator('.dv-row[data-key="q:25100"]').click();
        await page.evaluate(() => { const i = document.createElement('input'); i.id = 'probe'; document.querySelector('.dv-case').appendChild(i); });
        await page.locator('#probe').focus();
        await page.keyboard.type('jkf');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'q:25100');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true);
        // chart overlay: f opens it (one instance), selection follows with setData, Esc closes
        await page.locator('.dv-row[data-key="pos:p0"]').click();
        await page.locator('.dv-list').focus();
        await page.keyboard.press('f');
        await page.waitForFunction(() => window.MIA_DESK_V2.stats.chartInstances === 1);
        const box = await page.locator('.dv-chartbox').boundingBox();
        measures[`${tag} chart overlay`] = `${Math.round(box.width)}x${Math.round(box.height)}`;
        if (vp.width >= 1366) assert.ok(box.width >= 1000 && box.width <= 1100 + 2, `${tag}: overlay width ${box.width}`);
        await sleep(400);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-chart.png`)});
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p1'));
        await sleep(400);
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.stats.chartInstances), 1, 'one chart instance');
        await page.keyboard.press('Escape');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true);
        // a: acknowledge the selected row's CRITICAL (fixture ack store only; never live data)
        await page.evaluate(() => window.MIA_DESK_V2.select('pos:p3'));
        await page.locator('.dv-list').focus();
        await page.keyboard.press('a');
        await sleep(500);
        assert.ok(posts.some(b => b.path.endsWith('/alerts/ack') && b.key === 'al-crit' && b.tier === 'critical'), JSON.stringify(posts));
        assert.equal(await page.locator('.dv-banner.is-crit').count(), 0, 'acknowledged CRITICAL leaves the banner');
        // TEST data: hatched banner, rows never approvable
        await page.locator('.dv-seg button', {hasText: /^TEST(?: data)?$/}).click();   // strip at 1366, list header at 1920
        await page.waitForSelector('.dv-row.is-test');
        await page.locator('.dv-row.is-test').first().click();
        assert.equal(await approveCount(), 0, 'TEST rows are never approvable');
        assert.match(await page.locator('.dv-banner.is-test').textContent(), /TEST DATA/);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-test.png`)});
        await page.locator('.dv-seg button', {hasText: 'Live'}).click();
        // T-400 / T-612.7 strip: day budget used · open risk from /risk-day (never LTP-to-stop); no P&L pill, no P&L figure (Q3)
        // T-882: no day budget and no R; the strip shows the open risk in rupees and never a P&L figure (Q3)
        assert.match(await page.locator('.dv-strip').textContent(), /Open risk ₹1,724\.28/);
        assert.doesNotMatch(await page.locator('.dv-strip').textContent(), /Day budget|0\.29 R|−₹1,260/);
        assert.doesNotMatch(await page.locator('.dv-strip').textContent(), /P&L|Net [−+]?₹|−₹1,200|\+₹7,800/);
        // T-389.4: the status strip fits on one row at 1920 (every child on the same line, nothing clipped)
        if (vp.width >= 1920) {
          const strip = await stripFits(page);
          measures[`${tag} strip`] = strip;
          assert.equal(strip.rows, 1, `strip wraps: ${JSON.stringify(strip)}`);
          assert.deepEqual(strip.clipped, [], 'no pill text is cut: ' + JSON.stringify(strip.widths));
        }
        // R-101 cap line: with a cap of 1, today's later ideas fold into "+N more today (cap reached)"; a click shows them
        await page.evaluate(async () => { await fetch('/__fixture/cap?v=1'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/ui-prefs/alert-cap'); });
        await page.waitForFunction(() => /more today \(cap reached\)/.test(document.querySelector('.dv-lane[data-lane="approve"] .dv-capline')?.textContent || ''));
        const capLine = await page.locator('.dv-lane[data-lane="approve"] .dv-capline').textContent();
        assert.match(capLine, /^\+3 more today \(cap reached\)$/);   // 4 ideas today (2 pending, blocked, held), cap 1
        await page.locator('.dv-lane[data-lane="approve"] .dv-capline').click();
        assert.ok(await page.locator('.dv-row.is-capped').count() >= 3, 'capped rows shown on click');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-capline.png`)});
        await page.locator('.dv-lane[data-lane="approve"] .dv-capline').click();
        await page.evaluate(async () => { await fetch('/__fixture/cap'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/ui-prefs/alert-cap'); });
        // flood mode: ACTION grouped by type in one line above the lanes; CRITICAL banner unchanged
        await page.evaluate(async () => { await fetch('/__fixture/flood?on=1'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); });
        await page.waitForSelector('.dv-alertline:not([hidden])');
        assert.match(await page.locator('.dv-alertline').textContent(), /Flood mode.*more than 10 alerts in 10 min.*target 1 hit ×1 on 1 row/i);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-flood.png`)});
        await page.evaluate(async () => { await fetch('/__fixture/flood?on=0'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); });
        await page.waitForSelector('.dv-alertline', {state: 'hidden'});
        // T-612 (Q4): a closed trade is no longer a desk row; its "what happened, what to learn" review lives in Review ›
        // Your closed trades (checked below) and never on the desk
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.model().rows.some(r => r.kind === 'closed')), false, 'no closed trade on the desk');
        // tour: never starts by itself in session (a strip chip waits); the ? menu replays it; non-modal, Skip ends it
        assert.equal(await page.locator('.dv-tour:not([hidden])').count(), 0, 'no tour during the session');
        assert.equal(await page.locator('.dv-tourchip').count(), 1, 'the Tour chip waits');
        await page.locator('.dv-help').click();
        await page.locator('.dv-pop button', {hasText: 'Take the tour'}).click();
        await page.waitForSelector('.dv-tour:not([hidden])');
        assert.match(await page.locator('.dv-tour').textContent(), /Tour 1 of 6/);
        await page.locator('.dv-row[data-key="pos:p1"]').click();                   // the tour never blocks a click on the desk
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p1');
        await page.locator('.dv-tour button', {hasText: 'Next'}).click();
        await page.locator('.dv-tour button', {hasText: 'Next'}).click();
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-tour.png`)});
        await page.locator('.dv-tour button', {hasText: 'Skip'}).click();
        assert.equal(await page.locator('.dv-tour:not([hidden])').count(), 0);
        assert.equal(await page.evaluate(() => { try { return localStorage.getItem('mia.desk.tour'); } catch { return null; } }), 'desk-v2-tour-1');
        // T-389.12 Review: every section opens from existing endpoints; CSV kept; no chart until asked; desk keys inactive
        const chartReqs = () => requests.filter(r => /^\/api\/.*chart/.test(r) && !/catalogue/.test(r)).length;
        const charts0 = chartReqs();
        await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
        await page.waitForSelector('.dv-review:not([hidden]) .dv-rnav');
        assert.equal(await page.locator('.dv-desk').isVisible(), false);
        const sectionChecks = {summary: /available after 15:45/, outcomes: /T1 before stop.*SIMULATED/s, closed: /What happened|PARTLY CHECKED|RULES/, alerts: /stop hit.*SIMULATED stop/s, replay: /Load session from Kite/,
          test: /Run test replay.*Reference alerts reproduced/s, paper: /Triggered \(paper\)/, scanner: /SIMSTK1.*Breakout PDH/s, markets: /WATCH ONLY/, diagnostics: /READY.*SIMULATED condition|Signals today/s,
          operations: /Service performance|Session testing/, map: /Old layout.*Desk v2/s};
        for (const [id, re] of Object.entries(sectionChecks)) {
          await page.locator(`.dv-rnav button[data-section="${id}"]`).click();
          await page.waitForFunction(([sid, src]) => new RegExp(src, 's').test(document.querySelector(`.dv-rsec[data-section="${sid}"]`)?.textContent || ''), [id, re.source], {timeout: 8000})
            .catch(async () => { throw new Error(`Review › ${id}: ${(await page.locator('.dv-rsec').textContent()).slice(0, 300)}`); });
          if (['outcomes', 'alerts', 'operations'].includes(id)) await page.screenshot({path: path.join(SHOTS, `v2-${tag}-review-${id}.png`)});
        }
        // T-647: the closed-trade card shows the contract's gross / charges / net (not realised − charges), and a leg without
        // the contract says UNAVAILABLE with the reason; never a derived figure
        await page.locator('.dv-rnav button[data-section="closed"]').click();
        await page.waitForFunction(() => /SIMULATED NIFTY NOCONTRACT/.test(document.querySelector('.dv-rsec[data-section="closed"]')?.textContent || ''), null, {timeout: 8000})
          .catch(async () => { throw new Error(`T-647 Review › closed: ${(await page.locator('.dv-rsec[data-section="closed"]').textContent()).slice(0, 400)}`); });
        {
          const cards = page.locator('.dv-rsec[data-section="closed"] details.dv-ritem');
          const withC = cards.filter({hasText: 'SIMULATED NIFTY CONTRACT'}), noC = cards.filter({hasText: 'SIMULATED NIFTY NOCONTRACT'});
          const secText = async () => (await page.locator('.dv-rsec[data-section="closed"]').textContent()).slice(0, 600);
          assert.equal(await withC.count(), 1, `T-647 contract card: ${await secText()}`); assert.equal(await noC.count(), 1, `T-647 no-contract card: ${await secText()}`);
          assert.match(await withC.locator('summary').first().textContent(), /\+₹260\.00/, 'card head: the contract gross since entry, not realised 200');
          assert.match(await withC.locator('.dv-lead').first().textContent(), /₹230.*after charges/, `lead: the contract net ${await withC.locator('.dv-lead').first().textContent()}`);
          await withC.locator('details.dv-details > summary').click();
          assert.match(await withC.locator('.dv-kv').textContent(), /\+₹260\.00 gross \(your fills, FIFO\) − ₹30\.00 charges = \+₹230\.00 net · Tracker P&L contract \(TRACKER_PNL_CONTRACT_V1\), since entry/);
          assert.doesNotMatch(await withC.textContent(), /₹170|−₹30\.00 charges/, 'no naive realised − charges, no derived negative charges');
          await noC.locator('details.dv-details > summary').click();
          assert.match(await noC.locator('.dv-kv').textContent(), /net UNAVAILABLE: this Trade Tracker build sends no P&L contract \(T-620\); figure unknown/);
          assert.match(await noC.locator('summary').first().textContent(), /—/, 'no contract: no gross figure in the card head');
          await page.screenshot({path: path.join(SHOTS, `v2-${tag}-review-closed-t647.png`)});
        }
        await page.locator('.dv-rnav button[data-section="alerts"]').click();
        assert.match(await page.locator('.dv-rsec a', {hasText: 'Download CSV'}).getAttribute('href'), /\/api\/orchestrator\/alerts\/history\.csv\?date=\d{4}-\d{2}-\d{2}/);
        await page.keyboard.press('j');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), 'pos:p1', 'desk keys do nothing in Review');
        assert.equal(chartReqs(), charts0, 'opening Review starts no chart request');
        const ovr = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        const wideEls = ovr > 1 ? await page.evaluate(() => [...document.querySelectorAll('body *')].filter(n => n.getBoundingClientRect().right > innerWidth + 1 && n.offsetParent).slice(0, 6).map(n => `${n.tagName}.${n.className}`).concat([...document.querySelector('.dv-strip').children].map(n => `${n.className}=${Math.round(n.getBoundingClientRect().width)}:${n.textContent.slice(0, 40)}`))) : [];
        assert.ok(ovr <= 1, `${tag}: Review overflow ${ovr}px ${wideEls.join(' ')}`);
        await page.locator('.dv-viewseg button', {hasText: 'Desk'}).click();
        assert.equal(await page.locator('.dv-desk').isVisible(), true);
        // virtualisation: Ended today (T-612.4, was Done today) with 80 ended ideas renders a window only; the strip opens the fold
        await page.locator('.dv-stagebtn[data-stage="ended"]').click();
        await sleep(300);
        const done = await page.evaluate(() => ({rendered: document.querySelectorAll('.dv-lane[data-lane="ended"] .dv-row').length, virtual: document.querySelector('.dv-lane[data-lane="ended"] .dv-lanerows').classList.contains('is-virtual'),
          total: window.MIA_DESK_V2.model().lanes.find(l => l.id === 'ended').total}));
        assert.ok(done.total === 80 && done.virtual && done.rendered < 80, `virtualised Ended lane renders ${done.rendered} of ${done.total}`);
        measures[`${tag} Ended rows rendered of 80`] = done.rendered;
        // one /monitor request per poll period with two consumers (alerts-fx + desk v2), none while hidden
        const n0 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); document.dispatchEvent(new Event('visibilitychange')); });
        const pollStats = await page.evaluate(() => window.MIA_DESK_POLL.stats()['/api/orchestrator/monitor?mode=live&view=desk']);
        measures[`${tag} monitor subscribers`] = pollStats?.subscribers;
        await sleep(16500);
        const n1 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        measures[`${tag} /monitor requests while hidden 16.5 s`] = n1 - n0;
        await page.evaluate(() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => false}); document.dispatchEvent(new Event('visibilitychange')); });
        await sleep(16500);
        const n2 = requests.filter(r => r.startsWith('/api/orchestrator/monitor')).length;
        measures[`${tag} /monitor requests visible 16.5 s`] = n2 - n1;
        assert.ok(n2 - n1 <= 3, `${tag}: ${n2 - n1} /monitor requests in one 15 s period with ${pollStats?.subscribers} subscribers (expect 1 + the return refresh)`);
      } else {
        // phone: read-only cards, no write control rendered, Copy still offered, full-screen case file
        assert.equal(await page.locator('.dv-tabs').isVisible(), true);
        assert.equal(await page.locator('#desk-v2 button', {hasText: /^(Approve|Reject|Acknowledge|Snooze)/}).count(), 0, 'no write control on the phone');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-list.png`), fullPage: true});
        await page.locator('.dv-row[data-key="pos:p3"]').click();
        assert.equal(await page.locator('.dv-case').isVisible(), true);
        assert.equal(await page.locator('.dv-step[data-state="na"]').first().isVisible(), false, 'N/A steps hidden on the phone');
        assert.equal(await page.locator('.dv-case button', {hasText: 'Copy'}).count(), 1, 'Copy works on the phone');
        assert.equal(await page.locator('#desk-v2 button', {hasText: /^(Approve|Reject|Acknowledge|Snooze)/}).count(), 0);
        const ov = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(ov <= 1, `phone case file overflow ${ov}`);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-case.png`), fullPage: true});
        await page.locator('.dv-case button', {hasText: 'Back'}).click();
        await page.locator('.dv-tabs button', {hasText: 'Ideas'}).click();
        await page.locator('.dv-row[data-key="q:25100"]').click();
        assert.match(await page.locator('.dv-step[data-step="decision"]').textContent(), /Read-only here/);
        assert.equal(posts.length, 0, 'the phone never posts');
        // Review on the phone: read-only (no Run buttons that write), no horizontal scroll
        await page.locator('.dv-case button', {hasText: 'Back'}).click();
        await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
        await page.locator('.dv-rnav button[data-section="test"]').click();
        await page.waitForSelector('.dv-rsec[data-section="test"]');
        assert.equal(await page.locator('.dv-rsec button', {hasText: 'Run test replay'}).isDisabled(), true, 'no replay run from the phone');
        await page.locator('.dv-rnav button[data-section="closed"]').click();
        const rov = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert.ok(rov <= 1, `phone Review overflow ${rov}`);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-review.png`), fullPage: true});
        assert.equal(posts.length, 0, 'the phone never posts');
      }
      console.log(`[ok] ${tag}`);
      await ctx.close();
    });
    // 8 Oct 2026: the status strip stays one row at 1920 in every phase, not only in session: closing auction (index frozen,
    // 15:25 IST) and after the close (16:30 IST, session CLOSED). Fixed clocks, so this can never pass by the time of day.
    for (const [hm, mode] of [['15:25', 'LIVE'], ['16:30', 'CLOSED']]) C(`strip ${hm} ${mode}`, async () => {
      await fetchFixture(`/__fixture/session?mode=${mode}`);
      const ctx = await frozenContext({viewport: {width: 1920, height: 1080}, timezoneId: 'Asia/Kolkata'}, istAt(hm));
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`${hm}: ${e}`));
      await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-row');
      await sleep(1200);
      const strip = await stripFits(page);
      measures[`1920 strip at ${hm} ${mode}`] = strip;
      assert.equal(strip.rows, 1, `strip wraps at ${hm} ${mode}: ${JSON.stringify(strip)}`);
      // T-854 (owner 16 Oct: the sound controls moved into this strip): when the strip is full (Enable sound still shown),
      // ONLY the daily-budget pill may shorten (ellipsis), and its title carries the full figure; every other pill is never cut
      // T-882: the pill is the open risk now (no daily budget, no P&L figure)
      assert.deepEqual(strip.clipped.filter(t => !/^Open risk/.test(t)), [], `no other pill text is cut at ${hm}: ` + JSON.stringify(strip.widths));
      assert.match(await page.locator('.dv-strip .dv-budget').getAttribute('title') || '', /open risk/, `${hm}: the open-risk pill keeps its full text in its title`);
      if (mode === 'LIVE') assert.match(await page.locator('.dv-strip').textContent(), /frozen/, 'closing auction: index shown as frozen');
      else assert.match(await page.locator('.dv-phase').textContent(), /CLOSED/);
      if (mode === 'CLOSED') {   // 8 Oct 2026 (user decision): Today's summary is shown after 15:45 IST
        await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
        await page.locator('.dv-rnav button[data-section="summary"]').click();
        await page.waitForFunction(() => /Today's summary ·.*Alerts today.*Paper ideas by rank tier \(paper, UNPROVEN rules, gross; not your trades\).*Your trades today.*Advisory rules broken/s
          .test(document.querySelector('.dv-rsec[data-section="summary"]')?.textContent || ''), null, {timeout: 8000})
          .catch(async () => { throw new Error(`Review › summary at ${hm}: ${(await page.locator('.dv-rsec').textContent()).slice(0, 400)}`); });
        await page.screenshot({path: path.join(SHOTS, 'v2-1920-review-summary-1630.png')});
        await page.locator('.dv-viewseg button', {hasText: 'Desk'}).click();
      }
      await page.screenshot({path: path.join(SHOTS, `v2-1920-strip-${hm.replace(':', '')}.png`)});
      await ctx.close();
      console.log(`[ok] strip one row at ${hm} ${mode}`);
    await fetchFixture('/__fixture/session?mode=LIVE');
    });
C('T-586', async () => {
    // T-586: push instead of poll. (a) a 'change' new_idea frame on /api/orchestrator/events puts the new idea on the desk
    // within 2 s (the /monitor poll is 15 s away: before T-586 the desk ignored the stream and showed it only at the next
    // poll); the page holds ONE stream (trade-alarm.js and the desk share it, R-110). (b) with the stream down (503) the
    // poll still delivers the idea. SIMULATED fixture idea q:25350, page clock frozen at T0.
    {
      const MON = '/api/orchestrator/monitor?mode=live&view=desk';
      const fx = (page, q) => page.evaluate(q => fetch(q).then(r => r.json()), q);
      await fetchFixture('/__fixture/sse?mode=on');
      const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
      const page = await ctx.newPage();
      page.on('pageerror', e => errors.push(`t586: ${e}`));
      try {
        await page.goto(BASE, {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25100"]');
        const deadline = Date.now() + 10000;
        while ((await fx(page, '/__fixture/sse?mode=on')).open < 1 && Date.now() < deadline) await sleep(100);
        await sleep(300);
        const sse = await fx(page, '/__fixture/sse?mode=on');
        assert.equal(sse.open, 1, `one event stream for the page, not one per script (${JSON.stringify(sse)})`);
        assert.equal(await page.locator('.dv-row[data-key="q:25350"]').count(), 0);
        await page.evaluate(u => window.MIA_DESK_POLL.refreshNow(u), MON);      // the next /monitor poll is now 15 s away
        const t0 = Date.now();
        const pushed = await fx(page, '/__fixture/newidea?on=1&push=1');
        assert.equal(pushed.sent, 1);
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25350"]', {timeout: 2000})
          .catch(e => { throw new Error(`T-586: the new idea did not appear within 2 s of the change event (${e.message.split(/\r?\n/)[0]})`); });
        measures['T-586 new idea on screen after the change event (ms)'] = Date.now() - t0;
        const push = await page.evaluate(() => window.MIA_DESK_V2.push());
        assert.ok(push.changes >= 1 && push.refreshes >= 1, JSON.stringify(push));
        // (b) the stream goes down: the browser's reconnect gets 503 and the desk keeps polling at its normal cadence
        await fx(page, '/__fixture/newidea?on=0');
        await page.evaluate(u => window.MIA_DESK_POLL.refreshNow(u), MON);
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25350"]', {state: 'detached', timeout: 5000});
        await fx(page, '/__fixture/sse?mode=down');
        await page.waitForFunction(() => window.MIA_DESK_POLL.events.state() !== 'open', null, {timeout: 10000});
        const t1 = Date.now();
        await fx(page, '/__fixture/newidea?on=1');                               // no event: only the poll can deliver it
        await page.waitForSelector('#desk-v2 .dv-row[data-key="q:25350"]', {timeout: 20000});
        measures['T-586 stream down: new idea delivered by the poll (ms)'] = Date.now() - t1;
        assert.ok(Number(await page.evaluate(u => window.MIA_DESK_POLL.stats()[u].intervalMs, MON)) === 15000, 'the poll cadence is unchanged');
        await page.screenshot({path: path.join(SHOTS, 'v2-t586-push.png')});
      } finally {
        await fetchFixture('/__fixture/newidea?on=0'); await fetchFixture('/__fixture/sse?mode=off');
        await ctx.close();
      }
      console.log('[ok] T-586 change event refreshes within 2 s; poll fallback with the stream down');
    }
});
C('T-833', async () => {
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-833: ${e}`));
  const parent = BASE.replace('127.0.0.1', 'localhost');
  await page.goto(`${parent}__frame?src=${encodeURIComponent(BASE)}`, {waitUntil: 'domcontentloaded'});
  const frame = await (await page.waitForSelector('#f')).contentFrame();
  await frame.waitForSelector('#desk-v2 .dv-row');
  await frame.locator('.dv-viewseg button', {hasText: 'Review'}).click();
  await frame.locator('.dv-rnav button[data-section="outcomes"]').click();
  const ledgerLink = frame.locator('.dv-rtools a[href$="/paper-ledger"]');
  await ledgerLink.waitFor({state: 'visible'});
  assert.equal(await ledgerLink.textContent(), 'Paper ledger ↗');
  assert.equal(await ledgerLink.getAttribute('target'), '_top', 'the app page opens outside the Orchestrator frame');
  assert.equal(new URL(await ledgerLink.getAttribute('href')).origin, new URL(parent).origin, 'the link returns to the app origin');
  await ctx.close();
  console.log('[ok] T-833 Session outcomes links to the paper ledger');
});
C('T-590', async () => {
  // Starts from the fixture's default acks: the viewport cases ('1366x768', run before this one in part A) acknowledge
  // al-crit in the fixture's ack store, and with it acknowledged p3's alert box has no Acknowledge button (gate timeout).
  resetAcks(); posts.length = 0;
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-590: ${e}`));
  let releaseAck, releaseFailedAck, releaseSnooze, releaseDismiss, releaseApprove;
  const ackSeen = new Promise(resolve => { releaseAck = resolve; });
  const failedAckSeen = new Promise(resolve => { releaseFailedAck = resolve; });
  const snoozeSeen = new Promise(resolve => { releaseSnooze = resolve; });
  const dismissSeen = new Promise(resolve => { releaseDismiss = resolve; });
  const approveSeen = new Promise(resolve => { releaseApprove = resolve; });
  let ackRequest, failedAckRequest, snoozeRequest, approveRequest;
  const ackArrived = new Promise(resolve => { ackRequest = resolve; });
  const failedAckArrived = new Promise(resolve => { failedAckRequest = resolve; });
  const snoozeArrived = new Promise(resolve => { snoozeRequest = resolve; });
  let dismissRequest;
  const dismissArrived = new Promise(resolve => { dismissRequest = resolve; });
  const approveArrived = new Promise(resolve => { approveRequest = resolve; });
  await page.route('**/api/orchestrator/alerts/ack', async route => {
    const body = route.request().postDataJSON();
    if (body.key === 'al-act') { ackRequest(); await ackSeen; return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true})}); }
    if (body.key === 'al-crit') { failedAckRequest(); await failedAckSeen; return route.fulfill({status: 500, contentType: 'application/json', body: JSON.stringify({detail: 'SIMULATED unavailable'})}); }
    return route.continue();
  });
  await page.route('**/api/orchestrator/alerts/snooze', async route => {
    snoozeRequest(); await snoozeSeen;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true})});
  });
  await page.route('**/api/orchestrator/links/L1/skip**', async route => {
    dismissRequest(); await dismissSeen;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({state: 'SKIPPED'})});
  });
  await page.route('**/api/orchestrator/inbox/25100/approve**', async route => {
    approveRequest(); await approveSeen;
    return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({status: 'APPROVED', link: null})});
  });
  try {
    await page.goto(BASE, {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#desk-v2 .dv-row[data-key="pos:p5"]');
    await page.locator('.dv-row[data-key="pos:p5"]').click();
    const alertState = page.locator('.dv-factcard[data-step="alert"] .dv-faceacts .dv-state');
    await page.locator('.dv-factcard[data-step="alert"] .dv-faceacts button', {hasText: /^Snooze 5 min$/}).click();
    await snoozeArrived;
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.match(await alertState.textContent(), /Snoozed 5 min/, 'T-590 snooze is visible by the next frame before the server answers');
    releaseSnooze();

    await page.locator('.dv-factcard[data-step="alert"] .dv-faceacts button', {hasText: /^Acknowledge$/}).click();
    await ackArrived;
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.match(await page.locator('.dv-factcard[data-step="alert"]').textContent(), /ACKNOWLEDGED/, 'T-590 acknowledgement is visible by the next frame before the server answers');
    releaseAck();

    await page.locator('.dv-row[data-key="pos:p3"]').click();
    const failedCard = page.locator('.dv-factcard[data-step="alert"]');
    await page.locator('.dv-factcard[data-step="alert"] .dv-faceacts button', {hasText: /^Acknowledge$/}).click();
    await failedAckArrived;
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.match(await failedCard.textContent(), /ACKNOWLEDGED/, 'T-590 failed acknowledgement is shown optimistically before rollback');
    releaseFailedAck();
    await page.waitForFunction(() => /Acknowledge failed: SIMULATED unavailable/.test(document.querySelector('.dv-factcard[data-step="alert"] .dv-faceacts .dv-state')?.textContent || ''));
    assert.doesNotMatch(await failedCard.textContent(), /ACKNOWLEDGED/, 'T-590 the server error rolls the alert state back');
    assert.equal(await page.evaluate(() => window.MIA_ALERT_ACKS?.isAcked('al-crit')), false, 'T-590 a server error restores the unacknowledged state');

    await page.locator('.dv-row[data-key="wait:w1"]').click();
    page.once('dialog', dialog => dialog.accept());
    await page.locator('.dv-factcard[data-step="trade"] .dv-faceacts button', {hasText: /^Skip$/}).click();
    await dismissArrived;
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.match(await page.locator('.dv-factcard[data-step="trade"] .dv-faceacts .dv-state').textContent(), /skip · bookkeeping only/, 'T-590 dismissal is visible by the next frame before the server answers');
    releaseDismiss();

    await page.locator('.dv-row[data-key="q:25100"]').click();
    const decisionState = page.locator('.dv-hdec .dv-state');
    await page.locator('.dv-hdec button', {hasText: /^Track this trade$/}).click();
    await approveArrived;
    await page.evaluate(() => new Promise(requestAnimationFrame));
    assert.doesNotMatch(await decisionState.textContent(), /✓|APPROVED/, 'T-590 approval is not shown before the server answers');
    releaseApprove();
    await page.waitForFunction(() => /✓ APPROVED/.test(document.querySelector('.dv-step[data-step="decision"] .dv-state')?.textContent || ''));
  } finally {
    releaseAck(); releaseFailedAck(); releaseSnooze(); releaseDismiss(); releaseApprove();
    await ctx.close();
  }
  console.log('[ok] T-590 safe actions respond immediately and decisions wait for the server');
});
C('T-976', async () => {
  // T-976 (from T-973, IEX 107 PE on 16 Oct: 13 lots traded all day; the IDEA alert carried no liquidity facts and the open
  // leg showed only the LTP). Owner 22 Oct 2026 (docs/DECISIONS.md): a THIN entry is an entry card again: a gate BLOCK in
  // To decide, trackable with a written reason, that keeps its "hard to exit" line (item.hard_to_exit); its case file lists
  // every exit fact with its as-of; an open option leg shows its exit at the best bid with the basis. SIMULATED rows on
  // the fixture's /monitor, fixed clock. Old desk: the THIN card was WATCH ONLY under Watching with no Approve.
  // T-1334 / T-1341 (owner 22 Oct 13:45 / ~14:00): a thin-ONLY card arrives in queue.items with hard_to_exit.entry_alert
  // (server liquidity.thin_only) and sits in its own Hard to exit section (folded by default), chip HARD TO EXIT.
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-976: ${e}`));
  const facts = [['bid', 'Best bid', 2.25], ['ask', 'Best ask', 2.33], ['spread_pct', 'Spread', 3.49], ['volume_lots', 'Day volume', 2], ['oi_lots', 'Open interest', 48],
    ['minutes_since_last_trade', 'Since the last trade', 10.5]].map(([key, label, value]) => ({key, label, value, unit: '', as_of: iso(0.3), state: 'OK', reason: null,
    ...(key === 'minutes_since_last_trade' ? {last_trade_at: iso(10.8)} : {})}));
  const line = 'hard to exit: spread 3.49% above maximum 2%; volume 2 lots below minimum 100; open interest 48 lots below minimum 500';
  await page.route('**/api/orchestrator/monitor*', async route => {
    const body = await (await route.fetch()).json();
    const base = body.queue.items[1];
    body.queue.items = [...(body.queue.items || []), {...base, event_id: 'thin976', title: 'SIMULATED IEX OCT 107 PE', blocked_by: [],
      payload: {...base.payload, symbol: 'IEX', idea_id: 'i-thin976', price: 2.8, detail: {stop: 2.35, targets: [3.1]},
        contract: {tradingsymbol: 'IEX26OCT107PE', option_type: 'PE', lot_size: 4350, underlying: 'IEX', strike: 107, instrument_token: 7107, expiry: '2026-10-27', display_name: 'IEX OCT 107 PE'}},
      hard_to_exit: {code: 'LIQUIDITY_THIN', verdict: 'THIN', line, entry_alert: true},
      risk_gate: {verdict: 'BLOCK', checks: [{name: 'bid_ask_spread', status: 'FAIL'}, {name: 'option_volume', status: 'FAIL'}, {name: 'option_oi', status: 'FAIL'}],
        reasons: ['Bid-ask spread: spread 3.49% vs maximum 2%']},
      approval: {state: 'OVERRIDE', never: [], min_override_chars: 10},
      liquidity: {verdict: 'THIN', bid: 2.25, ask: 2.33, as_of: iso(0.3), lot_size: 4350, spread_pct: 3.49, volume_lots: 2, oi_lots: 48,
        reasons: ['spread 3.49% above maximum 2%'], limits: {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 500}, facts}}];
    const leg = body.active.find(r => r.key === 'p2');
    leg.exit_value = {basis: 'BEST_BID', price: leg.ltp - 0.5, ltp: leg.ltp, side: 'bid', as_of: iso(0.2), value: (leg.ltp - 0.5) * 65, vs_ltp: -0.5};
    leg.exit_liquidity = {facts};
    return route.fulfill({json: body});
  });
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    const thin = page.locator('.dv-row[data-key="q:thin976"]');
    const hardLane = page.locator('.dv-lane[data-lane="hardexit"]');
    await page.waitForSelector('#desk-v2 .dv-row[data-key^="pos:"]');
    await page.waitForFunction(() => /newest/.test(document.querySelector('.dv-lane[data-lane="hardexit"] .dv-lanetitle')?.textContent || ''));
    assert.equal(await hardLane.getAttribute('data-folded'), '1', 'T-1341: Hard to exit starts folded');
    await hardLane.locator('.dv-lanefold').click();
    await thin.waitFor({timeout: 10000});
    assert.equal(await hardLane.locator('.dv-row[data-key="q:thin976"]').count(), 1, 'T-1341: a thin-only card is in Hard to exit');
    assert.equal(await page.locator('.dv-lane[data-lane="approve"] .dv-row[data-key="q:thin976"]').count(), 0, 'T-1341: not mixed into To decide');
    assert.equal(await page.locator('.dv-lane[data-lane="watching"] .dv-row[data-key="q:thin976"]').count(), 0, 'no longer watch-only');
    assert.doesNotMatch(await thin.textContent(), /WATCH ONLY/);
    assert.doesNotMatch(await thin.textContent(), /GATE BLOCK/, 'T-1334: the chip says HARD TO EXIT, not GATE BLOCK');
    await thin.click();
    await page.waitForSelector('.dv-factcard[data-step="evidence"]');
    const ev = (await page.locator('.dv-factcard[data-step="evidence"]').innerText()).replace(/\s+/g, ' ');
    assert.match(ev, /Hard to exit/, `T-976 evidence: ${ev}`);
    for (const re of [/Exit bid 2\.25 · as of \d\d:/, /Exit ask 2\.33 · as of \d\d:/, /Exit spread 3\.5% of premium · as of/, /Exit volume 2 lots · as of/, /Exit OI 48 lots · as of/, /Last trade 11 min ago at \d\d:\d\d · as of \d\d:/]) {
      assert.match(ev, re, `T-976 exit fact ${re}: ${ev}`);
    }
    assert.equal(await page.locator('.dv-case button', {hasText: /Track anyway \(write a reason\)/}).count() > 0, true, 'owner 22 Oct: trackable with a written reason');
    assert.match((await page.locator('.dv-step[data-step="decision"]').innerText()).replace(/\s+/g, ' '), /Hard to exit: spread 3\.49% above maximum 2%/);
    await page.screenshot({path: path.join(SHOTS, 't976-thin-approvable-card.png')});
    const p2 = page.locator('.dv-row[data-key="pos:p2"]');
    assert.match(await p2.textContent(), /exit bid /, 'T-976: the open leg row shows its exit at the best bid');
    await p2.click();
    await page.waitForFunction(() => /Exit value/.test(document.querySelector('.dv-factcard[data-step="risk"]')?.innerText || ''));
    const risk = (await page.locator('.dv-factcard[data-step="risk"]').innerText()).replace(/\s+/g, ' ');
    assert.match(risk, /Exit value best bid [\d.]+ · LTP [\d.]+ · as of \d\d:/, `T-976 position: ${risk}`);
  } finally {
    await ctx.close();
  }
  console.log('[ok] T-976 THIN card is approvable with a reason, keeps its hard-to-exit line and exit facts; open leg valued at the best bid');
});
C('T-911', async () => {
  // T-911 (one alert service): every alert on /monitor carries the server's alert_key (sha256(kind|subject|session)); the
  // Desk's groups, its Acknowledge and alerts-fx's effects (the app shell imports the same file) all key on it, and the
  // stale-price check comes from the server (alerts_derived), not from the browser. Old desk: the group was keyed on its
  // first event id (al-act), alerts-fx on each event id, and the stale check was d:<pos>:STALE in the browser only.
  // SIMULATED rows on the fixture's /monitor, fixed clock.
  resetAcks(); posts.length = 0;
  const A = 'a911'.repeat(6), B = 'b911'.repeat(6), S = 'c911'.repeat(6);
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-911: ${e}`));
  await page.route('**/api/orchestrator/monitor*', async route => {
    const body = await (await route.fetch()).json();
    body.alerts = body.alerts.map(a => a.event_id === 'al-crit' ? {...a, alert_id: A, alert_key: A, reports: 1}
      : a.event_id === 'al-act' ? {...a, alert_id: B, alert_key: B, reports: 3} : a);
    const p2 = body.active.find(r => r.key === 'p2');
    Object.assign(p2, {quote_stale: true, quote_age_seconds: 200});
    body.alerts_derived = [{alert_id: S, alert_key: S, kind: 'QUOTE_STALE', event_type: 'QUOTE_STALE', severity: 'action', state: 'FIRING', acked: false,
      fire_no: 1, position_id: 'p2', tradingsymbol: p2.tradingsymbol, title: p2.name, detail: {quote_age_seconds: 200}}];
    return route.fulfill({json: body});
  });
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#desk-v2 .dv-row[data-key="pos:p5"]');
    await page.waitForFunction(ids => { const live = (window.MIA_ALERT_FX?.active?.() || []).map(e => e.id); return ids.every(i => live.includes(i)); }, [A, S], {timeout: 20000});
    const live = await page.evaluate(() => window.MIA_ALERT_FX.active().map(e => e.id));
    assert.ok(!live.includes('al-crit') && !live.some(i => /^d:/.test(i)), `T-911 alerts-fx keys on the alert keys only: ${JSON.stringify(live)}`);
    // the action alert of p5: one group (the service's report count), acknowledged by its alert key
    await page.locator('.dv-row[data-key="pos:p5"]').click();
    await page.locator('.dv-factcard[data-step="alert"] .dv-faceacts button', {hasText: /^Acknowledge$/}).click();
    await page.waitForFunction(() => /ACKNOWLEDGED/.test(document.querySelector('.dv-factcard[data-step="alert"]')?.textContent || ''));
    const acks = posts.filter(p => p.path.endsWith('/alerts/ack'));
    assert.deepEqual(acks.map(p => p.key), [B], `T-911 the desk acknowledges the alert key: ${JSON.stringify(acks)}`);
    await page.evaluate(() => window.MIA_ALERT_ACKS.refresh());
    assert.equal(await page.evaluate(k => window.MIA_ALERT_ACKS.isAcked(k), B), true, 'T-911 the server state is read back under the same key');
    // the CRITICAL stop of p3: the desk's Acknowledge posts the alert key once (alerts-fx shares it: no second post)
    await page.locator('.dv-row[data-key="pos:p3"]').click();
    await page.locator('.dv-factcard[data-step="alert"] .dv-faceacts button', {hasText: /^Acknowledge$/}).click();
    await page.waitForFunction(() => /ACKNOWLEDGED/.test(document.querySelector('.dv-factcard[data-step="alert"]')?.textContent || ''));
    const keys = posts.filter(p => p.path.endsWith('/alerts/ack')).map(p => p.key);
    assert.deepEqual(keys, [B, A], `T-911 one acknowledgement per alert key: ${JSON.stringify(keys)}`);
    await page.screenshot({path: path.join(SHOTS, 't911-alert-keys.png')});
  } finally {
    await ctx.close();
    resetAcks();
  }
  console.log('[ok] T-911 desk, alerts-fx and acknowledgements share the service alert keys; the stale check is server-side');
});
C('throwaway Orchestrator', async () => {
    // Optional: the same page against a THROWAWAY Orchestrator (temp DB, no Kite; see tests/e2e/run-smoke.sh for how one is
    // started). Every script is served through the real allow-list and every Review section opens on the real endpoints.
    if (process.env.ORCH_URL) {
      const real = process.env.ORCH_URL.replace(/\/$/, '');
      assert.doesNotMatch(real, /:8001$/, 'never the live Orchestrator');
      const page = await (await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'})).newPage();
      page.on('pageerror', e => errors.push(`orch: ${e}`));
      const writes = [];
      page.on('request', r => { if (r.method() !== 'GET' && !/alerts\/history\/marks/.test(r.url())) writes.push(`${r.method()} ${r.url()}`); });
      await page.goto(`${real}/?desk=v2`, {waitUntil: 'domcontentloaded'});
      await page.waitForSelector('#desk-v2 .dv-lane');
      assert.equal(await page.evaluate(() => Boolean(window.MIA_DESK_REVIEW && window.MIA_DESK_TOUR)), true, 'desk-review.js and desk-tour.js served by the allow-list');
      await page.screenshot({path: path.join(SHOTS, 'v2-orch-load.png')});
      measures['orch tour on load (outside the session it is offered once)'] = await page.locator('.dv-tour:not([hidden])').count();
      await page.locator('.dv-viewseg button', {hasText: 'Review'}).click({timeout: 5000});
      for (const id of ['summary', 'outcomes', 'closed', 'alerts', 'replay', 'test', 'paper', 'scanner', 'markets', 'diagnostics', 'operations', 'map']) {
        await page.locator(`.dv-rnav button[data-section="${id}"]`).click();
        await sleep(700);
        measures[`orch Review ${id}`] = (await page.locator('.dv-rsec').textContent()).replace(/\s+/g, ' ').slice(0, 90);
      }
      await page.screenshot({path: path.join(SHOTS, 'v2-orch-review-map.png')});
      await page.locator('.dv-viewseg button', {hasText: 'Desk'}).click();
      await page.screenshot({path: path.join(SHOTS, 'v2-orch-desk.png')});
      assert.deepEqual(writes, [], 'opening the desk and every Review section writes nothing');
      await page.context().close();
      console.log('[ok] throwaway Orchestrator');
    }
});

// Runs the named cases in their registered (pre-split) order, then the page-error / external-request checks of the run.
async function run(part, names) {
  const known = CASES.map(c => c.name);
  const unknown = names.filter(n => !known.includes(n)), dup = names.filter((n, i) => names.indexOf(n) !== i);
  assert.deepEqual([unknown, dup], [[], []], `${part}: unknown or repeated case names`);
  ({server, posts, requests, detailCalls, resetAcks} = createServer());
  const {chromium} = require(PW);
  fs.mkdirSync(SHOTS, {recursive: true});
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  BASE = `http://127.0.0.1:${server.address().port}/`;
  fetchFixture = p => new Promise(r => http.get(BASE + p.replace(/^\//, ''), res => { res.resume(); res.on('end', r); }));
  browser = await chromium.launch({headless: true});
  try {
    for (const c of CASES.filter(c => names.includes(c.name))) {
      const t = Date.now();
      await c.fn();
      console.log(`[case] ${c.name} ${((Date.now() - t) / 1000).toFixed(1)} s`);
    }
    assert.deepEqual(errors, [], 'page errors: ' + errors.join('\n'));
    assert.deepEqual(external, [], 'no external requests');
    console.log('measures:', JSON.stringify(measures));
    console.log(`${part}: all assertions passed (${names.length} cases); screenshots in ${SHOTS}`);
  } finally { await browser.close(); server.close(); }
}
C('T-1026', async () => {
  // T-1026 (owner 18 Oct): desk v2 switched off the old dashboard poll, so the strip copied never-filled header fields and
  // NIFTY / BANKNIFTY read '—' all day. They now come from today's plan (fixture: market closed, last session's values).
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-1026: ${e}`));
  await page.route('**/api/orchestrator/premarket-plan*', async route => {
    const body = await (await route.fetch()).json().catch(() => ({}));
    body.backdrop = {...(body.backdrop || {}), indices: {
      NIFTY: {symbol: 'NIFTY', spot: 23146.15, pdc: 22997.35, source: 'KITE_CLOSED', as_of: '2026-10-16T15:30:00+05:30', stale: true},
      BANKNIFTY: {symbol: 'BANKNIFTY', spot: 55844, pdc: 55810.5, source: 'KITE_CLOSED', as_of: '2026-10-16T15:30:00+05:30', stale: true}}};
    return route.fulfill({json: body});
  });
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.waitForFunction(() => /23,146\.15/.test(document.querySelector('#desk-v2 .dv-strip')?.textContent || ''), null, {timeout: 20000});
    const strip = await page.evaluate(() => [...document.querySelectorAll('#desk-v2 .dv-strip .dv-q')].slice(0, 2)
      .map(q => ({text: q.textContent, closed: q.dataset.closed, title: q.title})));
    assert.match(strip[0].text, /NIFTY23,146\.15\+148\.80 closed/, `T-1026 NIFTY shows the last close: ${JSON.stringify(strip[0])}`);
    assert.match(strip[1].text, /BANKNIFTY55,844(\.00)?\+33\.50 closed/, `T-1026 BANKNIFTY shows the last close: ${JSON.stringify(strip[1])}`);
    assert.ok(strip.every(q => q.closed === '1' && /market closed/.test(q.title) && /KITE_CLOSED/.test(q.title)), `T-1026 closed values are labelled: ${JSON.stringify(strip)}`);
  } finally { await ctx.close(); }
});

C('T-1054', async () => {
  // T-1054 (owner 18 Oct: "Desk is not showing any past ideas... are we hiding the results where stop loss was hit?"): the
  // Ended lane's day picker shows an earlier day's ideas and how each ended; a stop is a row like a win. Fixture ideas.
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-1054: ${e}`));
  const asked = [];
  let day = '';   // the previous weekday (the fixture clock is today's date)
  const ev = (type, hm) => ({type, at: `${day}T${hm}:00+05:30`});
  await page.route(u => u.pathname.endsWith('/api/orchestrator/ideas') && u.searchParams.has('session'), route => {
    asked.push(new URL(route.request().url()).searchParams.get('session'));
    return route.fulfill({json: {items: [
      {idea_id: 'p-win', symbol: 'JINDALSAW', kind: 'EQUITY', status: 'CLOSED', entry: 210, stop: 204, targets: [222], events: [ev('NEW_IDEA', '09:45'), ev('TARGET_HIT', '11:45')], approval: {inbox_status: 'PENDING_APPROVAL'}},
      {idea_id: 'p-loss', symbol: 'APOLLO', kind: 'EQUITY', status: 'CLOSED', entry: 433.1, stop: 409.2, targets: [445.05], events: [ev('NEW_IDEA', '09:30'), ev('STOP_HIT', '12:10')], approval: {inbox_status: null}},
    ]}});
  });
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    const pick = page.locator('#desk-v2 .dv-lane[data-lane="ended"] .dv-endday');
    await pick.waitFor({timeout: 20000});
    const options = await pick.locator('option').evaluateAll(os => os.map(o => o.value));
    assert.equal(options[0], '', `T-1054 Today first: ${options}`);
    day = options[1];
    assert.match(day, /^\d{4}-\d{2}-\d{2}$/, `T-1054 an earlier weekday is offered: ${options}`);
    await pick.selectOption(day);
    const lane = page.locator('#desk-v2 .dv-lane[data-lane="ended"]');
    await page.waitForFunction(() => /APOLLO/.test(document.querySelector('#desk-v2 .dv-lane[data-lane="ended"]')?.textContent || ''), null, {timeout: 10000})
      .catch(async e => { throw new Error(`${e.message} | asked ${asked} | lane: ${(await lane.textContent()).slice(0, 300)}`); });
    const text = await lane.textContent();
    assert.deepEqual(asked, [day], `T-1054 the picked day is read once: ${asked}`);
    assert.equal(await lane.locator('[data-testid="ended-summary"]').textContent(), '1 target · 1 stopped', 'T-1054 the results line counts wins and stops, results first');
    const head = await lane.locator('.dv-lanehead').evaluate(h => ({h: h.getBoundingClientRect().height, t: h.querySelector('.dv-lanetitle').textContent}));
    assert.ok(head.t === 'Ended' && head.h <= 30, `owner 19 Oct: the head stays one short line, never over the rows: ${JSON.stringify(head)}`);
    assert.match(text, /STOPPED/, 'T-1054 the stop is a row');
    assert.match(text, /held out of the alerts/, 'T-1054 an idea held out of the alerts is labelled');
    assert.equal(await lane.getAttribute('data-folded'), '0', 'T-1054 picking a day unfolds the lane');
  } finally { await ctx.close(); }
});

C('T-1059', async () => {
  // T-1059 / T-1062 (owner 19 Oct, from the friend's audit ledger): Review > Results by day rows show entry -> exit time and
  // how long, the best move, and open the moment (an index option in Price vs OI at the entry minute). SIMULATED rows.
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-1059: ${e}`));
  await page.route(u => u.pathname.endsWith('/api/orchestrator/session-outcomes'), route => route.fulfill({json: {session: '2026-10-16', as_of: '2026-10-16T10:30:00Z', note: 'SIMULATED',
    summary: {counts: {triggered: 2, t1_before_stop: 1, stop_first: 1, entered: 2}, win_rate: 0.5, by_family: {}, by_reason: {}},
    items: [
      {idea_id: 'r0', symbol: 'FORCEMOT', tradingsymbol: 'FORCEMOT26OCT17750CE', family: 'STAGED_BREAKOUT', entry: 0, stop: 0, targets: [], outcome: 'NOT_ENTERED',
       triggered_at: '2026-10-16 09:20:00+05:30', provenance: 'LIVE'},
      {idea_id: 'r1', symbol: 'NIFTY', tradingsymbol: 'NIFTY26O2023150CE', strike: 23150, option_type: 'CE', family: 'STAGED_BREAKOUT', entry: 120, stop: 100, targets: [140],
       outcome: 'T1_BEFORE_STOP', entry_at: '2026-10-16T10:15:00+05:30', exit_at: '2026-10-16T10:45:00+05:30', minutes_to_outcome: 30, mfe_r: 1.2, r_multiple: 0, provenance: 'LIVE'},
      {idea_id: 'r2', symbol: 'IRFC', tradingsymbol: null, family: 'PULLBACK', entry: 77.69, stop: 80.4, targets: [75.75], outcome: 'STOP_FIRST',
       entry_at: '2026-10-16T09:30:00+05:30', exit_at: '2026-10-16T11:00:00+05:30', minutes_to_outcome: 90, r_multiple: -1, provenance: 'LIVE'}]}}));
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.locator('.dv-viewseg button', {hasText: 'Review'}).click({timeout: 20000});
    const nav = page.locator('.dv-rnav button[data-section="outcomes"]');
    assert.match(await nav.textContent(), /Results by day/, 'T-1059 the section is named Results by day');
    await nav.click();
    const sec = page.locator('.dv-rsec[data-section="outcomes"]');
    await page.waitForFunction(() => /IRFC/.test(document.querySelector('.dv-rsec[data-section="outcomes"]')?.textContent || ''), null, {timeout: 10000});
    const rows = await sec.locator('details.dv-ritem > summary').evaluateAll(s => s.map(x => ({text: x.textContent, href: x.querySelector('a.dv-link')?.getAttribute('href')})));
    const nifty = rows.find(r => /NIFTY26O2023150CE/.test(r.text)), irfc = rows.find(r => /IRFC/.test(r.text));
    assert.match(nifty.text, /10:15 → 10:45 30 min/, `T-1059 entry -> exit and duration: ${nifty.text}`);
    assert.match(nifty.text, /best \+1\.20 R/, 'T-1059 the best move is on the row');
    assert.match(nifty.href, /^\/market-insight\?view=pvo&index=NIFTY&date=2026-10-16&strike=23150CE&at=10%3A15$/, `T-1062 index option -> Price vs OI: ${nifty.href}`);
    assert.match(irfc.text, /09:30 → 11:00 1 h 30 min/, 'T-1059 a stop row shows its times too');
    assert.match(irfc.href, /^\/chart\?symbol=IRFC&kind=stock&.*entry=77\.69/, `T-1059 a stock idea -> its chart with levels: ${irfc.href}`);
    // owner 19 Oct: traded ideas lead; never-entered ideas fold into one line at the end
    const order = await sec.locator('.dv-rlist > details.dv-ritem > summary strong').allTextContents();
    assert.deepEqual(order.slice(0, 2), ['NIFTY26O2023150CE', 'IRFC'], `traded ideas lead: ${order}`);
    const fold = sec.locator('[data-testid="never-entered"]');
    assert.match(await fold.locator(':scope > summary').textContent(), /^1 idea never reached an entry/, 'never-entered ideas fold into one line');
    assert.match(await fold.textContent(), /levels set at entry/, 'no 0.00 / 0.00 levels for an idea that never entered');
  } finally { await ctx.close(); }
});

C('T-1060', async () => {
  // T-1060 (owner 19 Oct, from the friend's decision matrix): Review > Why no alert, one row per idea family with ideas,
  // alerts, what held the rest back and the backtest gate. SIMULATED rows.
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-1060: ${e}`));
  await page.route(u => u.pathname.endsWith('/api/orchestrator/ideas/why-quiet'), route => route.fulfill({json: {session: '2026-10-16', state: 'OK', as_of: '2026-10-16T15:40:00+05:30', basis: 'SIMULATED',
    families: [
      {family: 'BREAKOUT', ideas: 20, alerted: 13, held: 7, held_by: {min_score: 7}, gate: null, verdict: '13 alerted; 7 held back (7 score below the minimum)'},
      {family: 'PULLBACK', ideas: 5, alerted: 0, held: 4, held_by: {min_score: 4}, gate: {verdict: 'HOLD', code: 'REGIME_INELIGIBLE', mode: 'shadow'},
       gate_text: "not proven in today's market type · shown only, not blocking", verdict: 'Nothing alerted: 4 held back (4 score below the minimum)'}]}}));
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.locator('.dv-viewseg button', {hasText: 'Review'}).click({timeout: 20000});
    await page.locator('.dv-rnav button[data-section="quiet"]', {hasText: 'Why no alert'}).click();
    const table = page.locator('.dv-rsec[data-section="quiet"] [data-testid="why-quiet"]');
    await table.waitFor({timeout: 10000});
    const pull = await table.locator('tr[data-family="PULLBACK"]').textContent();
    assert.match(pull, /Pullback.*5.*0.*4.*not proven in today's market type · shown only, not blocking.*Nothing alerted: 4 held back/si, `T-1060 the quiet family says why in plain words: ${pull}`);
    assert.match(await table.locator('tr[data-family="BREAKOUT"]').textContent(), /13 alerted; 7 held back/, 'T-1060 an active family shows alerts and held-back counts');
  } finally { await ctx.close(); }
});

C('T-1061', async () => {
  // T-1061 (owner 19 Oct, from the friend's confluence radar): the case file of an idea with a stored setup score shows
  // the score and each part as a bar. Fixture ideas get SIMULATED parts.
  const ctx = await frozenContext({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(`T-1061: ${e}`));
  const parts = {total: 72.3, basis: 'ideas.yaml equity.setup_score (UNCALIBRATED weights)', parts: [
    {id: 'volume', label: 'Volume pace', points: 20, max: 30}, {id: 'trend', label: 'EMA20 > 50 > 200 in the trade direction', points: 25, max: 25},
    {id: 'rsi', label: 'RSI near its centre', points: 11.3, max: 15}, {id: 'proximity', label: 'Close to the trigger', points: 12, max: 20},
    {id: 'extreme', label: 'Near the long high', points: 4, max: 10}]};
  await page.route(u => u.pathname.endsWith('/api/orchestrator/ideas') && !u.searchParams.has('session'), async route => {
    const body = await (await route.fetch()).json().catch(() => ({items: []}));
    const base = (body.items || []).length ? body.items : ['i-w1', 'i-25100', 'i-25150', 'i-25200', 'i-25250']   // the fixture's queue / waiting ideas
      .map(id => ({idea_id: id, status: 'ACTIVE', symbol: 'NIFTY', kind: 'OPTION', events: []}));
    body.items = base.map(i => ({...i, score: 72.3, score_parts: parts}));
    return route.fulfill({json: body});
  });
  try {
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await page.waitForSelector('#desk-v2 .dv-row', {timeout: 60000});
    const keys = await page.$$eval('#desk-v2 .dv-lane[data-lane="approve"] .dv-row, #desk-v2 .dv-lane[data-lane="waiting"] .dv-row', rs => rs.map(r => r.dataset.key || ''));
    let shown = false;
    for (const key of keys.slice(0, 8)) {
      await page.locator(`#desk-v2 .dv-row[data-key="${key}"]`).first().click();
      if (await page.locator('[data-testid="score-card"]').first().isVisible().catch(() => false)) { shown = true; break; }
    }
    assert.ok(shown, `T-1061 an idea's case file shows the score card (rows: ${keys.slice(0, 8)})`);
    const card = page.locator('[data-testid="score-card"]').first();
    assert.match(await card.textContent(), /Score 72\.3 \/ 100 · how it is made.*Volume pace.*20\.0 \/ 30.*UNCALIBRATED/s, 'T-1061 the parts and the basis are named');
    assert.equal(await card.locator('.dv-scorerow').count(), 5, 'T-1061 one bar per part');
  } finally { await ctx.close(); }
});

module.exports = {caseNames: () => CASES.map(c => c.name), run};
if (require.main === module) {   // node tests/e2e/desk-v2-cases.cjs --list: the registered names (the T-883 guard reads them)
  if (process.argv.includes('--list')) console.log(JSON.stringify(CASES.map(c => c.name)));
  else { console.error('run a part: node tests/e2e/desk-v2-a-ui.cjs (b, c)'); process.exit(2); }
}
