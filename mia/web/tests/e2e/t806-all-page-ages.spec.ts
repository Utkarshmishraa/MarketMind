import {test, expect, type Page} from './support/test';
import {openAlerts} from './support/shell-fixtures';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH, configContextFixture} from './support/config-context';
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
    if (p === SHELL_MACHINE_PATH) return route.continue();
    if (p.endsWith(CONFIG_CONTEXT_PATH)) return json({...configContextFixture(), insight: F.CONTEXT_CONFIG});   // T-1208
    if(p.endsWith('/kite/status')) return json({connected:true,hasCredentials:true});
    if(p.endsWith('/session/mode')) return json({mode:'LIVE',session:'ACTIVE',trading_day:true,calendar_verified:true,label:'LIVE'});
    if(p.endsWith('/market/indices')) return json({...F.INDICES,indices:F.INDICES.indices.map(r=>({...r,timestamp:FUTURE}))});
    if(p.endsWith('/settings-overview')) return json({settings:[{id:'engine.mode',value:'observe',display:'observe'}]});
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

for(const route of ['/dashboard','/market-insight','/chart','/personal-trades','/system?view=checks','/ai/news','/portfolio']) {
  test(`T-806 ${route} clamps future source ages and explains the skew`,async({page})=>{
    await mock(page); await page.goto(route);
    // T-1399: Kite and the index ages are shown once, in the shell's Market & status panel
    const panel=page.getByTestId('market-panel');
    await expect(panel.locator('[data-chip="kite"]')).toHaveAttribute('title',TITLE);
    const niftyAge=panel.locator('tr[data-index="NIFTY 50"] td').last();
    await expect(niftyAge).toHaveText('0 s');
    await expect(niftyAge).toHaveAttribute('title',TITLE);
    // T-1394 port: the Dashboard's index cards carry the clamped age; the skew explanation is on the panel row (above)
    // T-1445: a fresh (clamped, never negative) card shows no age chip; its tooltip carries the exact time
    if(route==='/dashboard') {await expect(page.locator('[data-card="n50"] .ui-card-head .ui-age')).toHaveCount(0);await expect(page.locator('[data-card="n50"] .ui-card-title')).toHaveAttribute('title',/updated \d\d:\d\d:\d\d/);}
    // T-1394 port: the PCR card became the "Puts vs calls" KPI (its age clamps, no title); the page's own source ages are
    // the freshness chips of its cards (OI ladder, change in OI), which keep the clamped "0 s" and the skew explanation
    if(route==='/market-insight') {
      await expect(page.locator('[data-kpi="pcr"] .ui-kpi-age')).not.toContainText('-');
      await expect(page.locator('.ui-grid [data-fresh][title]').filter({hasText:/0 s$/}).first()).toHaveAttribute('title',new RegExp(TITLE),{timeout:30_000});   // the cards are placed once the OI / ATM / session reads answer (CLS 0)
    }
    // T-1510 / T-1445: the chart pill shows no ticking seconds; the clamped age (0 s, never negative) and the skew are its tooltip
    if(route==='/chart') {await expect(page.getByTestId('live-chart-last-price')).toHaveAttribute('title',new RegExp(`0 s since the last tick · ${TITLE}`));await expect(page.getByTestId('live-chart-last-price')).not.toContainText(/\d+ s\b/);}
    if(route === '/personal-trades') {await expect(page.getByTestId('pt-status').locator('span').first()).toHaveAttribute('title',TITLE);await expect(page.getByTestId('row-underlying-spot')).toHaveAttribute('title',TITLE);}
    if(route==='/system?view=checks') {   // T-1072: the full checks tab
      const dataCheck=page.locator('[data-check="data"]');
      await expect(dataCheck).toHaveAttribute('title',TITLE);
      await expect(dataCheck).toContainText('Kite quote age 0 s');
    }
    // T-1394 port (T-1403): /ai/news redirects to News › India; the Region select became the India · World header tabs.
    // The fixture story has no region (Global), so it is on World
    if(route==='/ai/news') {await page.getByTestId('page-tabs').getByRole('link',{name:'World',exact:true}).click();
      await expect(page.locator('article time[title]').filter({hasText:/0 s ago/})).toHaveAttribute('title',TITLE);}
    await expect(page.locator('body')).not.toContainText(/(?:^|[·\s])-[0-9]+(?:\.[0-9]+)? s(?: ago| old)?/);
  });
}
test('T-806 the header clock and Refresh explain a future refresh stamp',async({page})=>{
  await mock(page);await page.goto('/ai/news');
  await expect(page.locator('[data-chip="clock"]')).toBeVisible();
  await page.evaluate(future=>window.dispatchEvent(new CustomEvent('mia-refreshed',{detail:{at:Date.parse(future)}})),FUTURE);
  const refresh=page.getByRole('button',{name:"Refresh this page's data (read-only)",exact:true});
  await expect(refresh).toHaveAttribute('title',new RegExp(TITLE));
  await expect(page.locator('[data-chip="clock"]')).toHaveAttribute('title',new RegExp(TITLE));
});


test('T-806 the Alert box explains a future event stamp',async({page})=>{
  await mock(page);
  await page.route('**/api/orchestrator/monitor**',route=>route.fulfill({json:{view:'alerts',
    alerts:[{event_id:'future-stop-fixture',event_type:'STOP_HIT',category:'PERSONAL_TRADE',position_id:'fixture',tradingsymbol:'NIFTY26O1922900CE',event_at:FUTURE}],
    active:[{position_id:'fixture',tradingsymbol:'NIFTY26O1922900CE',side:'BUY',avg_price:100,current_stop:99,ltp:98}],queue:{items:[]}}}));
  await page.route('**/api/orchestrator/alerts/acks**',route=>route.fulfill({json:{acks:[]}}));
  await page.goto('/ai/news');
  await openAlerts(page);   // T-2116: the alerts rail is closed on load; the header's alert icon opens it
  // T-1399: the alert is an item in the one Alert box; its time line clamps to 0 s and says why
  const item=page.getByTestId('alert-box').locator('[data-alert="future-stop-fixture"]');
  const when=item.locator('[title]').filter({hasText:/0 s/}).first();
  await expect(when).toContainText('· 0 s');
  await expect(when).toHaveAttribute('title',TITLE);
});
