import {describe,it,expect,vi} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {backendUrl,createReadTransport,isTrustedAppHostname,isTailnetHostname,serverBaseUrl,orchestratorBaseUrl,trackerBaseUrl} from '../lib/backend-transport';
const ROUTES=createRequire(import.meta.url)('../lib/front-door-routes.json');
const PROXIES=['broker','ideas','trades'].map(s=>ROUTES.proxies.find(p=>p.service===s));
describe('direct backend transport',()=>{
  it('trusts loopback and private Tailscale Serve hosts for app controls',()=>{
    expect(isTrustedAppHostname('localhost')).toBe(true);
    expect(isTailnetHostname('laptop-33v4igm1.tailfa041a.ts.net')).toBe(true);
    expect(isTrustedAppHostname('laptop-33v4igm1.tailfa041a.ts.net')).toBe(true);
    expect(isTrustedAppHostname('public.example.com')).toBe(false);
    expect(isTailnetHostname('not-ts.net.attacker.example')).toBe(false);
  });
  it('server-side, an /api/<service> path goes to that service with its own path unchanged (T-2508 R2)',()=>{
    vi.stubEnv('SERVER_INTERNAL_URL','http://backend:8000');
    vi.stubEnv('ORCHESTRATOR_INTERNAL_URL','http://ideas:8001');
    try {
      expect(backendUrl('/api/broker/news?region=ALL')).toBe('http://backend:8000/news?region=ALL');
      expect(backendUrl('/api/broker/research/company/INFY')).toBe('http://backend:8000/research/company/INFY');
      expect(backendUrl('/api/broker/accounts/1/activate')).toBe('http://backend:8000/accounts/1/activate');
      expect(backendUrl('/api/ideas/monitor?view=desk')).toBe('http://ideas:8001/api/ideas/monitor?view=desk');
    } finally { vi.unstubAllEnvs(); }
  });
  it('in the browser an /api/<service> path stays as written (the proxy prefix)',()=>{
    vi.stubGlobal('window',{location:{origin:'http://127.0.0.1:4000'}});
    try {
      for (const p of ['/api/broker/news?region=ALL','/api/ideas/monitor','/api/trades/status']) expect(backendUrl(p)).toBe(p);
    } finally { vi.unstubAllGlobals(); }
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
  it('T-2508 R2: caches broker reads through /api/broker like before; only the broker\'s own /broker/* reads go uncached',async()=>{
    const fetcher=vi.fn(async()=>new Response('{"items":[]}',{headers:{'content-type':'application/json'}}));
    const read=createReadTransport(fetcher);
    await read('/api/broker/news?limit=5');await read('/api/broker/news?limit=5');
    expect(fetcher).toHaveBeenCalledTimes(1);
    await read('/api/broker/accounts');await read('/api/broker/accounts');
    await read('http://broker:8000/kite/status');await read('http://broker:8000/kite/status');
    expect(fetcher).toHaveBeenCalledTimes(5);
  });
  it('leaves live market index snapshots to the React Query cache',async()=>{
    const fetcher=vi.fn(async()=>new Response('{"indices":[]}',{headers:{'content-type':'application/json'}}));
    const read=createReadTransport(fetcher);
    await read('http://127.0.0.1/api/ideas/market/indices');
    await read('http://127.0.0.1/api/ideas/market/indices');
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});

describe('T-1598 one route table: the transport keeps no copy of it',()=>{
  const SOURCE=readFileSync(path.resolve(__dirname,'../lib/backend-transport.js'),'utf8');
  it('the browser uses the table\'s proxy prefixes for REST and streams, whatever NEXT_PUBLIC_* says',()=>{
    vi.stubGlobal('window',{location:{origin:'http://127.0.0.1:4000'}});
    vi.stubEnv('NEXT_PUBLIC_AI_BASE_URL','http://127.0.0.1:8000');
    vi.stubEnv('NEXT_PUBLIC_ORCHESTRATOR_URL','http://127.0.0.1:8001');
    vi.stubEnv('NEXT_PUBLIC_TRACKER_URL','http://127.0.0.1:8002');
    try {
      // T-2681: ideas' and trades' own paths already start with their prefix (keep_prefix), so their browser base is ''
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()]).toEqual(PROXIES.map(p=>(p.keep_prefix?'':p.prefix)));
      expect(orchestratorBaseUrl()+'/api/ideas/monitor').toBe('/api/ideas/monitor');
    } finally { vi.unstubAllGlobals(); vi.unstubAllEnvs(); }
  });
  it('server-side code uses the table\'s service URL settings and ignores the retired aliases',()=>{
    vi.stubEnv('SERVER_INTERNAL_URL','http://broker:8000');
    vi.stubEnv('ORCHESTRATOR_INTERNAL_URL','http://ideas:8001');
    vi.stubEnv('TRACKER_INTERNAL_URL','http://trades:8002');
    try {
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()]).toEqual(['http://broker:8000','http://ideas:8001','http://trades:8002']);
    } finally { vi.unstubAllEnvs(); }
    for (const alias of ['AI_BASE_URL','ORCHESTRATOR_URL','TRACKER_URL']) vi.stubEnv(alias,'http://alias:1');
    try {
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()].some(u=>u.includes('alias'))).toBe(false);
    } finally { vi.unstubAllEnvs(); }
  });
  it("only the table's proxy prefixes are resolved; every other /api path stays (T-2508 R2: no /api/<domain> shortcut)",()=>{
    for (const p of ['/api/shell/machine','/api/shell/health','/api/kite/login','/api/news','/api/zerodha/holdings','/api/brokerx/y','/news']) expect(backendUrl(p)).toBe(p);
  });
  it('holds no prefix, domain list, service port or NEXT_PUBLIC_* setting of its own',()=>{
    expect(SOURCE).not.toMatch(/mia-backend|orchestrator-ui|NEXT_PUBLIC_|127\.0\.0\.1:\d|AI_BASE_URL|ORCHESTRATOR_URL|TRACKER_URL|ledger-maintenance/);
    expect(SOURCE).toContain("from './front-door.cjs'");
  });
});
