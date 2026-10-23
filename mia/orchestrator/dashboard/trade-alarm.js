"use strict";
(() => {
  // The banner only appears when alerts await acknowledgement. T-909 (owner 17 Oct): no speaker button of its own: the ONE
  // sound on / off button (the app's top bar; a stand-alone desk shows the same one) governs this entry alarm, which plays
  // through alerts-fx (full level; framed, through the app shell's unlocked audio).
  const panel=document.createElement('aside');panel.className='trade-alarm panel';panel.setAttribute('role','alert');panel.hidden=true;
  const message=document.createElement('strong');
  const acknowledge=document.createElement('button');acknowledge.className='btn';acknowledge.textContent='Acknowledge / stop sound';
  panel.append(message,acknowledge);
  document.getElementById('app').querySelector('.topbar')?.after(panel);
  let timer=null,busy=false;
  const pending=new Map();let acknowledged=new Set();
  try{acknowledged=new Set(JSON.parse(localStorage.getItem('acknowledged-trade-events')||'[]'));}catch{}
  const soundOn=()=>{const fx=window.MIA_ALERT_FX;return Boolean(fx&&fx.soundOn&&fx.soundOn());};
  function tone(){
    if(!pending.size||!soundOn())return;
    // R-090: one sound per alerts.yaml sound.min_gap_seconds across the page (gap is set by ideas-view.js from the monitor policy).
    const gate=window.MIA_SOUND_GATE=window.MIA_SOUND_GATE||{last:0,gap:null};
    if(gate.gap!=null&&Date.now()-gate.last<gate.gap)return;
    gate.last=Date.now();
    window.MIA_ALERT_FX.play('chime');
  }
  function render(){
    panel.hidden=!pending.size;
    if(pending.size){panel.classList.add('alarm-active');message.textContent=`${pending.size} trade alert(s) awaiting acknowledgement · ${[...pending.values()].map(v=>v.instrument||v.underlying||'Contract').join(', ')}${soundOn()?'':' · SOUND OFF'}`;
      if(!timer){tone();timer=setInterval(tone,1500);}
    }else{panel.classList.remove('alarm-active');if(timer)clearInterval(timer);timer=null;}
  }
  acknowledge.addEventListener('click',()=>{
    pending.forEach((_,id)=>acknowledged.add(id));pending.clear();
    try{localStorage.setItem('acknowledged-trade-events',JSON.stringify([...acknowledged].slice(-1000)));}catch{}
    render();
  });
  function accept(event){
    if(!['ALERT_CE','ALERT_PE'].includes(event.decision)||!['PAPER','ALERT'].includes(event.mode)
      ||event.risk?.status!=='ALLOWED'||!event.trade_setup||!event.decision_id||acknowledged.has(event.decision_id))return;
    pending.set(event.decision_id,event);render();
  }
  window.addEventListener('orchestrator-entry',event=>accept(event.detail));
  // T-586: the desk page's one shared stream (desk-poll.js); a page without it opens its own
  const stream=window.MIA_DESK_POLL?.events?.facade?.()??new EventSource('/api/orchestrator/events');
  stream.addEventListener('decision',event=>{
    try{const decision=JSON.parse(event.data);accept(decision);window.dispatchEvent(new CustomEvent('orchestrator-entry',{detail:decision}));}catch{}
  });
  // T-250 V1: the SSE stream above delivers new decisions. Polling is only recovery after a disconnect or reload:
  // one cheap request for entry alerts newer than the last id seen, at the server-advised interval (default 30 s).
  // T-586 follow-up: once at load (the reload), then only while the shared stream is down and the tab is visible.
  let lastId=null,pollSeconds=30,loaded=false;
  const streamOk=()=>Boolean(window.MIA_DESK_POLL?.pushHealthy?.());
  async function poll(){
    if(busy)return;
    if(loaded&&(document.hidden||streamOk())){setTimeout(poll,pollSeconds*1000);return;}
    loaded=true;busy=true;
    try{
      const response=await fetch('/api/orchestrator/history/latest?limit=50'+(lastId?'&after='+encodeURIComponent(lastId):''));
      if(response.ok){const body=await response.json();if(body.latest_id)lastId=body.latest_id;
        if(body.poll_seconds)pollSeconds=Math.max(10,body.poll_seconds);(body.items||[]).forEach(accept);}
    }catch{}finally{busy=false;setTimeout(poll,pollSeconds*1000);}
  }
  poll();
  // T-341: the urgent-event effects layer (own file, own stylesheet) is loaded from here so the page shell needs no new tags.
  // T-883: the link records when it has loaded or failed (data-css-done), so the desk (desk-v2.js) can wait for it without
  // missing an event that fired before the desk script ran.
  if(!document.getElementById('alerts-fx-css')){const l=document.createElement('link');l.id='alerts-fx-css';l.rel='stylesheet';l.href='/alerts-fx.css';l.addEventListener('load',()=>{l.dataset.cssDone='ok';},{once:true});l.addEventListener('error',()=>{l.dataset.cssDone='failed';},{once:true});document.head.appendChild(l);}
  if(!window.MIA_ALERT_FX&&!document.getElementById('alerts-fx-js')){const sc=document.createElement('script');sc.id='alerts-fx-js';sc.src='/alerts-fx.js';document.body.appendChild(sc);}
})();
