import {test, expect} from './support/test';
import {shellSettled} from './support/visual';

const AT = '2026-10-14T04:35:00Z';
const position = {id:'p1',status:'OPEN',tradingsymbol:'SYNTHETIC_CE',display_name:'SYNTHETIC CE',underlying:'SYNTHETIC',
  exchange:'NFO',kind:'OPTION',option_type:'CE',product:'NRML',side:'BUY',quantity:2,lot_size:2,lots:1,max_quantity:2,
  avg_price:10,ltp:11,pnl:2,unrealised:2,realised:0,gross_since_entry:2,gross_since_entry_basis:'FILLS_FIFO_V1',opened_at:AT,
  levels:{status:'UNAVAILABLE',stop:null,targets:[],reasons:['SIMULATED rule input unavailable']},
  risk_now:{stop:7.9,stop_source:'BROKER_GTT',risk_at_stop:4.2,r_multiple_now:null},
  broker_gtt:{status:'AVAILABLE',as_of:AT,triggers:[{label:'STOP_TRIGGER',trigger:8,price:7.9,quantity:2,covers_position:true},{label:'TARGET_TRIGGER',trigger:12,price:11.9,quantity:2,covers_position:true}]},
  product_reconciliation:{from_product:'MIS',to_product:'NRML',basis:'BROKER_NET_POSITION_AND_EXECUTED_FILLS'},events:[]};

for (const [width,height] of [[1920,1080],[1366,768],[390,844]]) {
  test(`converted trade broker stop and target at ${width}`, async ({page}) => {
    await page.setViewportSize({width,height});
    await page.clock.setFixedTime(new Date(AT));
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (!url.pathname.includes('/mia-backend/') && !url.pathname.startsWith('/api/')) return route.continue();
      const p = url.pathname;
      if (p.endsWith('/personal/positions')) return route.fulfill({json:{as_of:AT,source:'SIMULATED',items:[position],sync:{last_sync_status:'OK',last_sync_at:AT,last_ok_sync_at:AT},day:{entries_today:1},quote:{state:'LIVE',as_of:AT}}});
      if (p.endsWith('/personal/trades')) return route.fulfill({json:{as_of:AT,items:[]}});
      if (p.endsWith('/personal/prices')) return route.fulfill({json:{as_of:AT,items:[]}});
      if (p.endsWith('/kite/status')) return route.fulfill({json:{connected:true,hasCredentials:true}});
      if (p.endsWith('/session/mode')) return route.fulfill({json:{mode:'LIVE',calendar_verified:true,schedule:{verified:true,new_alerts_allowed:true,segments:{FO:{continuous:['09:15','15:40']},INDEX:{continuous:['09:15','15:15']}}}}});
      if (p.endsWith('/risk-day')) return route.fulfill({json:{status:'AVAILABLE',budget:{daily_limit:300},legs:[]}});
      if (p.endsWith('/risk-budget')) return route.fulfill({json:{one_r:100,equity:5000,confirmed:true}});
      if (p.endsWith('/indices')) return route.fulfill({json:{indices:[]}});
      if (p.endsWith('/data-sources')) return route.fulfill({json:{selection:{market_data:'KITE'}}});
      return route.fulfill({json:{items:[],settings:[]}});
    });
    await page.goto('/personal-trades');
    const summary = page.getByTestId('trade-summary');
    await expect(summary).toBeVisible();
    await expect(summary).toContainText('Product reconciled: MIS → NRML');
    await expect(summary).toContainText('broker GTT trigger · limit 7.9');
    await expect(summary).toContainText('broker GTT trigger');
    await expect(summary).toContainText('STOP TRIGGER 8');
    await expect(summary).toContainText('no stop recorded at entry');
    await expect(summary).not.toContainText('no stop set');
    // T-788: at 390 px the sticky shell header (with the build version, a new value on every commit) overlaps the card;
    // the version is not under test here (T-630 checks it), so it is masked at a fixed width across builds.
    const version = page.getByTestId('marketmind-version');
    await version.evaluate(el => {
      for (const [property, value] of [['width', '70px'], ['min-width', '70px'], ['max-width', '70px'], ['box-sizing', 'border-box'], ['overflow', 'hidden']]) {
        (el as HTMLElement).style.setProperty(property, value, 'important');
      }
    });
    await shellSettled(page);   // the phone summary capture reaches the footer System pill (T-1330)
    await expect(summary).toHaveScreenshot(`broker-risk-${width}-linux.png`, {mask: [version]});
  });
}
