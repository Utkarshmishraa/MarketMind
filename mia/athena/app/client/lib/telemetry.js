import {orchestratorBaseUrl} from './backend-transport';
import {randomId} from './uuid';
// One bounded, best-effort browser telemetry transport. Never records URL queries or bodies.
// F6-09: successful fast GETs are sampled (errors, writes and slow requests are always kept, same rule as the server-side
// middleware), and what is kept goes out as ONE JSON array every few seconds instead of one POST per request.
const pending=[];
let flushing=false;
export const SUCCESS_GET_SAMPLE=0.2, SLOW_MS=1000, FLUSH_MS=5000, BATCH_SIZE=25, MAX_PENDING=250;

// Deterministic keep rate for one request (1 = always, null = drop), chosen from the request id so a request is either
// kept in full or not at all.
export function keepRate({method,status,duration_ms,request_id},rate=SUCCESS_GET_SAMPLE){
  if(rate>=1||String(method||'GET').toUpperCase()!=='GET'||!(status>=200&&status<400)||duration_ms>=SLOW_MS)return 1;
  let h=0;const id=String(request_id||'');
  for(let i=0;i<id.length;i++)h=(h*31+id.charCodeAt(i))>>>0;
  return (h/0xFFFFFFFF)<rate?rate:null;
}

export function recordRequest({path,method,status,duration_ms,request_id}) {
  if(typeof window==='undefined')return;
  let safePath;
  try{safePath=new URL(path,window.location.origin).pathname;}catch{return;}
  if(safePath.includes('/api/operations'))return;
  const id=request_id||randomId();
  const kept=keepRate({method,status,duration_ms,request_id:id});
  if(kept===null)return;
  if(pending.length>=MAX_PENDING)pending.shift();
  pending.push({event_id:randomId(),timestamp:new Date().toISOString(),service:'CLIENT',event:'http_request',
    request_id:id,data:{path:safePath,method,status,duration_ms,...(kept<1?{sampled:kept}:{}),request:{capture:'METADATA_ONLY'},response:{capture:'METADATA_ONLY'}}});
}
async function post(base,body){
  return fetch(`${base}/api/operations/events`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
}
export async function flush(){
  if(flushing||!pending.length)return;flushing=true;
  const base=orchestratorBaseUrl();
  try{
    while(pending.length){
      const batch=pending.slice(0,BATCH_SIZE);
      const response=await post(base,batch);
      if(response.status===422){   // an older collector that only takes one object, or one bad row: send singly, drop the rejected
        for(const event of batch){try{await post(base,event);}catch{break;}}
        pending.splice(0,batch.length);continue;
      }
      if(!response.ok)break;pending.splice(0,batch.length);
    }
  }catch{}finally{flushing=false;}
}
export const pendingCount=()=>pending.length;
if(typeof window!=='undefined'){
  setInterval(()=>{if(typeof document==='undefined'||!document.hidden)flush();},FLUSH_MS);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)flush();});
}
