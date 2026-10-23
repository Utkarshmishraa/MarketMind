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
    {   // T-546 (BLOCKER, user 9 Oct ~13:10: "the entire section of idea details are getting hidden below half the screen")
      // as redesigned by T-1348 (owner 22 Oct: one left column; the header two lines): at 1200 px and wider the list on the
      // left and the wide case file beside it, starting at the top under the header rows; no page scroll; 1180 px and the
      // phone stay stacked. A click (or Enter) on a card loads it into the centre with its header and decision on screen.
      for (const vp of [{width: 1366, height: 768}, {width: 1673, height: 908}, {width: 1920, height: 1080}, {width: 1180, height: 900}, {width: 390, height: 844}]) {
        const tag = `T-546 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`layout ${tag}: ${e}`));
        await page.addInitScript(() => {
          window.__cls2 = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls2 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row', {state: 'attached'});
        await fetchFixture('/__fixture/flood?on=1');   // the alerts on no row: a header chip (T-1348), never an extra line
        await page.evaluate(() => window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'));
        await sleep(600);
        const geo = () => page.evaluate(() => {
          const R = s => { const n = document.querySelector(s); if (!n) return null; const r = n.getBoundingClientRect(); return {l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height)}; };
          return {three: document.getElementById('desk-v2').classList.contains('dv-3col'), list: R('.dv-listcol'), strip: R('.dv-strip'),
            kase: R('.dv-case'), right: R('.dv-right'), head: R('.dv-case .dv-casehead'), why: R('.dv-case .dv-why'), decbar: R('.dv-case .dv-hdec'), flow: R('.dv-case .dv-casebody'),
            ih: innerHeight, iw: innerWidth, ov: document.documentElement.scrollWidth - innerWidth, docH: document.documentElement.scrollHeight,
            inRight: right => true, hdrInRight: document.querySelector('.dv-right').contains(document.querySelector('.dv-hdrrow')),
            alerts: R('.dv-alertbar'), alertsOutside: ['.dv-fxbanners', '.dv-banners'].every(s => document.querySelector('.dv-alertbar').contains(document.querySelector(s))),
            hdrAboveList: document.querySelector('.dv-hdrrow').getBoundingClientRect().bottom <= document.querySelector('.dv-listcol').getBoundingClientRect().top + 1};
        });
        const g = await geo();
        console.log(`[layout ${tag}] ${JSON.stringify({three: g.three, list: g.list, kase: g.kase, right: g.right, docH: g.docH})}`);
        assert.ok(g.ov <= 1, `${tag}: no horizontal scroll (${g.ov}px)`);
        if (vp.width >= 1200) {
          assert.equal(g.three, true, `${tag}: the wide desk layout`);
          assert.ok(g.list.r <= g.kase.l && g.list.r <= g.right.l, `${tag}: list | centre side by side ${JSON.stringify({list: g.list, kase: g.kase, right: g.right})}`);
          assert.ok(Math.abs(g.right.l - g.kase.l) <= 1 && Math.abs(g.right.r - g.kase.r) <= 1 && g.right.b <= g.kase.t, `${tag}: the header rows sit above the case file, same width ${JSON.stringify({right: g.right, kase: g.kase})}`);
          assert.ok(g.kase.r >= g.iw - 16, `${tag}: no third column: the case file runs to the right edge (${g.kase.r} of ${g.iw})`);
          for (const [k, r] of Object.entries({list: g.list, kase: g.kase})) assert.ok(r.b <= g.ih && r.b >= g.ih - 16, `${tag}: ${k} runs to the bottom of the viewport ${JSON.stringify(r)}`);
          assert.ok(g.kase.w > g.list.w, `${tag}: the case file is the wide column (${g.kase.w} vs list ${g.list.w})`);
          assert.ok(g.docH <= g.ih + 2, `${tag}: no page-level vertical scroll (document ${g.docH}, viewport ${g.ih})`);
          assert.ok(g.hdrInRight && g.alertsOutside, `${tag}: the header rows stay above the case; urgent banners have their full-width row`);
          assert.equal(await page.locator('.dv-loosechip:not([hidden])').count(), 1, `${tag}: the flood / alerts on no row are one header chip (T-1348)`);
          if (vp.width === 1920) { const sf = await stripFits(page); assert.equal(sf.rows, 1, `1920: strip one row ${JSON.stringify(sf)}`); }
          const mineKey = await page.evaluate(() => document.querySelector('.dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp)')?.dataset.key);
          assert.ok(mineKey, `${tag}: a My-trades row exists in the fixture`);
          for (const [what, act, wantKey, approve] of [
            ['To-approve row', async () => { await page.locator('.dv-row[data-key="q:25100"]').scrollIntoViewIfNeeded(); await page.locator('.dv-row[data-key="q:25100"]').click(); }, 'q:25100', true],
            ['My-trades row', () => page.locator(`.dv-row[data-key="${mineKey}"]`).click(), mineKey, false],
            ['My-trades row (Enter)', async () => { await page.locator(`.dv-row[data-key="${mineKey}"]`).focus(); await page.keyboard.press('Enter'); }, mineKey, false]]) {
            await act();
            await page.waitForFunction(k => window.MIA_DESK_V2.state.selected === k && document.querySelector('.dv-case .dv-casehead'), wantKey);
            await sleep(150);
            const c = await geo();
            assert.ok(c.head.t >= c.kase.t && c.head.t <= c.kase.t + 2 && c.head.b <= c.ih, `${tag}: ${what}: the case header is at the top of the centre ${JSON.stringify({head: c.head, kase: c.kase})}`);
            if (c.why) assert.ok(c.why.b <= c.ih && c.why.t >= c.kase.t, `${tag}: ${what}: "Why am I seeing this" visible ${JSON.stringify(c.why)}`);
            assert.ok(c.flow.t < c.ih - 60, `${tag}: ${what}: the case cards start on screen (${c.flow.t})`);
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
          }
          // T-886 / T-524: THREE stacked URGENT/CRITICAL banners on the shortest desk screen: the case header and the Approve /
          // Reject bar stay inside the viewport and the page never grows
          await page.locator('.dv-row[data-key="q:25100"]').scrollIntoViewIfNeeded();
          await page.locator('.dv-row[data-key="q:25100"]').click();
          await page.waitForFunction(() => window.MIA_DESK_V2.state.selected === 'q:25100');
          const before = (await geo()).head;
          await page.evaluate(() => { for (let i = 0; i < 3; i += 1) { const b = document.createElement('div'); b.className = 'dv-banner is-crit t546-urgent'; b.textContent = `URGENT ${i + 1} (SIMULATED test banner: stop hit on a SIMULATED position, check your broker app)`; document.getElementById('dv-fxbanners').appendChild(b); } });
          await sleep(100);
          const after = await geo();
          assert.ok(after.head.t >= before.t && after.head.b <= after.ih && after.docH <= after.ih + 2, `${tag}: three URGENT banners remain visible above an on-screen case header without page scroll (${before.t} -> ${after.head.t}, doc ${after.docH})`);
          const ap524 = await page.locator('.dv-case .dv-hdec button', {hasText: /^Track this trade$/}).boundingBox(), rj524 = await page.locator('.dv-case .dv-hdec button', {hasText: /^Reject/}).first().boundingBox();
          assert.ok(ap524 && rj524 && [ap524, rj524].every(b => b.y >= after.kase.t && b.y + b.height <= after.ih), `${tag}: T-524 Approve / Reject visible with three banners ${JSON.stringify({ap524, rj524})}`);
          await page.evaluate(() => document.querySelectorAll('.t546-urgent').forEach(n => n.remove()));
          // CLS 0 across polls (ages and alert lines change on every poll)
          await page.mouse.move(vp.width - 5, vp.height - 5);
          await page.evaluate(() => { window.__cls2 = 0; });
          for (let i = 0; i < 10; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
          await sleep(300);
          const cls2 = await page.evaluate(() => window.__cls2);
          assert.ok(cls2 < 0.001, `${tag}: CLS ${cls2} across polls (list + case file)`);
          measures[`${tag} CLS`] = cls2;
          if (vp.width === 1673) await page.screenshot({path: path.join(SHOTS, 'desk-layout-1673-idea.png')});
        } else {
          assert.equal(g.three, false, `${tag}: stacked layout below 1200 px`);
          assert.ok(g.hdrAboveList, `${tag}: the header rows come first, then the list (the stacked order)`);
        }
        if (vp.width !== 1180) await page.screenshot({path: path.join(SHOTS, `desk-layout-${vp.width}.png`), fullPage: vp.width <= 700});
        await fetchFixture('/__fixture/flood?on=0');
        await ctx.close();
      }
      console.log('[ok] T-546 / T-846 / T-1348 one list + wide case file');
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
            // T-1359: the plain-words and money cards lead the grid; the step cards follow (the More card is not a step)
            return {kase, head, ticket, ih: innerHeight, cards: [...document.querySelectorAll('.dv-case .dv-factcard[data-step]')].map(n => n.dataset.step).filter(s => !['plain', 'money'].includes(s)),
              want: steps.filter(s => !s.na && (s.lines.length || s.actions.length)).map(s => s.id),
              // T-891 (b): an Idea level the ticket shows large (SL / T1 / T2) is named on the ticket's levels row instead of the card
              missing: steps.filter(s => !s.na).flatMap(s => s.lines.filter(l => !document.querySelector(`.dv-factcard[data-step="${s.id}"] [data-key="${CSS.escape(l.k)}"]`) && !(s.id === 'idea' && (document.querySelector('.dv-ticket .dv-levels')?.dataset.keys || '').split('|').includes(l.k))).map(l => `${s.id}:${l.k}`)),
              cols: Number(document.querySelector('.dv-case .dv-casebody')?.dataset.cols), caseW: kase.w,
              factsTop: R(document.querySelector('.dv-case .dv-facts')).t,
              dec: [...document.querySelectorAll('.dv-case .dv-hdec button')].map(b => ({label: b.textContent, ...R(b)})),
              small: [...document.querySelectorAll('.dv-case .dv-factcard *, .dv-case .dv-ticket *')].filter(n => n.offsetParent && n.childNodes.length && [...n.childNodes].some(c => c.nodeType === 3 && c.textContent.trim()) && parseFloat(getComputedStyle(n).fontSize) < 12).map(n => `${n.className}:${getComputedStyle(n).fontSize}`)};
          });
          assert.deepEqual(m.cards, m.want, `${tag} ${key}: one fact card per step that applies`);
          assert.deepEqual(m.missing, [], `${tag} ${key}: every line of every step is a label in its card`);
          assert.ok(m.ticket.t >= m.kase.t - 1 && m.ticket.b <= m.ih && m.ticket.r <= m.kase.r + 0.5, `${tag} ${key}: the ticket is on screen without scrolling ${JSON.stringify(m.ticket)}`);
          assert.ok(m.factsTop < m.ih - 60, `${tag} ${key}: the facts start on screen (${m.factsTop})`);
          // T-1348 (owner 22 Oct 15:40, equal-height cards; spec T-1361 2.1): the card grid lays out at least one column (its
          // sizes live in desk-v2.css; desk-left-column-ui.cjs checks the cards fit without overlap)
          assert.ok(m.cols >= 1, `${tag} ${key}: ${m.cols} card columns at a ${Math.round(m.caseW)} px case column`);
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
        await page.waitForSelector('.dv-case .dv-factcard[data-step="idea"]', {state: 'attached'});   // T-1348: it may wait behind More (n)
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
// T-1348 (owner 22 Oct ~15:00): case T-603 retired with the feature it tested (the desk tabs, the stage strip and the tier filter are gone; the one Ideas list is tested in desk-left-column-ui.cjs).
C('T-612', async () => {
    {   // T-612 (user 9 Oct ~20:05, Q1-Q8) as redesigned by T-1348 (owner 22 Oct ~15:00-15:15: one left column, "simplfy the
      // list as its currently it stays in different phases", hard to exit / held "folded at the footer bar"): at 1366x768,
      // 1536x730 and 1673x908 the LEFT column = My trades (open positions: the idea-linked one and the personal ones,
      // tracked with their alerts), then ONE Ideas list (to decide, waiting, ended today in the time order they first fired
      // with label + time + reason, paper results), then the folded footer. No closed trade, no closed fold, no P&L pill or
      // P&L figure anywhere on the desk. j / k walk the sections; g then n jumps to one. No page scroll; CLS 0.
      await fetchFixture('/__fixture/t603?on=1');
      await fetchFixture('/__fixture/t612?on=1');
      await fetchFixture('/__fixture/flood?on=1');
      const SHOT612 = process.env.SHOTS_T612 || SHOTS;
      fs.mkdirSync(SHOT612, {recursive: true});
      for (const vp of [{width: 1366, height: 768}, {width: 1536, height: 730}, {width: 1673, height: 908}]) {
        const tag = `T-612 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => {
          window.__cls7 = 0;
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls7 += e.value; }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        // a long Ideas list renders only its visible window: wait on the drawn model, not on one row node
        await page.waitForFunction(() => window.MIA_DESK_V2?.model?.()?.byKey?.has('q:25100') && document.querySelector('#desk-v2 .dv-row'));
        await sleep(400);
        const w = await page.evaluate(() => ({
          lanes: [...document.querySelectorAll('.dv-listcol .dv-lane')].filter(n => !n.hidden).map(n => n.dataset.lane),
          right: [...document.querySelectorAll('.dv-right .dv-lane')].length,
          closed: document.querySelectorAll('#desk-v2 .dv-row[data-key^="closed:"], #desk-v2 .dv-closedgrp').length,
          stripText: document.querySelector('.dv-strip').textContent, metrics: [...document.querySelectorAll('.dv-lane[data-lane="active"] .dv-rmetric')].map(n => n.textContent),
          docH: document.documentElement.scrollHeight, ih: innerHeight, ov: document.documentElement.scrollWidth - innerWidth}));
        const order = ['active', 'ideas', 'hardexit', 'held'].map(id => w.lanes.indexOf(id));
        assert.ok(order.every((v, i) => v >= 0 && (!i || v > order[i - 1])), `${tag}: My trades, Ideas, then the footer ${w.lanes.join(' ')}`);
        assert.equal(w.right, 0, `${tag}: no section outside the left column`);
        assert.equal(w.closed, 0, `${tag}: no closed trade and no closed fold on the desk`);
        assert.doesNotMatch(w.stripText, /P&L|Net [−+-]?₹|Back ₹/, `${tag}: no P&L pill and no P&L figure in the strip`);
        assert.ok(w.metrics.every(m => !/₹/.test(m)), `${tag}: Active rows show R, never ₹ P&L ${JSON.stringify(w.metrics)}`);
        assert.ok(w.docH <= w.ih + 2 && w.ov <= 1, `${tag}: no page scroll`);
        const lane = id => page.evaluate(id => window.MIA_DESK_V2.model().lanes.find(l => l.id === id).rows.map(r => ({k: r.key, phase: r.lane, at: r.sortAt, sub: r.sub, flags: r.flags})), id);
        const active = (await lane('active')).map(r => r.k);
        assert.ok(active.includes('pos:p3') && active.includes('pos:pLINK'), `${tag}: personal (p3) and linked (pLINK) open positions in My trades ${active}`);
        assert.match(await page.locator('.dv-row[data-key="pos:p3"]').textContent(), /personal.*STOP REACHED/s, `${tag}: the personal position shows its stop alert`);
        const sub = key => page.evaluate(k => window.MIA_DESK_V2.model().byKey.get(k)?.sub || '', key);
        assert.match(await sub('pos:pLINK'), /^MIA idea · /, `${tag}: the linked position says it comes from an MIA idea`);
        assert.match(await sub('pos:pLINK'), /triggered 10:55 IST ·.*opened 11:00/, `${tag}: linked active idea shows the original trigger separately from the open time`);
        assert.match(await sub('wait:w1'), /triggered 10:50 IST · approved 11:10/, `${tag}: waiting idea shows trigger and approval times separately`);
        assert.match(await sub('appr:i-approach'), /approaching since 11:18 IST/, `${tag}: approaching idea shows its transition time`);
        assert.match(await sub('appr:i-watch'), /watching since 11:08 IST/, `${tag}: watch-only idea shows its watch state time`);
        // Ended today: inside the Ideas list, at its end, in first-fired order with label, time and reason; stable across polls
        const ideasNow = await lane('ideas');
        const ended = ideasNow.filter(r => r.phase === 'ended');
        assert.ok(ended.length && ideasNow.slice(-ended.length).every(r => r.phase === 'ended'), `${tag}: the ended ideas close the Ideas list`);
        assert.match(await page.locator('.dv-lane[data-lane="ideas"] [data-testid="ended-summary"]').textContent(), /\d+ lapsed · \d+ rejected/, `${tag}: the results line counts by label`);
        const o1 = ended.map(r => r.k).join();
        for (let i = 0; i < 3; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/inbox?mode=live&limit=200'); }); await sleep(250); }
        assert.equal((await lane('ideas')).filter(r => r.phase === 'ended').map(r => r.k).join(), o1, `${tag}: the ended ideas keep their order across 3 polls`);
        assert.ok(ended.every((r, i) => !i || r.at >= ended[i - 1].at), `${tag}: oldest first fired first`);
        assert.ok(ended.every(r => /^(LAPSED|REJECTED|SKIPPED|EXPIRED|STOPPED|T\d ✓|TARGET ✓|CLOSED|TIME EXIT)( \d\d:\d\d)?/.test(r.sub)), `${tag}: every ended row starts with its label and time ${JSON.stringify(ended.slice(0, 3))}`);
        const paper = ended.find(r => r.k === 'end:i-paper');
        assert.ok(paper && paper.flags.includes('PAPER') && /paper: T1 ✓/.test(paper.sub), `${tag}: the unapproved idea's result is a labelled paper outcome ${JSON.stringify(paper)}`);
        assert.equal(active.some(k => /paper/.test(k)), false, `${tag}: a paper idea is never Active (Q8)`);
        // j / k walk the sections in order; g then n jumps to one (1 My trades, 2 Ideas)
        await page.locator(`.dv-row[data-key="${active[active.length - 1]}"]`).click();
        await page.keyboard.press('j');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), ideasNow[0].k, `${tag}: j steps from My trades into Ideas`);
        await page.keyboard.press('g'); await page.keyboard.press('1');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), active[0], `${tag}: g then 1 = My trades`);
        await page.keyboard.press('g'); await page.keyboard.press('2');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.selected), ideasNow[0].k, `${tag}: g then 2 = Ideas`);
        await page.evaluate(k => window.MIA_DESK_V2.select(k), ended[0].k);
        await page.waitForSelector('.dv-case .dv-factcard[data-step="alert"]', {state: 'attached'});   // T-886: a fact card (was the step box)
        assert.match(await page.locator('.dv-case .dv-kind').textContent(), /Ended today · read-only/);
        assert.equal(await page.locator('.dv-case .dv-hdec').count(), 0, `${tag}: an ended idea has no decision buttons`);
        // CLS 0 across polls
        await page.evaluate(() => window.MIA_DESK_V2.select('q:25100', {scroll: true}));
        await page.mouse.move(vp.width - 5, vp.height - 5);
        await sleep(200);
        await page.evaluate(() => { window.__cls7 = 0; });
        for (let i = 0; i < 8; i += 1) { await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); }); await sleep(60); }
        await sleep(300);
        const c7 = await page.evaluate(() => window.__cls7);
        measures[`${tag} CLS`] = c7;
        assert.ok(c7 < 0.001, `${tag}: CLS ${c7} across polls`);
        if ([1366, 1673].includes(vp.width)) {   // fixture screenshots (SIMULATED data, no live P&L)
          await page.evaluate(() => { document.querySelector('.dv-list').scrollTop = 0; });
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
        await page.waitForFunction(() => window.MIA_DESK_V2?.model?.()?.byKey?.has('q:25100') && document.querySelector('#desk-v2 .dv-row'));
        const stacked = await page.locator('.dv-listcol .dv-lane').evaluateAll(ns => ns.filter(n => !n.hidden).map(n => n.dataset.lane));
        assert.ok(stacked.indexOf('active') < stacked.indexOf('ideas') && stacked.indexOf('ideas') < stacked.indexOf('hardexit'), `T-612 1180: stacked order ${stacked}`);
        // T-1348: only the footer sections fold (folded by default on every layout)
        assert.deepEqual(await page.locator('.dv-lanefold:visible').evaluateAll(ns => ns.map(n => n.closest('.dv-lane').dataset.lane)), ['hardexit', 'held'], 'T-612 1180: only the footer folds');
        await ctx.close();
      }
      await fetchFixture('/__fixture/t603?on=0');
      await fetchFixture('/__fixture/t612?on=0');
      await fetchFixture('/__fixture/flood?on=0');
      console.log('[ok] T-612 desk = My trades, one Ideas list (ended today included), the folded footer, no closed trades, no P&L + the CRITICAL safety test');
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
      // T-1348 card: the side is its own word on the card (line 4); the full sentence stays the price line's title
      const sub = await row.locator('.dv-rsidel').textContent();
      assert.equal(sub, 'BUY PE · bearish', `T-652: the card names the long put (${sub})`);
      assert.match(await row.locator('.dv-rsub').getAttribute('title'), /^BUY PE · bearish · /);
      assert.doesNotMatch(await row.textContent(), /SELL/, 'T-652: no SELL on the long-put row');
      assert.equal(await page.locator('.dv-row[data-key="q:25100"] .dv-rsidel').textContent(), 'BUY CE · bullish', 'T-652: a CE idea reads BUY CE · bullish');
      assert.match(await page.locator('.dv-row[data-key="wait:w1"] .dv-rsub').textContent(), /^BUY CE · bullish · triggered .* · approved /, 'T-652: the approved, waiting option idea names its side and retains both trigger and approval time');
      await row.click();
      await page.waitForSelector('.dv-case .dv-factcard[data-step="idea"]', {state: 'attached'});   // T-1348: it may wait behind More (n)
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
      await page.waitForSelector('.dv-case .dv-factcard', {state: 'attached'});
      // T-1348: the cards past the grid's rows wait behind "More (n)"; opened, every card is in the grid and the body scrolls
      if (await page.locator('[data-testid="more-cards"]').count()) await page.locator('[data-testid="more-cards"]').click();
      await page.waitForFunction(() => document.querySelector('.dv-casebody')?.dataset.more !== '0');
      // and two cards open their detail area (T-1377), so the grid is taller than the pane
      for (let i = 0; i < 2; i += 1) await page.locator('.dv-casebody [data-testid="card-open"][aria-expanded="false"]').first().click();
      // T-886: the facts grid fills the pane; the side cards (AI, events, context) under it make the case body scroll
      // T-892: cards keep their content height, so the DOM-last card (Decision) need not be the lowest: scroll past the lowest card
      const scroller = await page.evaluate(() => { const b = document.querySelector('.dv-case .dv-casebody'); return b && b.scrollHeight > b.clientHeight + 20 ? '.dv-case .dv-casebody' : '.dv-case'; });
      const before = await page.evaluate(s => { const b = document.querySelector(s); const cards = [...document.querySelectorAll('.dv-case .dv-facts .dv-factcard')]; const low = Math.max(...cards.map(n => n.getBoundingClientRect().bottom));
        cards.forEach(n => delete n.dataset.scrolledTo); cards.find(n => n.getBoundingClientRect().bottom === low).dataset.scrolledTo = '1';
        b.scrollTop += low - b.getBoundingClientRect().bottom + 60; return b.scrollTop; }, scroller);
      assert.ok(before > 50, `T-527: the case file scrolls (${scroller} scrollTop ${before})`);
      for (let i = 0; i < 3; i += 1) {
        await page.evaluate(() => { window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); window.MIA_DESK_POLL.refreshNow('/api/orchestrator/desk/watch'); });
        await sleep(250);
        await page.evaluate(() => window.MIA_DESK_V2.render(true));   // a forced rebuild of the case file, as a poll that changed its inputs
        await sleep(100);
      }
      // the card the trader scrolled to (the lowest one) is still in view; which card that is follows the layout config
      const after = await page.evaluate(s => { const b = document.querySelector(s); const steps = [...document.querySelectorAll('.dv-case .dv-facts .dv-factcard')]; const low = Math.max(...steps.map(n => n.getBoundingClientRect().bottom)); const last = (steps.find(n => n.dataset.scrolledTo) || steps.find(n => n.getBoundingClientRect().bottom === low)).getBoundingClientRect(), box = b.getBoundingClientRect();
        return {top: b.scrollTop, lastInView: last.bottom > box.top && last.top < Math.min(box.bottom, innerHeight)}; }, scroller);
      assert.ok(Math.abs(after.top - before) <= 2, `T-527: case file scrollTop kept across polls (${before} -> ${after.top})`);
      assert.ok(after.lastInView, 'T-527: the card scrolled to stays in view');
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
            for (const vp of [{width: 1366, height: 768}, {width: 1920, height: 1080}]) {
        const tag = `T-531 ${vp.width}x${vp.height}`;
        const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
        const page = await ctx.newPage();
        page.on('pageerror', e => errors.push(`${tag}: ${e}`));
        await page.addInitScript(() => {
          window.__cls3 = 0; window.__cls3e = [];
          const desc = n => n ? `${n.nodeName}${n.id ? '#' + n.id : ''}.${String(n.className || '').split(' ').slice(0, 2).join('.')}` : '?';
          try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls3 += e.value; window.__cls3e.push({v: +e.value.toFixed(4), at: Math.round(e.startTime), src: e.sources.map(s => [desc(s.node), [s.previousRect.x, s.previousRect.y, s.previousRect.width, s.previousRect.height].map(Math.round), [s.currentRect.x, s.currentRect.y, s.currentRect.width, s.currentRect.height].map(Math.round)])}); } }).observe({type: 'layout-shift'}); } catch { /* no API */ }
        });
        await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
        await page.waitForSelector('#desk-v2 .dv-row');
        await sleep(800);
        const m = await page.evaluate(() => {
          const chip = document.querySelector('.dw-chiptext'), ctxt = document.querySelector('.dv-ctxtext');
          return {ov: document.documentElement.scrollWidth - innerWidth, docH: document.documentElement.scrollHeight, ih: innerHeight,
            tall: [...document.querySelectorAll('body *')].filter(n => { const cs = getComputedStyle(n); return cs.position === 'absolute' && n.getBoundingClientRect().bottom > innerHeight + 1; }).slice(0, 5).map(n => n.className),
            chip: chip && chip.textContent, ctx: ctxt && ctxt.textContent, caseBottom: Math.round(document.querySelector('.dv-case').getBoundingClientRect().bottom)};
        });
        assert.ok(m.ov <= 1, `${tag}: no horizontal page scroll (${m.ov}px)`);
        assert.ok(m.chip && !/loading/i.test(m.chip) && m.ctx, `${tag}: D7 the context and bias chips are filled ${JSON.stringify({ctx: m.ctx, chip: m.chip})}`);
        assert.ok(m.docH <= m.ih + 1, `${tag}: D10 the page itself never scrolls (document ${m.docH} > ${m.ih}) ${JSON.stringify(m.tall)}`);
        assert.ok(m.caseBottom <= m.ih + 1, `${tag}: D10 the case file ends inside the viewport (${m.caseBottom})`);
        await page.screenshot({path: path.join(SHOTS, `t531-desk-${vp.width}.png`)});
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
            console.log('[ok] T-531 D7, D8, D10 (the watch cards it also checked were retired by T-1348)');
    }
});
// T-883 (root cause of the release gate's "T-531 1366x768: CLS 0.18 across polls" and "T-531 1920x1080: CLS 0.027 across
// polls", seen only under load): desk-v2.js showed the desk once desk-v2.css had loaded, but the watch cards' desk-watch.css
// and the alert bar's alerts-fx.css are loaded by their own scripts; when one landed late it restyled the visible desk and
// moved it. Each sheet is HELD by the test (released by the test, no timer): while it is held the desk stays hidden, and
// once it is released and applied nothing visible has moved. Fails on the old desk-v2.js (desk visible, CLS > 0).
C('T-883', async () => {
    await fetchFixture('/__fixture/flood?on=1');
  for (const [sheet, vp] of [['desk-watch.css', {width: 1366, height: 768}], ['alerts-fx.css', {width: 1920, height: 1080}]]) {
    const tag = `T-883 ${sheet} ${vp.width}x${vp.height}`;
    const ctx = await frozenContext({viewport: vp, timezoneId: 'Asia/Kolkata'});
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`${tag}: ${e}`));
    await page.addInitScript(() => {
      window.__cls883 = 0; window.__cls883e = [];
      try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) { window.__cls883 += e.value; window.__cls883e.push([+e.value.toFixed(4), e.sources.map(s => s.node ? `${s.node.nodeName}.${String(s.node.className || '').split(' ')[0]}` : '?')]); } }).observe({type: 'layout-shift'}); } catch { /* no API */ }
    });
    let release, requested;
    const held = new Promise(r => { release = r; }), asked = new Promise(r => { requested = r; });
    await page.route(`**/${sheet}`, async route => { requested(); await held; await route.continue(); });
    await page.goto(BASE + '?desk=v2', {waitUntil: 'domcontentloaded'});
    await asked;
    await page.waitForSelector('#desk-v2 .dv-row', {state: 'attached'});
    await page.waitForFunction(() => document.querySelector('.dv-alertbar') && document.querySelector('#dv-watchslot .dw-chip'), null, {timeout: 20000});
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
    await fr.waitForFunction(() => document.getElementById('desk-v2')?.dataset.boot !== 'hold' && document.querySelector('#desk-v2 .dv-row') && !/loading/i.test(document.querySelector('.dw-chiptext')?.textContent || 'loading'), null, {timeout: 20000});
    await fr.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    const v = await fr.evaluate(() => ({cls: window.__cls937, shifts: window.__cls937e, boot: document.getElementById('desk-v2').dataset.boot,
      phone: document.body.classList.contains('desk-v2-phone'), mask: document.querySelectorAll('.dv-bootmask').length,
      // T-1399: framed, the web shell's Alert box is the one alert place, so the Desk has no banner slot at all
      shown: ['.dv-strip', '.dv-hdrrow', ...(document.body.classList.contains('embedded-workspace') ? [] : ['.dv-banners']), '.dv-list'].map(q => [q, getComputedStyle(document.querySelector(q)).visibility]),
      banners: document.querySelectorAll('.dv-banners, .dv-alertbar, .dv-fxbanners').length,
      rows: document.querySelectorAll('#desk-v2 .dv-row').length, sw: document.documentElement.scrollWidth, iw: innerWidth}));
    measures[`${tag} boot CLS`] = v.cls;
    assert.ok(v.cls < 0.001, `${tag}: boot CLS ${v.cls} ${JSON.stringify(v.shifts)}`);
    assert.equal(v.boot, 'ready', `${tag}: shown once every first answer landed, not on the timeout`);
    assert.ok(v.phone && v.mask === 0 && v.rows > 10 && v.sw <= v.iw, `${tag}: phone desk shown, mask gone, no page scroll ${JSON.stringify(v)}`);
    assert.deepEqual(v.shown.filter(([, s]) => s !== 'visible'), [], `${tag}: every region visible after the boot`);
    if (framed) assert.equal(v.banners, 0, `${tag}: framed, no Desk banner or alert bar (T-1399)`);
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
        return ['plan:today', 'pick:1', 'obs:o1'].every(k => m.byKey.has(k));   // T-1348: plan / picks / observed are Review › Watching rows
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
// T-1348 (owner 22 Oct ~15:00): case T-525 retired with the feature it tested (the Watchlist cards and their card modal are gone; their contracts are Ideas cards).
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
  assert.equal(await bearish.locator('.dv-rsidel').textContent(), 'BUY PE · bearish', 'T-934: bearish side and instrument stay separated');
  await bearish.click();
  await page.waitForSelector('.dv-factcard[data-step="idea"]', {state: 'attached'});
  assert.equal(await page.locator('.dv-casehead .dv-sidetag').textContent(), 'BUY PE · bearish', 'T-934: selected option direction remains readable');
  // T-1348: picks are Review › Watching rows; a name there opens the same case file on the Desk
  await page.locator('.dv-viewseg button', {hasText: 'Review'}).click();
  await page.locator('.dv-rnavbtn[data-section="watching"]').click();
  await page.locator('.dv-rsec[data-section="watching"] button[data-key="pick:1"]').click();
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
      // the page's own desk model (built in the browser from the polled fixture): the waiting-for-entry rows of idea
      // i-approach (T-1348: the Watching lane became the Ideas list's waiting phase)
      const rowsOf = () => page.evaluate(() => window.MIA_DESK_V2.model().rows
        .filter(r => r.lane === 'entrywait' && r.ideaId === 'i-approach').map(r => ({key: r.key, text: `${r.lvl || ''} | ${r.metric || ''}`})));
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
      console.log('[ok] T-863 one waiting-for-entry row per idea');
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
      // T-1348: My trades, the one Ideas list, then the footer (Hard to exit, Held), all in the left column on every layout
      const want = ['active', 'ideas', 'hardexit', 'held'];
      assert.deepEqual(lanes.filter(l => want.includes(l)), want, `${tag}: sections in order ${lanes}`);
      if (!phone) assert.deepEqual(await page.locator('.dv-right .dv-lane').evaluateAll(ns => ns.map(n => n.dataset.lane)), [], `${tag}: T-846 no lane outside the list`);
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
      // owner rule 22 Oct ~16:00 (behaviour, not pixels): the collapsed context stays one short line (under two text lines)
      assert.ok(ctx0.h < (three0 ? 42 : 40) && ctx0.below && ctx0.panel, `${tag}: collapsed line(s) under the strip ${JSON.stringify(ctx0)}`);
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
        chip: document.querySelector('.dw-chip').textContent, panel: document.getElementById('dv-watchpanel')}));
      // T-1348 (owner 22 Oct 15:16: "redesign the header of the panel too"): header line 2 is one chip row (day line,
      // context, bias, loss / alerts chips); no control overlaps another and none sticks out of the column (T-622)
      assert.equal(dw0.panel, null, `${tag}: the watchlist panel is gone`);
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
      await page.locator('.dw-chip').click();
      const pop = await page.locator('.dw-pop').textContent();
      assert.match(pop, /UNPROVEN.*not advice/); assert.match(pop, /0\.35 R/); assert.match(pop, /Kite-derived \(not independent\)/);
      await page.locator('.dw-chip').click();
      assert.equal(await page.locator('.dw-pop').isHidden(), true);
      // no chart instance and no candle request before the chart is opened (user 7 Oct)
      assert.deepEqual(requests.filter(r => /^\/api\/.*chart/.test(r) && !/catalogue/.test(r)), [], 'no candle request before the chart is opened');
      assert.equal(await page.evaluate(() => window.MIA_DESK_V2.stats.chartInstances), 0);
      assert.equal(await page.locator('.dv-chartarea').count(), 0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert.ok(overflow <= 1, `${tag}: horizontal overflow ${overflow}px`);
      if (!phone) {
        const heights = await page.locator('.dv-lane[data-lane="active"] .dv-row').evaluateAll(ns => ns.map(n => Math.round(n.getBoundingClientRect().height)));
        const pitch = await page.evaluate(() => Math.round(parseFloat(getComputedStyle(document.getElementById('desk-v2')).getPropertyValue('--dv-row'))));
        assert.ok(heights.every(h => h === pitch), `${tag}: every card one fixed size, desk-v2.css --dv-row (T-1348) ${heights} vs ${pitch}`);
        // T-531 D6: every "My trades" row shows avg / SL / T1 in full (not cut)
        const lv = await page.locator('.dv-lane[data-lane="active"] .dv-row:not(.dv-closedgrp) .dv-rlvl').evaluateAll(ns => ns.map(n => [n.textContent, n.scrollWidth <= n.clientWidth + 1]));
        assert.ok(lv.length && lv.every(([t, fits]) => /^avg \d+\.\d\d · SL \d+\.\d\d · T1 \d+\.\d\d/.test(t) && fits), `${tag}: T-531 D6 levels line ${JSON.stringify(lv.slice(0, 3))}`);
        const idl = await page.locator('.dv-lane[data-lane="ideas"] .dv-row[data-key^="q:"] .dv-rlvl').evaluateAll(ns => ns.map(n => [n.textContent, n.scrollWidth <= n.clientWidth + 1]));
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
        assert.deepEqual(await page.locator('.dv-case .dv-factcard[data-step]').evaluateAll(ns => ns.map(n => n.dataset.step)), ['alert', 'risk', 'trade'], 'personal trade: cards 1, 4, 6');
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
        assert.ok(st.rows >= 95, `fixture has ${st.rows} rows`);   // T-1348: its plan / picks / observed moved to Review › Watching (98 desk rows)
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
        // T-1348 (owner 22 Oct ~15:00: "remove unwanted filters"): t no longer filters (no tier filter); it never opens the chart
        await page.keyboard.press('t');
        assert.equal(await page.evaluate(() => window.MIA_DESK_V2.state.filter), undefined, 'no tier filter state');
        assert.equal(await page.locator('.dv-overlay').isHidden(), true, 'the old filter key never opens the chart');
        // ideas: Approve only on a DECIDE row, never on BLOCKED / HELD / watch / pick / observed
        await page.locator('.dv-row[data-key="q:25100"]').click();
        const approveCount = () => page.locator('.dv-step[data-step="decision"] button', {hasText: /^Track this trade/}).count();
        assert.equal(await approveCount(), 1);
        // T-852: a PASS card whose only UNAVAILABLE check is informational (no backtest statistics) reads DECIDE
        assert.match(await page.locator('.dv-row[data-key="q:25100"]').getAttribute('aria-label'), /DECIDE/, 'T-852: an informational UNAVAILABLE check never relabels a PASS card');
        // T-1348 card: the price line shows the live premium and its age; the full sentence (vs the entry) is its title
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-rsub').getAttribute('title'), /now 112\.00 \(\+12\.0%\)/);
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-rsub').textContent(), /^112\.00 · \d+ s/);
        assert.match(await page.locator('.dv-row[data-key="q:25150"] .dv-tags').textContent(), /CHASE 12\.0% past/);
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
          // T-1348: plan / picks / observed open from Review › Watching (same case file); the other rows from the list
          await page.evaluate(k => window.MIA_DESK_V2.select(k), key);
          await page.waitForFunction(k => document.querySelector('.dv-case')?.dataset.case === k, key);
          assert.equal(await approveCount(), 0, `${key}: no Approve`);
          assert.equal(await page.locator('.dv-case button', {hasText: /anyway/i}).count(), 0, `${key}: no Approve anyway`);
        }
        // 9 Oct (user, INOXWIND pick): plain sentence + key cards, ONE muted line for the steps that do not apply,
        // the market-context card never an empty header, the AI panel open with the pick's own figures
        await page.evaluate(() => window.MIA_DESK_V2.select('pick:1'));
        await page.waitForFunction(() => document.querySelector('.dv-case')?.dataset.case === 'pick:1');
        assert.match(await page.locator('.dv-step[data-step="idea"] .dv-lead').textContent(), /^Watch only: if SIMSTK1 rises above ₹101\.00 \(its 20-day high\), the rule would BUY with a stop at ₹95\.00 \(₹6\.00 below, risk per share\) and a first target at ₹110\.00\. Nothing to approve now\.$/);
        assert.deepEqual(await page.locator('.dv-step[data-step="idea"] .dv-cards dt').allTextContents(), ['Trigger ₹', 'Stop ₹', 'Target ₹', 'Distance now', 'Score']);
        assert.equal(await page.locator('.dv-step[data-state="na"]:visible, .dv-box[data-state="na"], .dv-boxchip[data-state="na"]').count(), 0, 'no N/A cards on a pick (T-611: their step bodies stay closed inside the case file)');
        // T-886 spec 3: the N/A sentence is the tooltip of one muted "Watch only" chip on the compact case card (T-1348)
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
        await page.evaluate(() => window.MIA_DESK_V2.select('q:25100'));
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
        await page.waitForFunction(() => /more today \(cap reached\)/.test(document.querySelector('.dv-lane[data-lane="ideas"] .dv-capline')?.textContent || ''));
        const capLine = await page.locator('.dv-lane[data-lane="ideas"] .dv-capline').textContent();
        // 3 ideas to decide today (2 pending, blocked), cap 1; T-1357: the held idea has its own footer section, never capped
        assert.match(capLine, /^\+2 more today \(cap reached\)$/);
        await page.locator('.dv-lane[data-lane="ideas"] .dv-capline').click();
        assert.ok(await page.locator('.dv-row.is-capped').count() >= 2, 'capped rows shown on click');
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-capline.png`)});
        await page.locator('.dv-lane[data-lane="ideas"] .dv-capline').click();
        await page.evaluate(async () => { await fetch('/__fixture/cap'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/ui-prefs/alert-cap'); });
        // flood mode: ACTION grouped by type in one line above the lanes; CRITICAL banner unchanged
        await page.evaluate(async () => { await fetch('/__fixture/flood?on=1'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); });
        // T-1348: one header chip ("Flood mode · n grouped"); its click opens the grouped line in the header popover
        await page.waitForSelector('.dv-loosechip:not([hidden])');
        assert.match(await page.locator('.dv-loosechip').textContent(), /^Flood mode · \d+ grouped$/);
        await page.locator('.dv-loosechip').click();
        await page.waitForSelector('.dv-hdrpop .dv-alertline:not([hidden])');
        assert.match(await page.locator('.dv-alertline').textContent(), /Flood mode.*more than 10 alerts in 10 min.*target 1 hit ×1 on 1 row/i);
        await page.screenshot({path: path.join(SHOTS, `v2-${tag}-flood.png`)});
        await page.evaluate(async () => { await fetch('/__fixture/flood?on=0'); await window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'); });
        await page.waitForSelector('.dv-loosechip', {state: 'hidden'});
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
        // virtualisation: the Ideas list with 80 ended ideas (T-1348: ended today close the one Ideas list) renders a window only
        await sleep(300);
        const done = await page.evaluate(() => ({rendered: document.querySelectorAll('.dv-lane[data-lane="ideas"] .dv-row').length, virtual: document.querySelector('.dv-lane[data-lane="ideas"] .dv-lanerows').classList.contains('is-virtual'),
          total: window.MIA_DESK_V2.model().lanes.find(l => l.id === 'ideas').rows.filter(r => r.lane === 'ended').length}));
        assert.ok(done.total === 80 && done.virtual && done.rendered < 80, `virtualised Ideas list renders ${done.rendered} rows; ${done.total} ended ideas`);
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
    assert.equal(await page.locator('.dv-lane[data-lane="ideas"] .dv-row[data-key="q:thin976"]').count(), 0, 'T-1348: a skipped hard-to-exit card is never an Idea');
    assert.doesNotMatch(await thin.textContent(), /WATCH ONLY/);
    assert.doesNotMatch(await thin.textContent(), /GATE BLOCK/, 'T-1334: the chip says HARD TO EXIT, not GATE BLOCK');
    await thin.click();
    await page.waitForSelector('.dv-factcard[data-step="evidence"]', {state: 'attached'});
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

// T-1348 (owner 22 Oct ~15:00): case T-1054 retired with the feature it tested (the Ended date picker is gone; earlier days are in Review > Results by day).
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
    const keys = await page.$$eval('#desk-v2 .dv-lane[data-lane="ideas"] .dv-row', rs => rs.map(r => r.dataset.key || ''));
    let shown = false;
    for (const key of keys.slice(0, 8)) {
      await page.locator(`#desk-v2 .dv-row[data-key="${key}"]`).first().click();
      // T-1348: the score card may wait behind "More (n)"; open it like a trader would
      if (await page.locator('[data-testid="score-card"]').count() && await page.locator('[data-testid="more-cards"][aria-expanded="false"]').count()) await page.locator('[data-testid="more-cards"]').click();
      if (await page.locator('[data-testid="score-card"]').first().isVisible().catch(() => false)) { shown = true; break; }
    }
    assert.ok(shown, `T-1061 an idea's case file shows the score card (rows: ${keys.slice(0, 8)})`);
    const card = page.locator('[data-testid="score-card"]').first();
    assert.match(await card.textContent(), /How the engine ranked this idea.*Ranking points 72\.3 of 100: an ordering aid, not a rating.*Volume pace.*20\.0 \/ 30.*UNCALIBRATED/s, 'T-1061 the parts and the basis are named');
    assert.equal(await card.locator('.dv-scorerow').count(), 5, 'T-1061 one bar per part');
  } finally { await ctx.close(); }
});

module.exports = {caseNames: () => CASES.map(c => c.name), run};
if (require.main === module) {   // node tests/e2e/desk-v2-cases.cjs --list: the registered names (the T-883 guard reads them)
  if (process.argv.includes('--list')) console.log(JSON.stringify(CASES.map(c => c.name)));
  else { console.error('run a part: node tests/e2e/desk-v2-a-ui.cjs (b, c)'); process.exit(2); }
}
