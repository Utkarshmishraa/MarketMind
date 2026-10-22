// T-886 §8: SIMULATED geometry/interaction regressions (fixture only, page clock fixed at 11:30 IST). Run by the release gate
// (tests/e2e/*-ui.cjs). Writes the evidence screenshots (idea / position with its CRITICAL / stale, every size) to SHOTS.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {createServer,T0,istAt}=require('./desk-fixture.cjs');
const {chromium,expect}=require(process.env.PLAYWRIGHT_MODULE||'/opt/marketmind/mia/web/node_modules/@playwright/test');
const SIZES=[[1280,720],[1366,768],[1536,730],[1536,864],[1673,908],[1920,1080]];
const pending=__filename.endsWith('.pending'), required=new Set((process.env.REQUIRE_R||'').split(','));
const known=new Set(['R1','R1b','R2','R3','R4','R5','R6','R7','R8','R9','R10','R12']);
let browser,base,posts;const failures=[];
async function open(width,height,key='q:25100'){
 const ctx=await browser.newContext({viewport:{width,height},timezoneId:'Asia/Kolkata'});await ctx.clock.setFixedTime(new Date(T0));
 const page=await ctx.newPage();await page.addInitScript(()=>{window.__rerampCLS=0;window.__rerampSources=[];new PerformanceObserver(l=>{for(const e of l.getEntries())if(!e.hadRecentInput){window.__rerampCLS+=e.value;window.__rerampSources.push({value:e.value,at:e.startTime,sources:e.sources.map(s=>({node:s.node?.className,previous:s.previousRect,current:s.currentRect}))})}}).observe({type:'layout-shift',buffered:true})});
 await page.route('**/*',r=>['127.0.0.1','desk-fixture.test'].includes(new URL(r.request().url()).hostname)?r.continue():r.abort());
 await page.goto(base+'?desk=v2');await page.waitForSelector('.dv-row');await page.evaluate(()=>{for(const [id,value] of Object.entries({'nifty-price':'25,184.30','nifty-change':'+103.20','bn-price':'56,512.85','bn-change':'−212.40'})){const n=document.getElementById(id);if(n)n.textContent=value}window.MIA_DESK_V2.render(true)});await select(page,key);return {ctx,page};
}
async function select(page,key){await page.evaluate(k=>window.MIA_DESK_V2.select(k),key);await page.waitForFunction(k=>window.MIA_DESK_V2.state.selected===k&&document.querySelector('.dv-casehead'),key);
 // T-952: measure only the case as drawn from every answer: the case column names the row it drew (data-case) and what it
 // still waits for (data-pending: 'detail' = the card's GET /inbox evidence, 'measured' = the family evidence). The model's
 // rows never carry _detail, so the old wait on model().byKey...src._detail was always true and, under the gate's load, R3
 // measured the cards while they held only "loading…" lines (blank 17.3%, 4568e860).
 await page.waitForFunction(k=>{const c=document.querySelector('.dv-case');return c&&c.dataset.case===k&&c.dataset.pending===''},key);
 await page.evaluate(()=>document.fonts.ready);await paint(page);
}
async function paint(page){await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))}
// T-1348 (owner 22 Oct 15:40: "keep them of same height, 10 cards at max in 2 rows"; owner rule ~16:00: test behaviour, not
// pixels): the case cards under the compact case card. One height, never overlapping, the shown ones inside the pane.
async function gridCards(page){return page.evaluate(()=>{const body=document.querySelector('.dv-casebody'),b=body.getBoundingClientRect();const flat=n=>getComputedStyle(n).display==='contents'?[...n.children].flatMap(flat):[n];const cards=[...body.children].flatMap(flat).filter(n=>n.offsetHeight&&!n.classList.contains('dv-boxstore')).map(n=>{const r=n.getBoundingClientRect();return {k:n.dataset.step||n.className.split(' ')[0],l:r.left,t:r.top,r:r.right,b:r.bottom,h:Math.round(r.height)}});const over=(a,c)=>a.l<c.r-.5&&c.l<a.r-.5&&a.t<c.b-.5&&c.t<a.b-.5;return {heights:[...new Set(cards.map(c=>c.h))],overlap:cards.some((a,i)=>cards.some((c,j)=>j>i&&over(a,c))),outside:cards.filter(c=>c.t<b.top-.5||c.b>b.bottom+.5).map(c=>c.k),n:cards.length}})}
function gridOk(v){assert.equal(v.heights.length,1,JSON.stringify(v));assert.equal(v.overlap,false,JSON.stringify(v));assert.deepEqual(v.outside,[],JSON.stringify(v));assert.ok(v.n<=10,JSON.stringify(v))}
async function fixture(page,p){await page.evaluate(p=>fetch(p),p)}
async function poll(page){await Promise.all([page.waitForResponse(r=>r.url().includes('/api/orchestrator/monitor?')),page.evaluate(()=>window.MIA_DESK_POLL.refreshNow('/api/orchestrator/monitor?mode=live&view=desk'))]);await paint(page)}
async function check(id,label,fn){if(process.env.RERAMP_ONLY&&!process.env.RERAMP_ONLY.split(',').includes(id))return;try{await fn();console.log(`[PASS] ${id} ${label}`)}catch(e){const red=pending&&known.has(id)&&!required.has(id);console.log(`[${red?'KNOWN-RED (T-886)':'FAIL'}] ${id} ${label}: ${e.message}`);if(!red)failures.push(`${id} ${label}: ${e.message}`)}}
async function withPage(w,h,key,fn){const {ctx,page}=await open(w,h,key);try{await fn(page)}finally{await ctx.close()}}
async function fields(page,reduced=false){
 const names=reduced?['instrument','direction','status','age','entry','stop','target']:['instrument','direction','status','horizon','age','entry','stop','target'];
 const result=await page.evaluate(names=>{const pane=document.querySelector('.dv-case').getBoundingClientRect();return names.map(name=>{const n=document.querySelector(`.dv-ticket [data-field="${name}"]`);if(!n)return `${name} missing`;const r=n.getBoundingClientRect();if(!n.textContent.trim()||r.width<=0||r.height<=0)return `${name} empty`;if(r.left<pane.left-1||r.right>pane.right+1||r.top<0||r.bottom>innerHeight)return `${name} outside viewport`;for(let p=n.parentElement;p;p=p.parentElement)if(p.scrollTop)return `${name} scrolled ancestor`;return null}).filter(Boolean)},names);
 assert.deepEqual(result,[]);assert.equal(await page.evaluate(()=>document.scrollingElement.scrollTop),0);
 const key=await page.evaluate(()=>window.MIA_DESK_V2.state.selected);
 if(key==='q:25100'){await expect(page.locator('.dv-ticket [data-field="entry"]')).toContainText('100.00');await expect(page.locator('.dv-ticket [data-field="stop"]')).toContainText('80.00');await expect(page.locator('.dv-ticket [data-field="target"]').first()).toContainText('130.00');await expect(page.locator('.dv-ticket')).toContainText('150.00');await expect(page.locator('.dv-ticket')).toContainText('−₹1,300');}
}
(async()=>{const f=createServer();posts=f.posts;await new Promise(r=>f.server.listen(0,'127.0.0.1',r));base=`http://127.0.0.1:${f.server.address().port}/`;
 browser=await chromium.launch({headless:true,args:['--host-resolver-rules=MAP desk-fixture.test 127.0.0.1']});
 try{
 for(const [w,h] of SIZES){
  for(const key of ['q:25100','pos:p3','wait:w1'])await check(w===1280?'R1b':'R1',`${w}x${h} ${key}`,()=>withPage(w,h,key,p=>fields(p,w===1280)));
  await check('R2',`${w} alerts visible`,()=>withPage(w,h,'pos:p3',async p=>{await expect(p.locator('.dv-alertbar')).toBeVisible();const bad=await p.evaluate(()=>[...document.querySelectorAll('.dv-alertbar .dv-banner,.dv-alertbar .fx-banner-item')].filter(n=>n.offsetWidth&&n.offsetHeight).flatMap(n=>{const r=n.getBoundingClientRect();const out=[];if(r.top<0||r.bottom>innerHeight)out.push('offscreen');for(let a=n.parentElement;a;a=a.parentElement)if(/auto|scroll/.test(getComputedStyle(a).overflowY)&&a.scrollHeight>a.clientHeight+1)out.push(`scroll ancestor ${a.className} ${a.clientHeight}/${a.scrollHeight}`);return out}));assert.deepEqual(bad,[]);await expect(p.locator('.dv-alertbar')).toContainText('CRITICAL');await expect(p.locator('.dv-alertbar')).toContainText('NOTE')}));   // T-888: the URGENT of the same stop event is merged into its CRITICAL line (R16)
   // T-1348: R3 = the case cards share one height, never overlap and the shown ones fit the pane (the old blank-area
   // measure belonged to content-height cards, which the owner replaced with equal-height cards on 22 Oct)
   for(const key of ['q:25100','pos:p3'])await check('R3',`${w}x${h} ${key} case cards: one height, no overlap, inside the pane`,()=>withPage(w,h,key,async p=>gridOk(await gridCards(p))));
  for(const key of ['q:25100','pos:p3','obs:o1','plan:today'])await check('R4',`${w} ${key} short text`,()=>withPage(w,h,key,async p=>{const long=await p.evaluate(()=>{const bad=[];for(const root of document.querySelectorAll('.dv-case,.dv-alertbar')){const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);for(let n=walk.nextNode();n;n=walk.nextNode()){if(!n.textContent.trim())continue;const r=document.createRange();r.selectNodeContents(n);if([...r.getClientRects()].some(r=>r.width&&r.height)&&n.parentElement.getBoundingClientRect().top<innerHeight&&n.textContent.trim().split(/\s+/).length>12)bad.push(n.textContent)}}return bad});assert.deepEqual(long,[])}));
   // R5 re-baselined (T-1348, owner 22 Oct 15:13: "we should have card of enough size to show up details properly";
   // legibility beats density): the list wastes no height: it shows as many whole cards as its height holds (the card size
   // is desk-v2.css's --dv-row), and no header row sits over it any more (stage / tab / tier chips are gone)
   if(w<=1366)await check('R5',`${w} list density`,()=>withPage(w,h,'q:25100',async p=>{await paint(p);const v=await p.evaluate(()=>{const list=document.querySelector('.dv-list').getBoundingClientRect(),pitch=parseFloat(getComputedStyle(document.getElementById('desk-v2')).getPropertyValue('--dv-row'));const heads=[...document.querySelectorAll('.dv-list .dv-lanehead,.dv-list .dv-lanesum,.dv-list .dv-lane-empty')].filter(n=>n.offsetHeight&&n.getBoundingClientRect().top<list.bottom).reduce((a,n)=>a+n.getBoundingClientRect().height,0);return {rows:[...document.querySelectorAll('.dv-list .dv-row')].filter(n=>{const r=n.getBoundingClientRect();return r.height&&r.top>=list.top-.5&&r.bottom<=list.bottom+.5}).length,room:Math.floor((list.height-heads)/pitch),pitch,chips:document.querySelectorAll('.dv-desktabs,.dv-stagestrip,.dv-listhead').length}});assert.equal(v.chips,0,JSON.stringify(v));assert.ok(v.rows>=v.room-1&&v.rows>=3,JSON.stringify(v))}));
  await check('R6-market',`${w} market line and popover leave case fixed`,()=>withPage(w,h,'q:25100',async p=>{
   const line=p.locator('.dv-hdrrow');await expect(line).toBeVisible();const kids=await line.evaluate(n=>[...n.children].filter(c=>!c.hidden&&c.offsetWidth&&!c.classList.contains('dv-hdrpop')).map(c=>{const r=c.getBoundingClientRect();return Math.round(r.top+r.height/2)}));assert.ok(Math.max(...kids)-Math.min(...kids)<=4,`header chips on one line: ${kids}`);
   const before=(await p.locator('.dv-case').boundingBox()).y;await p.locator('.dv-ctxtoggle').click();await expect(p.locator('.dv-ctxpanel')).toBeVisible();
   assert.equal((await p.locator('.dv-case').boundingBox()).y,before);const r=await p.locator('.dv-ctxpanel').boundingBox();assert.ok(r.x>=0&&r.x+r.width<=w&&r.y+r.height<=h);
   await p.locator('.dv-ctxtoggle').click();await expect(p.locator('.dv-ctxpanel')).toBeHidden();
  }));
  await check('R6',`${w} strip and market line`,()=>withPage(w,h,'q:25100',async p=>{const x=await p.evaluate(()=>{const s=document.querySelector('.dv-strip'),kids=[...s.children].filter(n=>n.offsetWidth&&n.offsetHeight);return {widths:kids.map(n=>[n.className,Math.round(n.getBoundingClientRect().width)]),centres:[...new Set(kids.map(n=>Math.round(n.getBoundingClientRect().top+n.getBoundingClientRect().height/2)))],clipped:kids.filter(n=>{const r=n.getBoundingClientRect();return r.left<s.getBoundingClientRect().left||r.right>s.getBoundingClientRect().right}).map(n=>n.className),height:s.getBoundingClientRect().height}});assert.equal(x.centres.length,1,JSON.stringify(x));assert.deepEqual(x.clipped,[],JSON.stringify(x))}));
  await check('R9',`${w} type scale`,()=>withPage(w,h,'q:25100',async p=>{const sizes=await p.evaluate(()=>[...new Set([...document.querySelectorAll('#desk-v2 *')].filter(n=>n.offsetWidth&&n.offsetHeight).map(n=>parseFloat(getComputedStyle(n).fontSize)))].filter(n=>![12,14,16,20].includes(n)));assert.deepEqual(sizes,[])}));
  // T-891 (b): an Idea line whose level the ticket shows large (SL / T1 / T2) is listed on the ticket's levels row
  // (data-keys) instead of the Idea card; every other line is still a card row (F-2)
  await check('R10',`${w} stable ticket and complete facts`,()=>withPage(w,h,'q:25100',async p=>{const ticket=p.locator('.dv-ticket');await expect(ticket).toBeVisible();const before=await ticket.boundingBox();for(const k of ['2','4']){await p.keyboard.press(k);await expect(p.locator(`.dv-factcard.is-flash[data-step="${k==='2'?'idea':'risk'}"]`)).toBeVisible();assert.equal((await ticket.boundingBox()).y,before.y)}const mismatch=await p.evaluate(()=>{const row=window.MIA_DESK_V2.model().byKey.get(window.MIA_DESK_V2.state.selected),steps=window.MIA_DESK_MODEL.caseSteps(row,window.MIA_DESK_V2.api.src(),{now:Date.now()});const inTicket=(document.querySelector('.dv-ticket .dv-levels')?.dataset.keys||'').split('|').filter(Boolean);return steps.filter(s=>!s.na).flatMap(s=>(s.lines||[]).filter(l=>![...document.querySelectorAll(`.dv-factcard[data-step="${s.id}"] [data-key]`)].some(n=>n.dataset.key===l.k)&&!(s.id==='idea'&&inTicket.includes(l.k))).map(l=>`${s.id}:${l.k}`))});assert.deepEqual(mismatch,[])}));
 }
  // T-952: while the card's evidence read (GET /inbox/{event_id}) answers late (fixture 1.5 s, as under the gate's load), the
  // cards are measured as drawn from the answer (data-pending clear), never while they hold only "loading…" lines
  await check('R3','1366 q:25100 case cards with a late evidence read (T-952)',async()=>{await fetch(base+'__fixture/detail?mode=slow');try{await withPage(1366,768,'q:25100',async p=>{assert.equal(await p.evaluate(()=>document.querySelector('.dv-case').dataset.pending),'');gridOk(await gridCards(p));assert.equal(await p.locator('.dv-casebody .dv-factcard',{hasText:/^loading…$/}).count(),0)})}finally{await fetch(base+'__fixture/detail?mode=ok')}});
 // T-891 (b): the Idea card never repeats a level the ticket shows large (entry / stop / targets)
 for(const key of ['q:25100','wait:w1'])await check('R14',`1366 ${key} no level repeated in the Idea card`,()=>withPage(1366,768,key,async p=>{const v=await p.evaluate(()=>{const levels=[...document.querySelectorAll('.dv-ticket [data-field="entry"] .dv-lvlv,.dv-ticket [data-field="stop"] .dv-lvlv,.dv-ticket [data-field="target"] .dv-lvlv')].map(n=>n.textContent.trim()).filter(t=>/\d/.test(t));const idea=document.querySelector('.dv-factcard[data-step="idea"]');return {levels,dup:idea?[...idea.querySelectorAll('.dv-frow')].map(n=>n.textContent).filter(t=>levels.some(l=>t.includes(l))):['no Idea card']}});assert.ok(v.levels.length>=3,JSON.stringify(v));assert.deepEqual(v.dup,[],JSON.stringify(v.levels))}));
 // T-891 (c) / U-4 on the facts: a fact line (label + value) is at most 12 words and its value is never cut mid-phrase with
 // an ellipsis; the model's full wording stays in the value's tooltip
 for(const key of ['q:25100','q:25200','pos:p3','wait:w1','obs:o1'])await check('R4',`1366 ${key} fact lines <= 12 words, no cut value`,()=>withPage(1366,768,key,async p=>{const bad=await p.evaluate(()=>{const wc=s=>s.trim().split(/\s+/).filter(Boolean).length;return [...document.querySelectorAll('.dv-factcard .dv-frow')].map(n=>[n.querySelector('dt').textContent,n.querySelector('dd').textContent]).filter(([k,v])=>wc(k)+wc(v)>12||/\s…$/.test(v)).map(([k,v])=>`${k} | ${v}`)});assert.deepEqual(bad,[])}));
 // T-888: one alert line per event. The fixture's STOP_HIT on p3 is both an alerts-fx URGENT line and a desk CRITICAL line:
 // ONE line shows (CRITICAL, the higher severity); its Acknowledge clears both (one POST for the shared key, the URGENT
 // effect gone, nothing comes back on the next poll)
 await check('R16','1366 one line per event; Acknowledge clears both',()=>withPage(1366,768,'pos:p3',async p=>{try{
  await p.waitForFunction(()=>(window.MIA_ALERT_FX?.active()||[]).some(e=>e.id==='al-crit'));await paint(p);
  const lines=()=>p.evaluate(()=>[...document.querySelectorAll('.dv-alertbar .dv-banner,.dv-alertbar .fx-banner-item')].filter(n=>n.offsetWidth&&n.offsetHeight&&/25150/.test(n.textContent)&&/stop/i.test(n.textContent)).map(n=>n.textContent.trim()));
  const one=await lines();assert.equal(one.length,1,JSON.stringify(one));assert.match(one[0],/CRITICAL/);
  const before=posts.filter(x=>x.path.endsWith('/alerts/ack')&&x.key==='al-crit').length;
  await p.locator('.dv-alertbar .dv-banner.is-crit button',{hasText:/^Acknowledge$/}).click();
  await expect.poll(()=>p.evaluate(()=>(window.MIA_ALERT_FX.active()||[]).some(e=>e.id==='al-crit'))).toBe(false);
  await poll(p);assert.deepEqual(await lines(),[]);
  assert.equal(posts.filter(x=>x.path.endsWith('/alerts/ack')&&x.key==='al-crit').length,before+1,'one acknowledge POST for the shared key');
 }finally{f.resetAcks()}}));
 // T-888: the stale fixture (12 STALE PRICE lines) shows at most 3 non-CRITICAL lines and "+N more"; the CRITICAL line is never
 // capped; the ticket stays inside the no-scroll budget (spec 2.3); "+N more" opens the full list. An URGENT that is NOT the
 // same event as a desk CRITICAL (a stop on p5 the desk tiers ACTION) reads its whole short label, never "...: your plan"
 await check('R17','1366 stale: 3 lines + more, CRITICAL kept, ticket in budget, full labels',()=>withPage(1366,768,'pos:p3',async p=>{
  await p.route('**/api/orchestrator/monitor?**',async route=>{const response=await route.fetch(),body=await response.json();const original=body.alerts.find(a=>a.event_type==='STOP_HIT');body.alerts.push({...original,event_id:'t888-urgent',tier:'action',position_id:'p5',tradingsymbol:'NIFTY26O1325250CE'});await route.fulfill({json:body})});
  await fixture(p,'/__fixture/t589?on=1');try{await poll(p);await select(p,'pos:p3');
   await p.waitForFunction(()=>(window.MIA_ALERT_FX?.active()||[]).some(e=>e.id==='t888-urgent'));await paint(p);
   const v=await p.evaluate(()=>({fx:[...document.querySelectorAll('.dv-alertbar .fx-banner-item')].filter(n=>n.offsetHeight).map(n=>n.textContent),crit:[...document.querySelectorAll('.dv-alertbar .dv-banner.is-crit')].filter(n=>n.offsetHeight).length,more:document.querySelector('.dv-alertbar .fx-more:not([hidden])')?.textContent||'',caseTop:document.querySelector('.dv-case').getBoundingClientRect().top}));
   assert.ok(v.fx.length<=3,JSON.stringify(v));assert.match(v.more,/^\+\d+ more$/,JSON.stringify(v));assert.equal(v.crit,1,JSON.stringify(v));
   assert.ok(v.fx.some(t=>/Stop level reached: your plan says exit/.test(t)),JSON.stringify(v.fx));
   assert.ok(v.caseTop<=280,`case pane top ${v.caseTop} (spec 2.3 budget)`);await fields(p);
   await p.locator('.dv-alertbar .fx-more').click();const all=await p.locator('.dv-alertbar .fx-banner-item').count();assert.equal(all,v.fx.length+Number(v.more.match(/\d+/)[0]));
   await expect(p.locator('.dv-alertbar .fx-more')).toHaveText('Show fewer');await p.locator('.dv-alertbar .fx-more').click();assert.equal(await p.locator('.dv-alertbar .fx-banner-item').count(),v.fx.length);
  }finally{await fixture(p,'/__fixture/t589?on=0')}}));
 await check('R2','sound unlock keeps alert-row height stable',()=>withPage(1366,768,'q:25100',async p=>{
  const bar=p.locator('.dv-alertbar'),before=(await bar.boundingBox()).height;
  await p.locator('.dv-casehead h2').click();await poll(p);await paint(p);
  assert.equal((await bar.boundingBox()).height,before);
 }));
 await check('R2','more CRITICAL opens every alert, never Snooze',()=>withPage(1366,768,'pos:p3',async p=>{
  await p.route('**/api/orchestrator/monitor?**',async route=>{const response=await route.fetch(),body=await response.json();const original=body.alerts.find(a=>a.event_type==='STOP_HIT');body.alerts.push(...[0,1,2].map(i=>({...original,event_id:`extra-critical-${i}`,position_id:`p${i}`,tradingsymbol:body.active[i].tradingsymbol})));await route.fulfill({json:body})});
  await poll(p);const more=p.locator('.dv-alertbar button').filter({hasText:/more CRITICAL/});await expect(more).toBeVisible();await more.click();const dialog=p.getByRole('dialog',{name:'All CRITICAL alerts'});await expect(dialog).toBeVisible();assert.equal(await dialog.locator('li').count(),4);assert.equal(await dialog.locator('button').filter({hasText:/Snooze/}).count(),0);await p.keyboard.press('Escape');await expect(dialog).toBeHidden();
 }));
 // T-959: the one age format (desk-format ageLabel, shared with the client) reads "47 min", not the old "47m"
 await check('R7','stale and numeric formats',()=>withPage(1366,768,'q:25100',async p=>{await expect(p.locator('.dv-factcard[data-step="risk"]')).toContainText('₹1,433');await expect(p.locator('.dv-factcard[data-step="evidence"]')).toContainText('0.5%');await fixture(p,'/__fixture/t589?on=1');try{await poll(p);await select(p,'pos:p3');await expect(p.locator('.dv-ticket [data-field="age"]')).toContainText('STALE 47 min');await expect(p.locator('.dv-kite')).toContainText('Kite STALE 47 min')}finally{await fixture(p,'/__fixture/t589?on=0')}}));
 await check('R8','fresh stale closed glyphs',()=>withPage(1366,768,'pos:p3',async p=>{try{await expect(p.locator('.dv-ticket [data-field="age"]')).toContainText('●');await fixture(p,'/__fixture/t589?on=1');await poll(p);await expect(p.locator('.dv-ticket [data-field="age"]')).toContainText('⏸');await expect(p.locator('.dv-ticket [data-field="age"]')).toContainText('STALE');await fixture(p,'/__fixture/t589?on=0');await fixture(p,'/__fixture/session?mode=CLOSED');await p.clock.setFixedTime(new Date(istAt('16:30')));await p.reload();await select(p,'pos:p3');await expect(p.locator('.dv-ticket [data-field="age"]')).toContainText('CLOSED')}finally{await fixture(p,'/__fixture/t589?on=0');await fixture(p,'/__fixture/session?mode=LIVE')}}));
 await check('R11','no personal limits/P&L/orders; recorded-only decision',()=>withPage(1366,768,'q:25100',async p=>{const before=posts.filter(x=>x.path.endsWith('/25100/approve')).length;await Promise.all([p.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/25100/approve')&&r.request().method()==='POST'),p.locator('.dv-hdec button').filter({hasText:/^Track this trade$/}).click()]);assert.equal(posts.filter(x=>x.path.endsWith('/25100/approve')).length,before+1);for(const key of ['q:25200','q:25250','pick:1','obs:o1']){await select(p,key);assert.equal(await p.locator('.dv-casehead button').filter({hasText:/^Track this trade$|^Reject$/}).count(),0)}await select(p,'pos:p3');const text=await p.locator('#desk-v2').innerText();assert.doesNotMatch(text,/\b1R\b|1 R =|daily budget|risk percent/i);assert.doesNotMatch(text,/P&L[^\n]*₹/i);const buttons=await p.locator('.dv-case button,.dv-banners button').allTextContents();assert.ok(!buttons.some(t=>/^(buy|sell|exit|place|order)\b/i.test(t)));await p.keyboard.press('a');await expect.poll(()=>posts.some(x=>x.path.endsWith('/alerts/ack')&&x.key==='al-crit')).toBe(true);assert.equal(await p.locator('.dv-case button').filter({hasText:/Snooze/}).count(),0)}));
 await check('R12','loading/detail failure/down/read-only states',async()=>{const ctx=await browser.newContext({viewport:{width:1366,height:768},timezoneId:'Asia/Kolkata'});await ctx.clock.setFixedTime(new Date(T0));const p=await ctx.newPage();let release;const pending=new Promise(r=>release=r);await p.route('**/api/orchestrator/monitor?**',async r=>{await pending;await r.continue()});try{await p.goto(base+'?desk=v2');await expect(p.locator('.dv-skeleton-row')).toHaveCount(5);await expect(p.locator('.dv-case')).toContainText('Loading desk');release();await p.waitForSelector('.dv-row');await fixture(p,'/__fixture/detail?mode=fail');await select(p,'q:25200');await expect(p.locator('.dv-facts')).toContainText('Evidence read failed');await p.route('**/api/orchestrator/monitor?**',r=>r.fulfill({status:503,json:{detail:'SIMULATED down'}}));await poll(p);await expect(p.locator('.dv-alertbar')).toContainText('Orchestrator DOWN');await fixture(p,'/__fixture/detail?mode=ok');await p.unroute('**/api/orchestrator/monitor?**');await p.goto(base.replace('127.0.0.1','desk-fixture.test')+'?desk=v2');await p.waitForSelector('.dv-row');await select(p,'q:25100');await expect(p.locator('.dv-ticket')).toContainText('READ-ONLY');assert.equal(await p.locator('.dv-ticket button').filter({hasText:/^Track this trade$|^Reject$/}).count(),0)}finally{release?.();await ctx.close()}});
 for(const [w,h] of [[1366,768],[1920,1080]])await check('R13',`${w} CLS across twenty polls`,async()=>{f.resetAcks();await withPage(w,h,'q:25100',async p=>{await p.locator('.dv-tourchip').waitFor({state:'attached'});await paint(p);await p.evaluate(()=>{window.__rerampCLS=0;window.__rerampSources=[]});for(let i=0;i<20;i++)await poll(p);assert.equal(await p.evaluate(()=>window.__rerampCLS),0,JSON.stringify(await p.evaluate(()=>window.__rerampSources)))})});
 // T-870 / T-872: the staged fixture idea's ticket shows its family's measured edge as ONE chip (basis and study detail in
 // its tooltip) and the Evidence card lists the rule basis; an idea with no family says so; a failed read says "Measured:
 // unavailable" (never blank, never proven). SIMULATED study numbers (desk-fixture.cjs familyEvidence).
 await check('R19','1366 staged idea: measured chip, basis in Evidence, unavailable on a failed read',()=>withPage(1366,768,'q:25100',async p=>{try{
  const chip=p.locator('.dv-ticket [data-field="measured"]');await expect(chip).toHaveText('Measured: below chance (46.4% vs 51.9%, 121 held-out sessions, MODELLED)');
  assert.equal(await chip.getAttribute('data-verdict'),'BELOW_CHANCE');const tip=await chip.getAttribute('title');
  assert.match(tip,/rules fitted to 15 alerts of an external app/);assert.match(tip,/46\.4% vs 51\.9%/);assert.match(tip,/never a gate/);
  const box=await chip.boundingBox(),pane=await p.locator('.dv-case').boundingBox();assert.ok(box&&box.y+box.height<=768&&box.x+box.width<=pane.x+pane.width+1,JSON.stringify({box,pane}));
  const ev=p.locator('.dv-factcard[data-step="evidence"]');await expect(ev).toContainText('rules fitted to 15 alerts of an external app');await expect(ev).toContainText('below chance');
  await expect(p.locator('.dv-hdec button').filter({hasText:/^Track this trade$/})).toBeVisible();   // never a gate: the idea stays approvable
  await select(p,'q:25150');await expect(p.locator('.dv-ticket [data-field="measured"]')).toHaveText('Measured: family not stated');
  await fixture(p,'/__fixture/familyevidence?mode=fail');await p.evaluate(()=>window.MIA_DESK_POLL.refreshNow('/api/orchestrator/family-evidence'));await select(p,'q:25100');
  await expect(p.locator('.dv-ticket [data-field="measured"]')).toHaveText('Measured: unavailable');
  assert.equal(await p.locator('.dv-ticket').filter({hasText:/\bproven\b/i}).count(),0);
 }finally{await fixture(p,'/__fixture/familyevidence?mode=ok')}}));
 // T-900 (T-758 acceptance): a position with a broker GTT plan shows it as a VISIBLE "Broker GTT" fact line on My trade,
 // beside MIA's stop: on the laptop facts card (inside the viewport) and on the phone's box face (390 px, where the facts
 // grid is not used and the line was only inside the collapsed step). Text only in a note or tooltip does not count.
 // SIMULATED GTT on the fixture's p3 (no fixture-file change).
 for(const [w,h] of [[1366,768],[1920,1080],[390,844]])await check('R20',`${w} broker GTT line visible on My trade`,()=>withPage(w,h,'pos:p3',async p=>{
  await p.route('**/api/orchestrator/monitor?**',async route=>{const response=await route.fetch(),body=await response.json();const r=body.active.find(x=>x.position_id==='p3');r.broker_gtt={status:'AVAILABLE',as_of:body.as_of,triggers:[{label:'STOP_TRIGGER',trigger:88,price:87.5,quantity:65,covers_position:true},{label:'TARGET_TRIGGER',trigger:130,price:129.5,quantity:65,covers_position:true}]};await route.fulfill({json:body})});
  await poll(p);await select(p,'pos:p3');
  const gtt=p.locator('.dv-case :is(.dv-factcard[data-step="trade"] .dv-frow[data-key="Broker GTT"], .dv-box[data-step="trade"] .dv-bfacts dd[data-key="Broker GTT"])');
  await expect(gtt).toHaveCount(1);await expect(gtt).toBeVisible();
  await expect(gtt).toContainText('SL 88.00');await expect(gtt).toContainText('Target 130.00');await expect(gtt).toContainText('qty 65');
  // T-1348: case cards keep one height and their content scrolls inside: bring the line into view first, then it must be whole
  if(w>=1366){await gtt.scrollIntoViewIfNeeded();await expect(gtt).toBeInViewport({ratio:1})}
 }));
 // spec 8.3 evidence (fixture only): the after set, same names as docs/designs/screens/2026-10-16-desk-reramp/before-*
 const SHOTS=process.env.SHOTS||path.join(require('node:os').tmpdir(),'desk-reramp-shots');fs.mkdirSync(SHOTS,{recursive:true});
 for(const [w,h] of SIZES){const name=w===1536&&h===730?'1536x730':String(w);
  for(const [what,key] of [['idea','q:25100'],['position','pos:p3']])await withPage(w,h,key,p=>p.screenshot({path:path.join(SHOTS,`after-${name}-${what}.png`)}));
  if(w===1366||w===1920)await withPage(w,h,'pos:p3',async p=>{await fixture(p,'/__fixture/t589?on=1');try{await poll(p);await select(p,'pos:p3');await p.screenshot({path:path.join(SHOTS,`after-${name}-stale.png`)})}finally{await fixture(p,'/__fixture/t589?on=0')}});
 }
 }finally{await browser.close();f.server.close()}
 if(failures.length)throw Error(failures.join('\n'));console.log('desk-reramp: all enabled assertions passed');
})().catch(e=>{console.error(e);process.exit(1)});
