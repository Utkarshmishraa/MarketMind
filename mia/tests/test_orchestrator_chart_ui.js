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
  function node() { return {textContent:'', value:'5', children:[], isConnected:true, width:400,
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
