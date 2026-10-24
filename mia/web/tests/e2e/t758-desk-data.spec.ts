import {test, expect} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const DASH = process.env.DESK_DATA_ASSET_ROOT || path.resolve(process.cwd(), '../orchestrator/dashboard');
const AT = '2026-10-14T04:35:00Z';
// T-900: desk-view.js is loaded as index.html loads it (between desk-model.js and desk-v2.js); without it desk-v2.js fell back
// to the pre-T-886 step boxes at every width, so this fixture did not test the Desk that ships on a laptop.
const assets = ['desk-format.js', 'desk-rows.js', 'desk-model.js', 'desk-view.js', 'desk-poll.js', 'desk-v2.js', 'desk-v2.css', 'dashboard.css'];
// T-1398 / T-1401: the Desk template loads the one-layout modules as the Orchestrator serves them (api.py: /ui-layout.js and
// /ui-core/* from mia/web/lib, ui-kpi / ui-drawer / ui-grid / ui-tokens.css from the dashboard folder). Without them the
// fixture Desk had no KPI strip and no breakpoint ("Failed to fetch dynamically imported module ui-layout.js"), so it was
// not the Desk that ships.
const UI_LIB = process.env.DESK_DATA_UI_LIB || path.resolve(process.cwd(), 'lib');
const templateAssets = ['ui-kpi.js', 'ui-drawer.js', 'ui-grid.js', 'ui-tokens.css'];

