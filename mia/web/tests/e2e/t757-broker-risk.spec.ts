import {test, expect} from './support/test';

// T-1394: on a phone the template grid has 1 column x LAYOUT.rows slots, so the later cards sit behind the "More (n)" card;
// open it and read the card's section there (data-more-item), else the card itself.
async function cardLocator(page: import('@playwright/test').Page, id: string) {
  const card = page.locator(`[data-card="${id}"]`);
  const more = page.locator('[data-card="more"]');
  await expect(card.or(more).first()).toBeVisible({timeout: 30_000});
  if (await card.count()) return card;
  await more.click();
  return page.locator(`.ui-drawer[data-open="true"] [data-more-item="${id}"]`);
}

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
    // T-1394 port (spec 6.3): the trade file's summary became cards. The product reconciliation and the broker GTT line
    // are on "Your plan and GTT"; the stop / target / trade R key figures are in the "Now" card's drawer.
    const plan = await cardLocator(page, 'plan');
    await expect(plan).toBeVisible();
    await expect(plan.getByTestId('product-reconciliation')).toContainText('Product reconciled: MIS → NRML');
    await expect(plan.getByTestId('broker-gtt')).toContainText('STOP TRIGGER 8');
    if (await page.locator('.ui-drawer[data-open="true"]').count()) await page.keyboard.press('Escape');
    await page.locator('[data-card="now"] .ui-card-title').click();
    const figures = page.locator('.ui-drawer[data-open="true"] [aria-label="Key figures"]');
    await expect(figures).toContainText('broker GTT trigger · limit 7.9');
    await expect(figures).toContainText('broker GTT trigger');
    await expect(figures).toContainText('no stop recorded at entry');
    await expect(figures).not.toContainText('no stop set');
    await page.keyboard.press('Escape');
    const shotTarget = await cardLocator(page, 'plan');
    // T-1399: the build version is no longer in the header (it is in the ? menu), so nothing in the shell overlaps the card
    await expect(shotTarget).toHaveScreenshot(`broker-risk-${width}-linux.png`);
  });
}
