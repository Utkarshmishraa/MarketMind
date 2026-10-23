import {describe,it,expect,vi} from 'vitest';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {backendUrl,createReadTransport,isTrustedAppHostname,isTailnetHostname,orchestratorDashboardUrl,serverBaseUrl,orchestratorBaseUrl,trackerBaseUrl} from '../lib/backend-transport';
const ROUTES=createRequire(import.meta.url)('../lib/front-door-routes.json');
const PROXIES=['server','orchestrator','tracker'].map(s=>ROUTES.proxies.find(p=>p.service===s));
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
  it('leaves live market index snapshots to the React Query cache',async()=>{
    const fetcher=vi.fn(async()=>new Response('{"indices":[]}',{headers:{'content-type':'application/json'}}));
    const read=createReadTransport(fetcher);
    await read('http://127.0.0.1/mia-backend/orchestrator/api/market/indices');
    await read('http://127.0.0.1/mia-backend/orchestrator/api/market/indices');
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});

describe('T-771 Docker localhost: desk frame and streams stay on this origin',()=>{
  const at=href=>{const u=new URL(href);return {origin:u.origin,hostname:u.hostname,protocol:u.protocol};};
  it('embeds the desk through /orchestrator-ui on loopback and on the tailnet (never the unpublished :8001)',()=>{
    expect(orchestratorDashboardUrl(at('http://127.0.0.1:4000/orchestrator'))).toBe('http://127.0.0.1:4000/orchestrator-ui');
    expect(orchestratorDashboardUrl(at('http://localhost:4000/orchestrator'))).toBe('http://localhost:4000/orchestrator-ui');
    expect(orchestratorDashboardUrl(at('https://utkarsh-1.tailfa041a.ts.net/orchestrator'))).toBe('https://utkarsh-1.tailfa041a.ts.net/orchestrator-ui');
  });
  it('a frame URL without a location is this origin\'s Desk page (never the unpublished :8001)',()=>{
    expect(orchestratorDashboardUrl()).toBe('/orchestrator-ui');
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
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()]).toEqual(PROXIES.map(p=>p.prefix));
      expect(orchestratorDashboardUrl(window.location)).toBe(`http://127.0.0.1:4000${ROUTES.desk_frame.page}`);
    } finally { vi.unstubAllGlobals(); vi.unstubAllEnvs(); }
  });
  it('server-side code uses the table\'s service URL settings and ignores the retired aliases',()=>{
    vi.stubEnv('SERVER_INTERNAL_URL','http://server:8000');
    vi.stubEnv('ORCHESTRATOR_INTERNAL_URL','http://decisions:8001');
    vi.stubEnv('TRACKER_INTERNAL_URL','http://trades:8002');
    try {
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()]).toEqual(['http://server:8000','http://decisions:8001','http://trades:8002']);
    } finally { vi.unstubAllEnvs(); }
    for (const alias of ['AI_BASE_URL','ORCHESTRATOR_URL','TRACKER_URL']) vi.stubEnv(alias,'http://alias:1');
    try {
      expect([serverBaseUrl(),orchestratorBaseUrl(),trackerBaseUrl()].some(u=>u.includes('alias'))).toBe(false);
    } finally { vi.unstubAllEnvs(); }
  });
  it('every server_api domain (and rename) goes to the server, other /api paths stay',()=>{
    for (const d of ROUTES.server_api.domains) expect(backendUrl(`/api/${d}/x?y=1`,'B')).toBe(`B/${d}/x?y=1`);
    for (const [from,to] of Object.entries(ROUTES.server_api.renamed)) expect(backendUrl(`/api/${from}/x`,'B')).toBe(`B/${to}/x`);
    for (const p of ['/api/shell/context','/api/data-sources','/api/orchestrator/monitor','/api/newsletter','/news']) expect(backendUrl(p,'B')).toBe(p);
  });
  it('holds no prefix, domain list, service port or NEXT_PUBLIC_* setting of its own',()=>{
    expect(SOURCE).not.toMatch(/mia-backend|orchestrator-ui|NEXT_PUBLIC_|127\.0\.0\.1:\d|AI_BASE_URL|ORCHESTRATOR_URL|TRACKER_URL|ledger-maintenance/);
    expect(SOURCE).toContain("from './front-door.cjs'");
  });
});
