import {test, expect, type Page} from './support/test';
import * as F from '../market-insight-fixtures.js';
const NOW='2026-10-15T07:00:00Z';
const FUTURE=new Date(Date.parse(NOW)+6000).toISOString();
const TITLE='source clock ahead of this PC by 6 s';
const position={id:'future-fixture',status:'OPEN',tradingsymbol:'NIFTY26O1922900CE',display_name:'NIFTY CE (SIMULATED)',
  underlying:'NIFTY',exchange:'NFO',kind:'OPTION',side:'BUY',quantity:65,lot_size:65,avg_price:100,ltp:101,pnl:65,
  opened_at:new Date(Date.parse(NOW)-3600_000).toISOString(),underlying_ltp:23000,underlying_as_of:FUTURE,
  levels:{status:'UNAVAILABLE',targets:[]},risk_now:{},events:[]};

async function mock(page:Page) {
  await page.clock.setFixedTime(new Date(NOW));
  await page.addInitScript(({future}) => {
    class FixtureEventSource extends EventTarget {
      onmessage:any=null; onerror:any=null; readyState=1;
      constructor(url:string) {super();queueMicrotask(() => {
        if(url.includes('/prices/stream')) this.onmessage?.({data:JSON.stringify({ws:{connected:true},prices:[
          {symbol:'NIFTY26O1922900CE',exchange:'NFO',ltp:101,ageSeconds:-6,priceAt:future},
          {symbol:'NIFTY',exchange:'NSE',ltp:23000,ageSeconds:-6,priceAt:future}]})});
      });}
      close() {this.readyState=2;}
    }
    (window as any).EventSource=FixtureEventSource;
  },{future:FUTURE});
  await page.route('**/*',route=>{
    const p=new URL(route.request().url()).pathname;
    if(!p.startsWith('/api/')&&!p.startsWith('/mia-backend/')) return route.continue();
    const json=(body:any)=>route.fulfill({json:body});
    if(p==='/api/shell/context') return route.continue();
    if(p.endsWith('/kite/status')) return json({connected:true,hasCredentials:true});
    if(p.endsWith('/session/mode')) return json({mode:'LIVE',session:'ACTIVE',trading_day:true,calendar_verified:true,label:'LIVE'});
    if(p.endsWith('/market/indices')) return json({...F.INDICES,indices:F.INDICES.indices.map(r=>({...r,timestamp:FUTURE}))});
    if(p.endsWith('/data-sources')) return json({selection:{market_data:'KITE'}});
    if(p.endsWith('/settings-overview')) return json({settings:[{id:'rules.trading_mode',value:'SHADOW',display:'SHADOW'}]});
    if(p.endsWith('/market-insight/context')) return json(F.CONTEXT_CONFIG);
    if(p.endsWith('/market/session')) return json(F.OPEN);
    if(p.endsWith('/fyers/status')) return json(F.PROVIDER);
    if(p.endsWith('/analytics/NIFTY')) return json({...F.OI,timestamp:FUTURE,snapshot_last:FUTURE});
    if(p.endsWith('/atm-signals')) return json({...F.ATM,timestamp:FUTURE,data:F.ATM.data.map(r=>({...r,timestamp:FUTURE,snapshot_last:FUTURE}))});
    if(p.endsWith('/snapshots/status')) return json({date:'2026-10-15',symbols:{NIFTY:{last:FUTURE}}});
    if(p.endsWith('/personal/positions')) return json({as_of:NOW,items:[position],sync:{last_sync_status:'OK',last_sync_at:FUTURE,last_ok_sync_at:FUTURE},quote:{state:'LIVE'}});
    if(p.endsWith('/personal/prices')) return json({items:[]});
    if(p.endsWith('/candles/history')) return json({source:'SIMULATED',symbol:'NIFTY',candles:[{time:Date.parse(NOW)/1000-600,open:100,high:102,low:99,close:101,volume:1000}]});
    if(p.endsWith('/news')) return json({items:[{id:'fixture',title:'SIMULATED future-dated report',source:'Fixture',publishedAt:FUTURE}],total:1,page:{hasMore:false}});
    return json({items:[],settings:[],checks:[],alerts:[],active:[],queue:{items:[]}});
  });
}

