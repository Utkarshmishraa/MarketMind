import {ideasBaseUrl} from './backend-transport';
import {randomId} from './uuid';
// One bounded, best-effort browser telemetry transport. Never records URL queries or bodies.
// F6-09: successful fast GETs are sampled (errors, writes and slow requests are always kept, same rule as the server-side
// middleware), and what is kept goes out as ONE JSON array every few seconds instead of one POST per request.
type ClientEvent = {event_id: string; timestamp: string; service: 'CLIENT'; event: string; request_id: string; data: unknown};
type RequestFacts = {path?: string; method?: string; status?: number; duration_ms?: number; request_id?: string};
const pending: ClientEvent[] = [];
let flushing=false;
export const SUCCESS_GET_SAMPLE=0.2, SLOW_MS=1000, FLUSH_MS=5000, BATCH_SIZE=25, MAX_PENDING=250;

// Deterministic keep rate for one request (1 = always, null = drop), chosen from the request id so a request is either
// kept in full or not at all.
export function keepRate({method,status,duration_ms,request_id}: RequestFacts,rate: number=SUCCESS_GET_SAMPLE): number | null{
  if(rate>=1||String(method||'GET').toUpperCase()!=='GET'||!((status as number)>=200&&(status as number)<400)||(duration_ms as number)>=SLOW_MS)return 1;
  let h=0;const id=String(request_id||'');
  for(let i=0;i<id.length;i++)h=(h*31+id.charCodeAt(i))>>>0;
  return (h/0xFFFFFFFF)<rate?rate:null;
}

export function recordRequest({path,method,status,duration_ms,request_id}: RequestFacts): void {
  if(typeof window==='undefined')return;
  let safePath;
  try{safePath=new URL(path as string,window.location.origin).pathname;}catch{return;}
  if(safePath.includes('/api/ideas/operations'))return;
  const id=request_id||randomId();
  const kept=keepRate({method,status,duration_ms,request_id:id});
  if(kept===null)return;
  if(pending.length>=MAX_PENDING)pending.shift();
  pending.push({event_id:randomId(),timestamp:new Date().toISOString(),service:'CLIENT',event:'http_request',
    request_id:id,data:{path:safePath,method,status,duration_ms,...(kept<1?{sampled:kept}:{}),request:{capture:'METADATA_ONLY'},response:{capture:'METADATA_ONLY'}}});
}
// T-1661: one metadata-only browser event (the page-timing beacon's page_timing), queued and sent with the batch above.
export function recordEvent(event: string,data?: unknown): void{
  if(typeof window==='undefined')return;
  if(pending.length>=MAX_PENDING)pending.shift();
  pending.push({event_id:randomId(),timestamp:new Date().toISOString(),service:'CLIENT',event,request_id:randomId(),data});
}
async function post(base: string,body: unknown,keepalive=false): Promise<Response>{
  return fetch(`${base}/api/ideas/operations/events`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),...(keepalive?{keepalive:true}:{})});
}
export async function flush({keepalive=false}: {keepalive?: boolean}={}): Promise<void>{
  if(flushing||!pending.length)return;flushing=true;
  const base=ideasBaseUrl();
  try{
    while(pending.length){
      const batch=pending.slice(0,BATCH_SIZE);
      const response=await post(base,batch,keepalive);
      if(response.status===422){   // an older collector that only takes one object, or one bad row: send singly, drop the rejected
        for(const event of batch){try{await post(base,event);}catch{break;}}
        pending.splice(0,batch.length);continue;
      }
      if(!response.ok)break;pending.splice(0,batch.length);
    }
  }catch{}finally{flushing=false;}
}
// T-586 (one poller per browser): a hidden tab makes no request. The batch used to be sent the moment a tab was hidden
// (visibilitychange), a POST from every tab the trader switched away from (gate aaab946c, t586 "a hidden tab makes no
// request"). Kept rows now wait in memory while the tab is hidden and go out with the next visible flush, or with the
// page itself when it is closed or navigated away (pagehide, keepalive so the browser finishes the send).
if(typeof window!=='undefined'&&typeof document!=='undefined'){
  setInterval(()=>{if(!document.hidden)flush();},FLUSH_MS);
  window.addEventListener('pagehide',()=>{flush({keepalive:true});});
}
