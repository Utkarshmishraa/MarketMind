"use strict";
(() => {
  const section=document.createElement('section');section.className='panel operations-report';
  section.innerHTML='<h2>Service performance</h2><p>Reachability probes every minute. Request timings measure application work, not strategy accuracy.</p><div class="batch-health" aria-label="After-close batch incidents"></div><button class="btn" type="button">Run performance batch</button><div class="service-performance-table"></div><details><summary>Recent centralized request / response records</summary><pre></pre></details>';
  document.querySelector('.health-bar').after(section);
  const target=section.querySelector('.service-performance-table'),batchBox=section.querySelector('.batch-health'),records=section.querySelector('pre'),button=section.querySelector('button');
  // T-216: after-close batch failures / UNAVAILABLE sources / missing F&O ban list, from /api/orchestrator/batch-health.
  async function refreshBatch(){
    try{
      const response=await fetch('/api/orchestrator/batch-health');if(!response.ok)throw new Error('Batch health unavailable');
      const health=await response.json();batchBox.replaceChildren();
      for(const alert of health.alerts||[]){
        const row=document.createElement('p');row.className=alert.severity==='INCIDENT'?'batch-incident':'batch-warning';
        const at=alert.at?new Date(alert.at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})+' IST':'time not recorded';
        row.textContent=`${alert.severity} · ${alert.job||alert.source||alert.kind} · ${at}${alert.attempts!=null?` · ${alert.attempts} attempt(s)`:''} — ${alert.message||alert.reason||''}`;
        batchBox.appendChild(row);
      }
      if(!(health.alerts||[]).length){const ok=document.createElement('p');ok.textContent='After-close batches: no failed job, no unavailable source; F&O ban list loaded or not required today.';batchBox.appendChild(ok);}
    }catch(error){batchBox.textContent=`${error.message}: after-close job failures cannot be shown.`;}
  }
  async function refresh(){
    refreshBatch();
    try{
      const [summary,events]=await Promise.all([fetch('/api/operations/summary'),fetch('/api/operations/events')]);
      if(!summary.ok||!events.ok)throw new Error('Telemetry unavailable');
      const data=await summary.json();target.replaceChildren();
      for(const service of data.latest_batch?.services||[]){
        const metric=data.request_metrics[service.service];const row=document.createElement('p');
        const deferred=service.status==='NOT_DEPLOYED';row.className=deferred?'ops-deferred':'';  // F7-10: expected, not a failure
        row.textContent=deferred?`${service.service} · not deployed (forwarding deferred)`:`${service.service} · ${service.status} · probe ${service.probe_ms}ms · RAM ${service.runtime?.working_set_bytes?Math.round(service.runtime.working_set_bytes/1048576)+'MB':'unmeasured'} · CPU ${service.cpu_percent_one_core??'—'}% of one core · requests ${metric?.sample_size||0} · p50 ${metric?.p50_ms??'—'}ms · p95 ${metric?.p95_ms??'—'}ms · p99 ${metric?.p99_ms??'—'}ms · server errors ${metric?.errors??'—'}`;target.appendChild(row);
      }
      records.textContent=JSON.stringify((await events.json()).items.slice(0,15),null,2);
    }catch(error){target.textContent=error.message;}
  }
  button.addEventListener('click',async()=>{button.disabled=true;try{await fetch('/api/operations/batch',{method:'POST'});await refresh();}finally{button.disabled=false;}});
  // T-438 (03 V12): poll only while the Operations panel is on screen (Review > Operations, or the old desk's panel)
  // and the tab is visible; opening it is picked up on the next 15 s tick.
  // Desk v2 hides #app and Review > Operations shows a COPY of this panel (desk-review.js BUILDERS.operations,
  // .dv-rcopy, re-copied every 5 s), so that copy being on screen also counts as shown.
  const shown=()=>!document.hidden&&((section.isConnected&&section.offsetParent!==null)||Boolean(document.querySelector('.dv-rcopy')?.isConnected));
  if(shown())refresh();
  setInterval(()=>{if(shown())refresh();},15000);
})();