for(const route of ['/dashboard','/market-insight','/chart','/personal-trades?pt=v2','/personal-trades?pt=v1','/system?view=checks','/news','/portfolio']) {
  test(`T-806 ${route} clamps future source ages and explains the skew`,async({page})=>{
    await mock(page); await page.goto(route);
    const shell=page.locator('[data-chip="kite"]');
    await expect(shell).toHaveAttribute('title',TITLE);
    await expect(shell).toContainText('0 s');
    if(route==='/dashboard') {await expect(page.locator('[data-region="idx"]')).toHaveAttribute('title',TITLE);}
    if(route==='/market-insight') {await expect(page.locator('[data-card="pcr"] [title]').filter({hasText:/0 s/}).first()).toHaveAttribute('title',TITLE);}
    if(route==='/chart') {await expect(page.getByTestId('chart-v2-last-price')).toHaveAttribute('title',TITLE);await expect(page.getByTestId('chart-v2-last-price')).toContainText('0 s');}
    if(route.includes('pt=v2')) {await expect(page.getByTestId('pt-status').locator('span').first()).toHaveAttribute('title',TITLE);await expect(page.getByTestId('row-underlying-spot')).toHaveAttribute('title',TITLE);}
    if(route.includes('pt=v1')) {await expect(page.locator('header [title]').filter({hasText:/Kite read/}).first()).toHaveAttribute('title',TITLE);}
    if(route==='/system?view=checks') {   // T-1072: the full checks tab
      const dataCheck=page.locator('[data-check="data"]');
      await expect(dataCheck).toHaveAttribute('title',TITLE);
      await dataCheck.locator('details > summary').click();
      await expect(dataCheck).toContainText('Kite quote age 0 s');
    }
    if(route==='/news') {await expect(page.locator('article time[title]').filter({hasText:/0 s ago/})).toHaveAttribute('title',TITLE);}
    await expect(page.locator('body')).not.toContainText(/(?:^|[·\s])-[0-9]+(?:\.[0-9]+)? s(?: ago| old)?/);
  });
}
for(const shell of ['v1','v2']) {
 test(`T-806 ${shell} refresh header explains a future refresh stamp`,async({page})=>{
   await mock(page);await page.goto(`/news?shell=${shell}`);
   await expect(page.locator('[data-chip="clock"]')).toBeVisible();
   await page.evaluate(future=>window.dispatchEvent(new CustomEvent('mia-refreshed',{detail:{at:Date.parse(future)}})),FUTURE);
   const refresh=page.getByRole('button',{name:"Refresh this page's data (read-only)",exact:true});
   await expect(refresh).toHaveAttribute('title',TITLE);
   if(shell==='v1') await expect(refresh).toContainText('0 s');
 });
}


test('T-806 the shared critical banner explains a future event stamp',async({page})=>{
  await mock(page);
  await page.route('**/api/orchestrator/monitor**',route=>route.fulfill({json:{
    alerts:[{event_id:'future-stop-fixture',event_type:'STOP_HIT',category:'PERSONAL_TRADE',position_id:'fixture',tradingsymbol:'NIFTY26O1922900CE',event_at:FUTURE}],
    active:[{position_id:'fixture',tradingsymbol:'NIFTY26O1922900CE',side:'BUY',avg_price:100,current_stop:99,ltp:98}],queue:{items:[]}}}));
  await page.route('**/api/orchestrator/alerts/acks**',route=>route.fulfill({json:{acks:[]}}));
  await page.goto('/news');
  const banner=page.getByTestId('global-alert-visible-text');
  await expect(banner).toHaveAttribute('title',TITLE);
  await expect(banner).toContainText('0 s');
});
