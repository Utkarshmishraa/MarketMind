// SIMULATED UI fixtures; never market or approval evidence.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const dashboard = path.join(__dirname, '../orchestrator/dashboard');
const source = name => fs.readFileSync(path.join(dashboard, name), 'utf8');
// Drain the whole async chain (several awaited fetch/readMarketJson steps): one setImmediate was timing-dependent.
const flush = async () => { for (let i = 0; i < 25; i++) await new Promise(resolve => setImmediate(resolve)); };
function fixture() {
  const nodes = new Map(), events = new Map(), charts = [];
  function node() { return {style:{}, textContent:'', value:'5', children:[], isConnected:true, width:400,
    appendChild(n){this.children.push(n);}, before(){}, replaceChildren(){this.children=[];},
    setAttribute(){}, addEventListener(name,fn){this[name]=fn;}, closest(){return {hidden:false};},
    getBoundingClientRect(){return {width:this.width};}}; }
  const document = {hidden:false, createElement:node, getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}};
  const window = {readMarketJson:async response=>response.json(), addEventListener:(name,fn)=>events.set(name,fn),
    MIA_IST:{tick(){return '';},time(){return '';}}, MIA_OVERLAYS:{add(){return {};},update(){},markers(){return [];}}};   // dashboard.js globals (SIMULATED stubs)
  const context = {document,window,console,URLSearchParams,Date,Map,Number,JSON,setInterval(){}, requestAnimationFrame:fn=>fn(),
    LightweightCharts:{createChart(container,options){const chart={options,fits:0,data:[],remove(){},timeScale(){return {fitContent:()=>chart.fits++};},addCandlestickSeries(){return {setData:data=>chart.data.push(data),createPriceLine(){}};}};charts.push(chart);return chart;}}};
  const html = source('index.html');
  vm.runInNewContext(html.slice(html.indexOf('window.fitMarketChart'),html.indexOf('</script>',html.indexOf('window.fitMarketChart'))),context);
  return {context,document,window,nodes,events,charts,node};
}
test('every chart is created through MIA_CHART with the wheel disabled (T-254)',()=>{
  const f=fixture(), canvas=f.node();
  f.window.MIA_CHART.create(canvas,{height:100,handleScroll:{mouseWheel:true},handleScale:{mouseWheel:true}});
  const o=f.charts[0].options;
  assert.equal(o.handleScroll.mouseWheel,false);assert.equal(o.handleScale.mouseWheel,false);
  assert.equal(o.handleScale.pinch,true);assert.equal(o.height,100);
});
test('hidden/detached chart never fits until container is visible',()=>{
  const f=fixture(), canvas=f.node(),chart={timeScale:()=>({fitContent:()=>fits++})};let fits=0;
  canvas.width=0;f.window.fitMarketChart(chart,canvas);assert.equal(fits,0);
  canvas.width=400;f.window.fitMarketChart(chart,canvas);assert.equal(fits,1);
  canvas.isConnected=false;f.window.fitMarketChart(chart,canvas);assert.equal(fits,1);
});
test('related chart retains successful frame when another provider request fails',async()=>{
  const f=fixture();f.context.fetch=async url=>({ok:!url.includes('15m'),json:async()=>url.includes('/related?')?{items:[{instrument_token:1,provider_symbol:'SIMULATED:NIFTY'}]}:url.includes('/quotes?')?{quotes:[]}:{detail:'SIMULATED failure',candles:[{time:1,open:1,high:2,low:1,close:2}]}});
  vm.runInNewContext(source('related-charts.js'),f.context);
  await f.events.get('watch-contract')({detail:{instrument_token:1}});await flush();
  assert.equal(f.charts[0].data.length,1);assert.equal(f.charts[1].data.length,0);
  f.charts.forEach(chart=>assert.equal(chart.options.localization.locale,'en-IN'));
});
test('populated replay overrides host browser locale when constructing chart',async()=>{
  const f=fixture();f.context.fetch=async()=>({ok:true,json:async()=>({timeline:[{candle:{open_time:'2026-10-02T03:45:00Z',open:1,high:2,low:1,close:2},timestamp:'2026-10-02T03:50:00Z',spot:2,regime:'SIMULATED',recorded_decisions:[],blocks:[]}],summary:{candles_replayed:1,recorded_alerts:0},limitations:['SIMULATED fixture']})});
  vm.runInNewContext(source('replay-view.js'),f.context);f.events.get('workspace-visible')({detail:'Replay'});await flush();   // T-254: loads on the first visit to the tab
  assert.equal(f.charts.length,1);assert.equal(f.charts[0].options.localization.locale,'en-IN');
  assert.equal(f.charts[0].data[0].length,1);
});
test('empty replay disables controls without dereferencing a missing chart',async()=>{
  const f=fixture();f.context.fetch=async()=>({ok:true,json:async()=>({timeline:[],summary:{candles_replayed:0,recorded_alerts:0},limitations:[]})});
  vm.runInNewContext(source('replay-view.js'),f.context);f.events.get('workspace-visible')({detail:'Replay'});await flush();
  assert.equal(f.charts.length,0);assert.equal(f.document.getElementById('replay-download').disabled,true);
  assert.equal(f.document.getElementById('replay-position').disabled,true);
});
test('replay defaults to the last completed session and explains an unavailable Kite (F7-07)',async()=>{
  const f=fixture(), asked=[];
  // Tuesday 6 Oct 2026 10:00 IST: today has no candles yet, so the default is Monday 5 Oct, never today.
  const RealDate=Date, fixed=RealDate.parse('2026-10-06T04:30:00Z');
  f.context.Date=class extends RealDate{constructor(...a){super(...(a.length?a:[fixed]));} static now(){return fixed;}};
  f.context.fetch=async(url,init)=>{asked.push(JSON.parse(init.body).session_date);return {ok:false,json:async()=>({detail:'Kite session expired or not logged in today.'})};};
  vm.runInNewContext(source('replay-view.js'),f.context);f.events.get('workspace-visible')({detail:'Replay'});await flush();
  assert.deepEqual(asked,['2026-10-05']);
  assert.match(f.document.getElementById('replay-summary').textContent,/Kite replay unavailable/);
  assert.equal(f.document.getElementById('replay-chart').style.display,'none');
});
test('R-090 alert load control is config-driven and keeps CRITICAL always visible',()=>{
  const view=source('ideas-view.js')+source('alerts-panel.js'),alarm=source('trade-alarm.js');
  for(const key of ['alerts_policy','alert_stats','sound_min_gap_seconds','queue_visible_max','quiet_until','group_window_seconds'])assert.match(view,new RegExp(key));
  assert.match(view,/tier === 'critical' \? null : open\.get\(key\)/);          // CRITICAL is never grouped
  assert.match(view,/document\.title = critical \?/);                              // tab title counts CRITICAL only
  assert.match(view,/if \(newCritical && ctx\.soundBox\.checked && soundAllowed\(\)\) beep\(\)/);   // sound: critical only, gated
  assert.doesNotMatch(view,/alert-row[^\n]*is-new|node\.classList\.add\('is-new'\)/);   // no flashing alert rows
  assert.match(alarm,/MIA_SOUND_GATE/);                                           // trade-alarm shares the one-sound-per-gap gate
  assert.doesNotMatch(view+alarm,/gap\s*[:=]\s*\d{2,}\b/);                         // the gap value comes from alerts.yaml only
});
test('ideas-view adopts the T-283 hooks and the T-335 / T-278 labels, text only (SIMULATED source checks)',()=>{
  const view=source('ideas-view.js')+source('alerts-panel.js'), acks=source('alert-acks.js');
  for(const needle of ['isAckedGroup','MIA_ALERT_ACKS?.ack?.','isSnoozed','mia-alert-acks','dataset.groupId','Current stop','Initial stop','INVALID_LEVELS','LIQUIDITY_','approval-quote','mia-observed-counts','Early-exit warning'])
    assert.ok(view.includes(needle),`ideas-view.js lacks ${needle}`);
  for(const needle of ['isAckedGroup','isSnoozed','ack:','mia-alert-acks','row.dataset.groupId'])
    assert.ok(acks.includes(needle),`alert-acks.js lacks ${needle}`);
  assert.ok(!/innerHTML|insertAdjacentHTML/.test(view+acks),'server text is written with textContent only');
  assert.ok(!/place_order|modify_order|cancel_order/.test(view+acks));
});
test('lot size comes from the payload and the partial-score / sizing hooks exist (SIMULATED source checks)',()=>{
  const view=source('ideas-view.js'), picks=source('picks-panel.js');
  for(const needle of ['lotOf(','idea-lot','Sizing (info)','approval-sizing','by cash','break_even_hit_rate_after_costs','item.risk_day','planned_risk_per_lot'])assert.ok(view.includes(needle),`ideas-view.js lacks ${needle}`);
  // T-400.10: the removed rupee test-value fields and wordings are gone from the old dashboard (no ₹1,500 / ₹2,500 anywhere)
  const old=['ideas-view.js','dashboard.js','coach.js','plan-panel.js','alerts-fx.js','coach-content.json'].map(source).join('\n');
  for(const gone of ['max_daily_loss_rupees','max_risk_per_trade_rupees','daily_loss_limit_rupees','ceilings still decide','personal daily loss amount','per-trade amount','Personal guardrails (advisory','1R available','daily budget left','your 1R'])
    assert.ok(!old.includes(gone),`old dashboard still has ${gone}`);
  assert.ok(!/(^|[^\d,.])(1,?500|2,?500)(?![\d,])/m.test(old.split('\n').filter(l=>!l.includes('setTimeout')).join('\n').replace(/26OCT1500CE/g,'')),'no 1,500 / 2,500 rupee figure');
  assert.ok(picks.includes('score_missing')&&picks.includes('pk-partial')&&picks.includes('Lot ${lot}'));
  assert.ok(!/\b65\b/.test(view+picks.replace(/\d{2,}\.\d+/g,'')),'no hardcoded lot size');
});
