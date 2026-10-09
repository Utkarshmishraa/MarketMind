"use strict";
(() => {
  // The banner only appears when alerts await acknowledgement; otherwise sound is one topbar icon.
  const panel=document.createElement('aside');panel.className='trade-alarm panel';panel.setAttribute('role','alert');panel.hidden=true;
  const message=document.createElement('strong');
  const enable=document.createElement('button');enable.className='icon-btn sound-btn';enable.type='button';
  // T-455 (13c): the icon is built from DOM nodes, never from an HTML string.
  const SVG='http://www.w3.org/2000/svg';
  const speaker=on=>{
    const svg=document.createElementNS(SVG,'svg');
    for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':'1.8','stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'}))svg.setAttribute(k,v);
    for(const d of ['M5 10v4h3l4 4V6L8 10H5Z',...(on?['M16 9a4 4 0 0 1 0 6','M18.5 6.5a7.5 7.5 0 0 1 0 11']:['m16 10 4 4M20 10l-4 4'])]){const p=document.createElementNS(SVG,'path');p.setAttribute('d',d);svg.appendChild(p);}
    return svg;
  };
  enable.replaceChildren(speaker(false));enable.title='Enable trade sound (browser audio is off)';enable.setAttribute('aria-label',enable.title);
  const acknowledge=document.createElement('button');acknowledge.className='btn';acknowledge.textContent='Acknowledge / stop sound';
  panel.append(message,acknowledge);
  document.getElementById('app').querySelector('.topbar')?.after(panel);
  { const tools=document.querySelector('.topbar-tools'); if(tools) tools.appendChild(enable); else document.getElementById('refresh-btn')?.before(enable); }   // R-101: sound lives on header row 2
  let audio=null,enabled=false,timer=null,busy=false;
  const pending=new Map();let acknowledged=new Set();
  try{acknowledged=new Set(JSON.parse(localStorage.getItem('acknowledged-trade-events')||'[]'));}catch{}
  function tone(){
    if(!audio||!enabled||!pending.size)return;
    const fx=window.MIA_ALERT_FX&&window.MIA_ALERT_FX.prefs();   // T-341: the header mute / volume also governs this entry alarm
    if(fx&&(fx.muted||fx.volume<=0))return;
    if(audio.state!=='running'){message.textContent=`${pending.size} unacknowledged trade alert(s). Browser audio paused; enable sound.`;return;}
    // R-090: one sound per alerts.yaml sound.min_gap_seconds across the page (gap is set by ideas-view.js from the monitor policy).
    const gate=window.MIA_SOUND_GATE=window.MIA_SOUND_GATE||{last:0,gap:null};
    if(gate.gap!=null&&Date.now()-gate.last<gate.gap)return;
    gate.last=Date.now();
    const oscillator=audio.createOscillator(),gain=audio.createGain();
    oscillator.connect(gain);gain.connect(audio.destination);oscillator.frequency.value=880;
    gain.gain.setValueAtTime(0,audio.currentTime);gain.gain.linearRampToValueAtTime(.12*(fx?fx.volume:1),audio.currentTime+.02);gain.gain.linearRampToValueAtTime(0,audio.currentTime+.35);
    oscillator.start();oscillator.stop(audio.currentTime+.4);
  }
  function render(){
    panel.hidden=!pending.size;
    if(pending.size){panel.classList.add('alarm-active');message.textContent=`${pending.size} trade alert(s) awaiting acknowledgement · ${[...pending.values()].map(v=>v.instrument||v.underlying||'Contract').join(', ')}${enabled?'':' · SOUND DISABLED'}`;
      if(!timer){tone();timer=setInterval(tone,1500);}
    }else{panel.classList.remove('alarm-active');if(timer)clearInterval(timer);timer=null;}
  }
  enable.addEventListener('click',async()=>{
    audio=audio||new (window.AudioContext||window.webkitAudioContext)();await audio.resume();enabled=true;
    enable.replaceChildren(speaker(true));enable.title='Trade sound on · waiting for approved entries';enable.setAttribute('aria-label',enable.title);enable.setAttribute('aria-pressed','true');render();
  });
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
  const stream=new EventSource('/api/orchestrator/events');
  stream.addEventListener('decision',event=>{
    try{const decision=JSON.parse(event.data);accept(decision);window.dispatchEvent(new CustomEvent('orchestrator-entry',{detail:decision}));}catch{}
  });
  // T-250 V1: the SSE stream above delivers new decisions. Polling is only recovery after a disconnect or reload:
  // one cheap request for entry alerts newer than the last id seen, at the server-advised interval (default 30 s).
  let lastId=null,pollSeconds=30;
  async function poll(){
    if(busy)return;busy=true;
    try{
      const response=await fetch('/api/orchestrator/history/latest?limit=50'+(lastId?'&after='+encodeURIComponent(lastId):''));
      if(response.ok){const body=await response.json();if(body.latest_id)lastId=body.latest_id;
        if(body.poll_seconds)pollSeconds=Math.max(10,body.poll_seconds);(body.items||[]).forEach(accept);}
    }catch{}finally{busy=false;setTimeout(poll,pollSeconds*1000);}
  }
  poll();
  // T-341: the urgent-event effects layer (own file, own stylesheet) is loaded from here so the page shell needs no new tags.
  if(!document.getElementById('alerts-fx-css')){const l=document.createElement('link');l.id='alerts-fx-css';l.rel='stylesheet';l.href='/alerts-fx.css';document.head.appendChild(l);}
  if(!window.MIA_ALERT_FX&&!document.getElementById('alerts-fx-js')){const sc=document.createElement('script');sc.id='alerts-fx-js';sc.src='/alerts-fx.js';document.body.appendChild(sc);}
})();
