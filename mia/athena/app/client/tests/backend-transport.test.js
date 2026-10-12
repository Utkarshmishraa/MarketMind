import {describe,it,expect,vi} from 'vitest';
import {backendUrl,createReadTransport,isTrustedAppHostname,isTailnetHostname} from '../lib/backend-transport';
describe('direct backend transport',()=>{
  it('trusts loopback and private Tailscale Serve hosts for app controls',()=>{
    expect(isTrustedAppHostname('localhost')).toBe(true);
    expect(isTailnetHostname('laptop-33v4igm1.tailfa041a.ts.net')).toBe(true);
    expect(isTrustedAppHostname('laptop-33v4igm1.tailfa041a.ts.net')).toBe(true);
    expect(isTrustedAppHostname('public.example.com')).toBe(false);
    expect(isTailnetHostname('not-ts.net.attacker.example')).toBe(false);
  });
  it('removes verified proxy hops without changing research or backtest contracts',()=>{
    expect(backendUrl('/api/news?region=ALL','http://backend')).toBe('http://backend/news?region=ALL');
    expect(backendUrl('/api/research/company/INFY','http://backend')).toBe('http://backend/research/company/INFY');
    expect(backendUrl('/api/backtest/runs','http://backend')).toBe('http://backend/wealth/backtest/runs');
    expect(backendUrl('/api/broker/accounts/1/activate','http://backend')).toBe('http://backend/broker/accounts/1/activate');
  });
  it('coalesces concurrent JSON reads and invalidates after mutation',async()=>{
    const fetcher=vi.fn(async()=>new Response('{"items":[1]}',{headers:{'content-type':'application/json'}}));
    const read=createReadTransport(fetcher);
    const responses=await Promise.all([read('/news'),read('/news')]);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(await responses[0].json()).toEqual(await responses[1].json());
    await read('/news');expect(fetcher).toHaveBeenCalledTimes(1);
    await read('/news',{method:'POST'});await read('/news');expect(fetcher).toHaveBeenCalledTimes(3);
  });
  it('does not cache prices or unsuccessful responses',async()=>{
    const fetcher=vi.fn(async()=>new Response('{}',{status:503,headers:{'content-type':'application/json'}}));
    const read=createReadTransport(fetcher);
    await read('/news');await read('/news');await read('/live-prices');await read('/live-prices');
    expect(fetcher).toHaveBeenCalledTimes(4);
  });
});
