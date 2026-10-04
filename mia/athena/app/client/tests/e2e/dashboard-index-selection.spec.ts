import { test, expect } from '@playwright/test';
test.use({channel:process.platform==='win32'?'msedge':undefined});

test('dashboard changes index companies through Athena without Orchestrator catalogue', async ({page}) => {
  const requests:string[]=[];
  page.on('request',request=>requests.push(request.url()));
  await page.route('**/broker/kite/dashboard/**',async route=>{
    const url=new URL(route.request().url());let body:any;
    if(url.pathname.endsWith('/indices'))body={mode:'SIMULATED_TEST_ONLY',indices:[
      {instrument_token:1,provider_symbol:'NSE:NIFTY 50',symbol:'NIFTY 50',display_name:'NIFTY 50'},
      {instrument_token:2,provider_symbol:'NSE:NIFTY NEXT 50',symbol:'NIFTY NEXT 50',display_name:'NIFTY NEXT 50'},
      {instrument_token:3,provider_symbol:'NSE:NIFTY IT',symbol:'NIFTY IT',display_name:'NIFTY IT'}]};
    else if(url.pathname.endsWith('/members')){const symbol={'NIFTY NEXT 50':'NEXTCOMPANY','NIFTY IT':'ITCOMPANY'}[url.searchParams.get('symbol') as string]||'FIRSTCOMPANY';body={status:'AVAILABLE',members:[{symbol,name:symbol,provider_symbol:`NSE:${symbol}`}]};}
    else body={quotes:url.searchParams.getAll('symbols').map(instrument=>({instrument,last_price:100,change_pct:1,status:'VALID',timestamp:new Date().toISOString()}))};
    await route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
  });
  await page.goto('/dashboard');
  const heatmap=()=>page.getByRole('region',{name:/heatmap$/});
  await expect(heatmap()).toContainText('FIRSTCOMPANY');
  await page.getByRole('navigation',{name:'Heatmap index'}).getByRole('button',{name:'Next 50'}).click();
  await expect(heatmap()).toContainText('NEXTCOMPANY');
  await expect(heatmap()).not.toContainText('FIRSTCOMPANY');
  await page.getByLabel('Choose another index').selectOption('NSE:NIFTY IT');
  await expect(heatmap()).toContainText('ITCOMPANY');
  expect(requests.some(url=>url.includes('/api/orchestrator/watch/catalogue')||url.includes('/api/market/quotes'))).toBe(false);
  await page.getByRole('button',{name:'Trades & session review'}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('dialog').getByRole('button',{name:'Close',exact:true}).click();
  expect(await page.evaluate(()=>document.documentElement.scrollHeight<=innerHeight || innerWidth<1100)).toBe(true);
});
