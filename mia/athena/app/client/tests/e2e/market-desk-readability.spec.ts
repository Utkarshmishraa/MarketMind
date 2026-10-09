import {test,expect} from './support/test';
test.use({channel:process.platform==='win32'?'msedge':undefined});
// T-618 quarantine (9 Oct), repair ticket T-619: written for the v1 dashboard before ?dash=v2 became the default (components/dashboard-v2/switch.js) and before v1 read indices from the Orchestrator; it passed only while unmocked calls reached real backends, which the e2e safety net now refuses (first test only).

test.fixme('every company tile, exact favourite mapping, research freshness and evidence assistance',async({page},info)=>{
  await page.route('**/broker/kite/dashboard/**',async route=>{
    const url=new URL(route.request().url());let body:any;
    if(url.pathname.endsWith('/indices'))body={indices:['NIFTY 50','NIFTY BANK','NIFTY NEXT 50','NIFTY 100'].map((symbol,i)=>({symbol,display_name:symbol,provider_symbol:`NSE:${symbol}`,instrument_token:i+1}))};
    else if(url.pathname.endsWith('/members'))body={status:'AVAILABLE',members:Array.from({length:55},(_,i)=>({symbol:`COMPANY${i}`,name:`Company ${i}`,sector:i%2?'Finance':'Energy',provider_symbol:`NSE:COMPANY${i}`}))};
    else body={quotes:url.searchParams.getAll('symbols').map(instrument=>({instrument,last_price:100,change_pct:1,status:'VALID',timestamp:new Date().toISOString()}))};
    await route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
  });
  await page.route('**/tickers/scan/status*',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({running:false})}));
  await page.route('**/api/orchestrator/ideas/top*',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({as_of:'2025-01-01',test_mode:{enabled:true,label:'SIMULATED',settings_file:'test fixture'},buy:Array.from({length:6},(_,i)=>({symbol:`BUY${i}`,family:'BREAKOUT',status:'APPROACHING',as_of:'2025-01-01',trigger:110,levels_if_triggered:{target:120,stop:100}})),sell:[{symbol:'OPTIONPE',family:'INTRADAY_BREAKDOWN',status:'TRIGGERED',horizon:'OPTION',entry:51,stop:42,targets:[60],contract_to_watch:{label:'Test PE',option_type:'PE',lot_size:1}}]})}));
  await page.route('**/knowledge/ask',route=>route.fulfill({contentType:'application/json',body:JSON.stringify({status:'AVAILABLE',answer:'Reported source context only.',results:[{title:'Company news',sourceType:'market_news',citations:[{excerpt:'Revenue changed, according to source.',indexedAt:'2026-10-02'}]}]})}));
  await page.goto('/dashboard');
  const heatmap=()=>page.getByRole('region',{name:/heatmap$/});
  const tiles=()=>heatmap().getByRole('button',{name:/Open research\.$/});
  await expect(tiles(),'No pagination: every member is a tile').toHaveCount(55);
  await expect(page.getByText('Test mode',{exact:true})).toBeInViewport({ratio:1});
  await info.attach('fixture-dashboard', {body:await page.screenshot(),contentType:'image/png'});
  await expect(tiles().first(), 'Primary company content must be on screen, not merely in the DOM').toBeInViewport();
  const indices=page.getByRole('navigation',{name:'Heatmap index'});
  await indices.getByRole('button',{name:'Bank',exact:true}).click();
  await expect(indices.getByRole('button',{name:'Bank',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(tiles()).toHaveCount(55);
  await expect(page.getByText('Test mode',{exact:true})).toBeInViewport({ratio:1});
  const first=heatmap().getByRole('button',{name:/^COMPANY25 /});
  await first.click();
  await expect(page.getByRole('dialog')).toContainText('Revenue changed');
  await expect(page.getByRole('dialog').getByRole('region',{name:'Selected company market snapshot'})).toContainText('₹100');
  await expect(page.getByRole('dialog')).toContainText('Quote · VALID');
  for (const key of ['Tab','Tab','Tab','Shift+Tab','Shift+Tab']) {
    await page.keyboard.press(key);
    expect(await page.getByRole('dialog').evaluate(dialog => dialog.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(first).toBeFocused();
  const research=page.getByRole('region',{name:'Research setups'});
  await expect(research.locator('li[data-side=buy]')).toHaveCount(6);
  await expect(research).toContainText('WATCH · NOT ENTERED');
  await expect(research.locator('li[data-side=sell]')).toHaveCount(0);
  await research.getByRole('button',{name:'F&O',exact:true}).click();
  await expect(research.locator('li[data-side=buy]')).toHaveCount(0);
  await expect(research.locator('li[data-side=sell]')).toContainText('OPTIONPE');
  await expect(research).toContainText('OLD / UNTIMED · DO NOT CHASE');
  if(!info.project.use.isMobile){
    await research.locator('li[data-side=sell]').hover();
    await expect(page.getByRole('tooltip')).toContainText('Option · Bearish');
    expect(await page.evaluate(()=>document.documentElement.scrollHeight<=innerHeight)).toBe(true);
  }
});

test('news pins two unique stories, paginates server cursor, and retains later pages on refresh',async({page})=>{
  const offsets:number[]=[];
  await page.route('**/news?*',async route=>{
    const url=new URL(route.request().url()),offset=Number(url.searchParams.get('offset')||0);offsets.push(offset);
    const items=Array.from({length:offset?7:18},(_,i)=>({id:`story-${offset+i}`,title:`News story ${offset+i}`,url:`https://publisher.test/${offset+i}`,source:'Publisher',publishedAt:'2026-10-02T01:00:00Z',region:'GLOBAL',description:'Reported context',indiaImpact:[]}));
    await route.fulfill({contentType:'application/json',body:JSON.stringify({items,total:25,page:{hasMore:offset===0,nextOffset:offset===0?18:null},ingestion:{sourceCount:3,refreshing:false},fetchedAt:'2026-10-02T01:00:00Z'})});
  });
  await page.goto('/news');
  const pinned=page.getByRole('region',{name:'Pinned market context'}),feed=page.getByRole('region',{name:'Market news stories'});
  await expect(pinned.locator('article')).toHaveCount(2);
  await expect(feed.locator('article')).toHaveCount(16);
  await expect(feed).not.toContainText('News story 0\n');
  await page.getByRole('button',{name:'Load more stories'}).click();
  await expect(feed.locator('article')).toHaveCount(23);
  expect(offsets).toContain(18);
  await page.getByRole('button',{name:'Refresh news',exact:true}).click();
  await expect(feed.locator('article')).toHaveCount(23);
  await expect(feed).toContainText('News story 24');
  expect(await page.evaluate(()=>document.documentElement.scrollHeight<=innerHeight)).toBe(true);
});
