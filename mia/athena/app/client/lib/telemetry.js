// One bounded, best-effort browser telemetry transport. Never records URL queries or bodies.
const pending=[];
let flushing=false;
export function recordRequest({path,method,status,duration_ms,request_id}) {
  if(typeof window==='undefined')return;
  let safePath;
  try{safePath=new URL(path,window.location.origin).pathname;}catch{return;}
  if(safePath.startsWith('/api/operations'))return;
  if(pending.length>=250)pending.shift();
  pending.push({event_id:crypto.randomUUID(),timestamp:new Date().toISOString(),service:'CLIENT',event:'http_request',
    request_id,data:{path:safePath,method,status,duration_ms,request:{capture:'METADATA_ONLY'},response:{capture:'METADATA_ONLY'}}});
}
async function flush(){
  if(flushing||!pending.length)return;flushing=true;
  const base=(process.env.NEXT_PUBLIC_ORCHESTRATOR_URL||`${window.location.protocol}//${window.location.hostname}:8001`).replace(/\/$/,'');
  try{
    for(let i=0;i<10&&pending.length;i++){
      const event=pending[0];
      const response=await fetch(`${base}/api/operations/events`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(event)});
      if(!response.ok)break;pending.shift();
    }
  }catch{}finally{flushing=false;}
}
if(typeof window!=='undefined')setInterval(flush,1000);
