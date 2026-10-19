import {expect, test} from './support/test';
import fs from 'node:fs';
import path from 'node:path';

const DASH = path.resolve(process.cwd(), '../../../orchestrator/dashboard');
const AT = '2026-10-05T04:35:00Z';
const assets = ['desk-format.js', 'desk-model.js', 'desk-view.js', 'desk-poll.js', 'desk-v2.js', 'desk-v2.css', 'dashboard.css'];

test('personal position offers Track with this plan only for one exact hint and records after-entry adoption', async ({page}) => {
  await page.setViewportSize({width: 1366, height: 768});
  await page.clock.setFixedTime(new Date(AT));
  const calls: Array<{method: string; body: unknown}> = [];
  const exact = {key:'personal-1',position_id:'personal-1',source:'PERSONAL',name:'SIMULATED 100 CE',tradingsymbol:'SIMULATED_100CE',exchange:'NFO',kind:'OPTION',
    side:'BUY',quantity:100,lots:1,lot_size:100,avg_price:10,ltp:10.5,opened_at:AT,first_seen:AT,status:'OPEN',quote_age_seconds:1,
    quote_stale:false,stop:8,current_stop:8,targets:[12],r_multiple_now:0.25,alerts:[],link:null,
    hint:{idea_ids:['idea-1'],note:'matches MIA idea (not approved)'}};
  const ambiguous = {...exact,key:'personal-2',position_id:'personal-2',name:'SIMULATED 200 CE',tradingsymbol:'SIMULATED_200CE',
    hint:{idea_ids:['idea-2','idea-3'],note:'matches MIA ideas (not approved)'}};
  await page.route('**/desk-adopt-fixture', route => route.fulfill({contentType:'text/html',body:
    `<html class="density-comfort"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/dashboard.css"></head><body><header class="topbar">SIMULATED adoption regression</header><section id="triggered-ideas"></section><script>window.readMarketJson=r=>r.json();window.MIA_DESK_V2_ON=true</script>${assets.filter(a=>a.endsWith('.js')).map(a=>`<script src="/${a}"></script>`).join('')}</body></html>`}));
  for (const name of assets) await page.route(`**/${name}`, route => route.fulfill({contentType:name.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync(path.join(DASH,name),'utf8')}));
  await page.route('**/api/orchestrator/**', async route => {
    const url = new URL(route.request().url());
    const endpoint = url.pathname.split('/').at(-1);
    if (route.request().method() === 'POST' && url.pathname.endsWith('/links/adopt')) {
      calls.push({method:route.request().method(),body:route.request().postDataJSON()});
      return route.fulfill({json:{status:'APPROVED',adopted_after_entry:true,link:{state:'ENTERED'}}});
    }
    if (endpoint === 'monitor') return route.fulfill({json:{version:'1',as_of:AT,active:[exact,ambiguous],waiting:[],
      queue:{items:[],blocked:[],held:[],watch_only:[]},alerts:[],config:{quote_stale_seconds:120},closed_today:{count:0,items:[]}}});
    if (endpoint === 'ideas') return route.fulfill({json:{items:[
      {idea_id:'idea-1',symbol:'SIMULATED',kind:'OPTION',side:'BUY',contract:{tradingsymbol:'SIMULATED_100CE',option_type:'CE',lot_size:100},status:'ACTIVE',opened_session:'2026-10-05',events:[{at:AT}]}
    ]}});
    if (url.pathname.endsWith('/session/mode')) return route.fulfill({json:{mode:'LIVE',calendar_verified:true,session:'ACTIVE',schedule:{verified:true,new_alerts_allowed:true,segments:{FO:{continuous:['09:15','15:40']},INDEX:{continuous:['09:15','15:15']}}}}});
    if (endpoint === 'risk-budget') return route.fulfill({json:{one_r:100,equity:5000,confirmed:true}});
    if (endpoint === 'test-mode') return route.fulfill({json:{enabled:false,allowed:false}});
    return route.fulfill({json:{items:[],picks:[],signals:[]}});
  });
  await page.goto('/desk-adopt-fixture');

  const row = page.locator('.dv-row[data-key="pos:personal-1"]');
  await expect(row).toBeVisible();
  await row.click();
  const caseFile = page.locator('.dv-case');
  await expect(caseFile.getByRole('button', {name:'Track with this plan'})).toBeVisible();
  const ambiguousRow = page.locator('.dv-row[data-key="pos:personal-2"]');
  await ambiguousRow.click();
  await expect(page.locator('.dv-case').getByRole('button', {name:'Track with this plan'})).toHaveCount(0);
  await row.click();
  await page.locator('.dv-case').getByRole('button', {name:'Track with this plan'}).click();
  await expect.poll(() => calls.length).toBe(1);
  expect(calls).toEqual([{method:'POST',body:{idea_id:'idea-1',position_id:'personal-1'}}]);
  await expect(page.locator('.dv-case')).toContainText('adopted after entry');
  expect(calls.some(call => /orders|place_order|modify_order|cancel_order/i.test(JSON.stringify(call)))).toBe(false);
});