for (const [width, height] of [[1920,1080],[1366,768],[390,844]]) {
  test(`current Desk watch and broker plan at ${width}`, async ({page}) => {
    await page.setViewportSize({width,height});
    await page.clock.setFixedTime(new Date(AT));
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    const broker = {status:'AVAILABLE',as_of:AT,triggers:[
      {label:'STOP_TRIGGER',trigger:8,price:7.9,quantity:2,covers_position:true},
      {label:'TARGET_TRIGGER',trigger:12,price:11.9,quantity:2,covers_position:true}]};
    const active = {key:'p1',position_id:'p1',name:'SYNTHETIC CE',tradingsymbol:'SYNTHETIC_CE',exchange:'NFO',kind:'OPTION',
      side:'BUY',quantity:2,lots:1,lot_size:2,avg_price:10,ltp:11,pnl:2,opened_at:AT,first_seen:AT,opened_at_basis:'FIRST_FILL',
      status:'OPEN',quote_age_seconds:1,quote_stale:false,stop:null,current_stop:7.9,current_stop_source:'BROKER_GTT',
      targets:[],broker_gtt:broker,r_multiple_now:null,alerts:[],link:null};
    await page.route('**/desk-data-fixture', route => route.fulfill({contentType:'text/html',body:
      `<html class="density-comfort"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/dashboard.css"><link rel="stylesheet" href="/ui-tokens.css"><link rel="stylesheet" href="/ui-core/ui.css"></head><body><header class="topbar">SIMULATED data regression</header><section id="triggered-ideas"></section><script>window.readMarketJson=r=>r.json();window.MIA_DESK_V2_ON=true</script>${assets.filter(a=>a.endsWith('.js')).map(a=>`<script src="/${a}"></script>`).join('')}<script type="module">/* T-1473 / T-1512: as index.html loads them */ import * as P from '/ui-core/plain-words.js'; import * as FX from '/ui-core/fact-format.js'; globalThis.MIA_PLAIN = P; globalThis.MIA_FACTS = FX; if (window.MIA_DESK_V2) window.MIA_DESK_V2.render(true);</script></body></html>`}));
    for (const name of assets) await page.route(`**/${name}`, route => route.fulfill({contentType:name.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync(path.join(DASH,name),'utf8')}));
    for (const name of templateAssets) await page.route(`**/${name}`, route => route.fulfill({contentType:name.endsWith('.css')?'text/css':'text/javascript',body:fs.readFileSync(path.join(DASH,name),'utf8')}));
    await page.route('**/ui-layout.js', route => route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(UI_LIB,'ui-layout.js'),'utf8')}));
    await page.route('**/ui-core/*', route => {
      const name = new URL(route.request().url()).pathname.split('/').pop()!;
      return route.fulfill({contentType:name.endsWith('.css')?'text/css':'text/javascript',body:fs.readFileSync(path.join(UI_LIB,'ui-core',name),'utf8')});
    });
    await page.route('**/api/orchestrator/**', route => {
      const url = new URL(route.request().url());
      const endpoint = url.pathname.split('/').at(-1);
      if (endpoint === 'monitor') return route.fulfill({json:{version:'1',as_of:AT,active:[active],waiting:[],queue:[],alerts:[],config:{quote_stale_seconds:120},closed_today:{count:0,items:[]}}});
      if (endpoint === 'ideas') return route.fulfill({json:{items:[
        {idea_id:'old',symbol:'OLD SYNTHETIC',kind:'OPTION',side:'BUY',contract:{tradingsymbol:'OLD_CE',option_type:'CE',lot_size:2},status:'APPROACHING',opened_session:'2026-10-09',events:[{at:'2026-10-09T04:00:00Z'}]},
        {idea_id:'today',symbol:'CURRENT SYNTHETIC',kind:'OPTION',side:'BUY',contract:{tradingsymbol:'CURRENT_CE',option_type:'CE',lot_size:2},status:'APPROACHING',opened_session:'2026-10-14',events:[{at:AT}]}]}});
      if (url.pathname.endsWith('/session/mode')) return route.fulfill({json:{mode:'LIVE',calendar_verified:true,session:'ACTIVE',schedule:{verified:true,new_alerts_allowed:true,segments:{FO:{continuous:['09:15','15:40']},INDEX:{continuous:['09:15','15:15']}}}}});
      if (endpoint === 'risk-budget') return route.fulfill({json:{one_r:100,equity:5000,confirmed:true}});
      if (endpoint === 'test-mode') return route.fulfill({json:{enabled:false,allowed:false}});
      return route.fulfill({json:{items:[],picks:[],signals:[]}});
    });
    await page.goto('/desk-data-fixture');
    await page.waitForFunction(() => typeof (globalThis as any).MIA_FACTS?.factValue === 'function');   // T-1512: the shared formatter
    const held = page.locator('.dv-row[data-key="pos:p1"]');
    await expect(held).toBeVisible();
    // T-1401 (T-1394 section 3.4): "Waiting for entry" shows only its head ("nearest … · all") at the design width; its
    // rows open in place from that head, so the test opens them before checking the current-session idea is listed
    const today = page.locator('.dv-row[data-key="appr:today"]');
    if (!(await today.count())) await page.getByTestId('waiting-nearest').click();
    await expect(today).toBeAttached();
    await expect(page.locator('.dv-row[data-key="appr:old"]')).toHaveCount(0);
    await expect(held).not.toContainText('NO STOP');
    await held.click();
    await expect(page.locator('.dv-case')).toContainText('Broker GTT:');
    await expect(page.locator('.dv-case')).toContainText('limit 7.9');
    await expect(page.locator('.dv-case')).toContainText('execution is not guaranteed');
    // T-900 (T-758 acceptance): the broker plan is a VISIBLE fact line on the My trade card (laptop facts card, phone box
    // face), beside MIA's stop; text present only in a collapsed note or tooltip does not count
    const gtt = page.locator('.dv-case :is(.dv-factcard[data-step="trade"] .dv-frow[data-key="Broker GTT"], .dv-box[data-step="trade"] .dv-bfacts dd[data-key="Broker GTT"])');
    await expect(gtt).toHaveCount(1);
    await expect(gtt).toBeVisible();
    await expect(gtt).toContainText('SL 8.00');
    await expect(gtt).toContainText('Target 12.00');
    await expect(gtt).toContainText('qty 2');
    if (width >= 1366) await expect(gtt).toBeInViewport({ratio: 1});
    expect(errors).toEqual([]);
    await expect(page.locator('.dv-case')).toHaveScreenshot(`broker-desk-${width}-linux.png`);
  });
}
