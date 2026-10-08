"use strict";
(() => {
  const host = document.getElementById('option-alert-workspace');
  const panels = new Map();
  const frames = ['1m','5m','15m','60m'];  // user, 5 Oct: 1-minute replaces the daily chart by default (1D stays selectable)
  const allFrames = ['1m','3m','5m','15m','60m','day'];
  const colors = ['#facc15','#f472b6','#38bdf8','#a78bfa','#fb923c'];
  function saveWatches(){
    try{localStorage.setItem('market-contract-watches',JSON.stringify([...panels.values()].filter(p=>p.manual&&!p.personal).map(p=>p.token).slice(-6)));}catch{}
  }
  function label(parent, text, tag='p') {
    const element=document.createElement(tag); element.textContent=text; parent.appendChild(element); return element;
  }
  function chartAt(container, height) {
    const chart=window.MIA_CHART.create(container,{height,autoSize:true,
      layout:{background:{color:'#13131e'},textColor:'#dce6f2'},
      grid:{vertLines:{color:'#263044'},horzLines:{color:'#263044'}},
      timeScale:{timeVisible:true,secondsVisible:false,tickMarkFormatter:window.MIA_IST.tick},
      localization:{locale:'en-IN',timeFormatter:time=>new Date(Number(time)*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour12:false})}});
    return chart;
  }
  async function loadFrame(panel, frame) {
    const node=panel.frames.get(frame);
    if (node.busy) return; node.busy=true;
    try {
      const response=await fetch(panel.manual ? `/api/orchestrator/watch/chart?instrument_token=${panel.token}&timeframe=${node.timeframe || frame}` : panel.demo ? `/api/orchestrator/demo/option-chart?option_type=${panel.optionType}&timeframe=${node.timeframe || frame}` : `/api/orchestrator/alerts/${encodeURIComponent(panel.id)}/chart?timeframe=${node.timeframe || frame}`);
      const data=await window.readMarketJson(response);
      if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));
      if(panels.get(panel.id)!==panel || !panel.details.isConnected)return;
      if (!window.LightweightCharts) throw new Error('Chart library unavailable');
      if (!node.series) {
        const main=chartAt(node.price,250), volume=chartAt(node.volume,60), rsi=chartAt(node.rsi,90);
        node.charts=[main,volume,rsi];
        node.series={candles:main.addCandlestickSeries(),
          ema:colors.map(color=>main.addLineSeries({color,lineWidth:1,priceLineVisible:false,lastValueVisible:false})),
          st:main.addLineSeries({color:'#22c55e',lineWidth:2,priceLineVisible:false}),
          vwap:main.addLineSeries({color:'#ffffff',lineWidth:2,priceLineVisible:false}),
          volume:volume.addHistogramSeries({priceFormat:{type:'volume'}}),
          rsi:rsi.addLineSeries({color:'#c084fc',lineWidth:2})};
        for (const price of [30,70]) node.series.rsi.createPriceLine({price,color:'#94a3b8',lineWidth:1,title:`RSI ${price}`,axisLabelVisible:true});
        for (const [key,value] of Object.entries(data.premium_levels)) {
          if (typeof value==='number' && Number.isFinite(value) && value>0)
            node.series.candles.createPriceLine({price:value,color:key.includes('stop')?'#ef4444':key.includes('target')?'#22c55e':'#38bdf8',
              lineWidth:2,title:key.replaceAll('_',' ').toUpperCase(),axisLabelVisible:true});
        }
      }
      node.series.candles.setData(data.candles);
      ['7','9','20','50','100'].forEach((period,i)=>node.series.ema[i].setData(data.ema[period]));
      node.series.st.setData(data.supertrend); node.series.vwap.setData(data.vwap);
      node.series.volume.setData(data.volume); node.series.rsi.setData(data.rsi);
      node.series.candles.setMarkers(data.signals.filter(s=>s.supertrend_crossover).slice(-3).map(s=>({time:s.time,
        position:s.supertrend_direction===1?'belowBar':'aboveBar',color:'#facc15',shape:'circle',text:'ST change'})));
      if (!node.fitted && node.price.getBoundingClientRect().width > 0) {
        node.charts.forEach((chart,index)=>window.fitMarketChart(chart,[node.price,node.volume,node.rsi][index])); node.fitted=true;
      }
      const last=data.signals.at(-1);
      // Colour legend instead of the long text (user, 5 Oct): each line's own colour, RSI and Supertrend at a glance.
      const chip=(text,color)=>{const el=document.createElement('span');el.className='chart-legend-chip';el.textContent=text;if(color)el.style.color=color;return el;};
      const up=last?.supertrend_direction===1;
      node.status.replaceChildren(
        ...(data.mode==='SIMULATED'?[chip('SIMULATED','#f59e0b')]:[]),
        chip(`RSI ${last?.rsi?.toFixed(1) ?? '…'}`,'#c084fc'),
        chip(`ST ${up?'▲':'▼'}`,up?'#22c55e':'#ef4444'),
        ...['7','9','20','50','100'].map((period,i)=>chip(`— EMA ${period}`,colors[i])),
        ...(data.timeframe==='day'?[]:[chip('— VWAP','#ffffff')]));
      node.status.title='Closed candles only (no intrabar candle). RSI 14 · Supertrend (7,3) direction · EMA 7/9/20/50/100'
        +(data.timeframe==='day'?' · VWAP needs intraday candles':' · VWAP');
    } catch (error) { node.status.textContent=`Chart unavailable: ${error.message}`; }
    finally { node.busy=false; }
  }
  function addPanel(alert) {
    const details=document.createElement('details'); details.open=!alert.personal&&panels.size===0;  // T-229: personal panels never auto-open if(alert.mode==='SIMULATED') details.dataset.sample='true'; host.appendChild(details);
    const contract=alert.trade_setup;
    label(details,`${alert.mode || 'SHADOW'} · ${alert.decision} · ${contract?.provider_symbol || 'contract not selected'} · ${alert.created_at}`, 'summary');
    const panel={id:alert.decision_id,details,frames:new Map(),demo:alert.mode==='SIMULATED',manual:alert.mode==='WATCH_ONLY',personal:Boolean(alert.personal),token:contract?.instrument_token,optionType:contract?.option_type}; panels.set(panel.id,panel);
    if(panel.manual){
      const remove=document.createElement('button');remove.type='button';remove.className='btn';remove.textContent='Remove watch';
      remove.addEventListener('click',()=>{panel.frames.forEach(node=>node.charts?.forEach(chart=>chart.remove()));panels.delete(panel.id);details.remove();saveWatches();});details.appendChild(remove);
      saveWatches();
    }
    if (!contract) { label(details,'This alert has no immutable selected-contract evidence. Option charts are blocked.'); return; }
    if (alert.personal) label(details,`Personal trade · ${contract.display_name} · avg ${contract.entry_trigger_level ?? '—'} · ${contract.underlying || ''} invalidation ${contract.underlying_invalidation ?? '—'} · levels and verdict on Athena → Personal trades`);
    else label(details,contract.option_type ? `${contract.underlying} trigger: ${contract.entry_trigger_level ?? alert.setup?.entry_trigger ?? 'unavailable'} | Underlying invalidation: ${contract.underlying_invalidation ?? 'unavailable'} | ${contract.option_type} · strike ${contract.strike} · expiry ${contract.expiry}` : `${contract.display_name || contract.provider_symbol} · underlying chart · no option selected. Index volume and VWAP may be unavailable.`);
    const grid=document.createElement('div'); grid.className='contract-chart-grid'; details.appendChild(grid);
    for (const frame of frames) {
      const card=document.createElement('section'); grid.appendChild(card);
      const selector=document.createElement('select');
      for (const choice of allFrames) {
        const option=document.createElement('option'); option.value=choice;
        option.textContent=choice==='day'?'1D':choice==='60m'?'1h':choice; option.selected=choice===frame; selector.appendChild(option);
      }
      card.appendChild(selector);
      const status=label(card,'Waiting to load…'); status.style.fontSize='14px';
      const price=document.createElement('div'),volume=document.createElement('div'),rsi=document.createElement('div');
      card.append(price,volume,rsi); panel.frames.set(frame,{status,price,volume,rsi,timeframe:frame});
      selector.addEventListener('change',()=>{
        const node=panel.frames.get(frame);
        if(node.busy) {selector.value=node.timeframe;return;}
        node.charts?.forEach(chart=>chart.remove()); node.series=null;node.fitted=false;
        node.timeframe=selector.value; loadFrame(panel,frame);
      });
    }
    const load=()=>{ if(details.open) {
      panel.frames.forEach(node=>node.charts?.forEach((chart,index)=>window.fitMarketChart(chart,[node.price,node.volume,node.rsi][index])));
      if(!panel.demo && contract.instrument_token) window.dispatchEvent(new CustomEvent('contract-focus',{detail:contract}));
      frames.forEach(frame=>loadFrame(panel,frame));
    } };
    details.addEventListener('toggle',load); load();
  }
  let busy=false;
  window.addEventListener('workspace-visible',event=>{
    if(event.detail!=='Markets')return;
    panels.forEach(panel=>{if(panel.details.open)panel.frames.forEach((node,frame)=>{
      node.charts?.forEach((chart,index)=>window.fitMarketChart(chart,[node.price,node.volume,node.rsi][index]));
      if(!node.series)loadFrame(panel,frame);
    });});
  });
  window.addEventListener('orchestrator-entry', event => {
    const alert=event.detail;
    if(!['ALERT_CE','ALERT_PE'].includes(alert.decision)||!['PAPER','ALERT'].includes(alert.mode)
      ||alert.risk?.status!=='ALLOWED'||!alert.trade_setup||panels.has(alert.decision_id))return;
    if(!panels.size)host.textContent='';
    addPanel(alert);panels.get(alert.decision_id).details.open=true;
  });
  window.addEventListener('watch-contract', event => {
    const contract=event.detail, id=`watch-${contract.instrument_token}`;
    if(panels.has(id)) { panels.get(id).details.open=true; return; }
    if(!panels.size) host.textContent='';
    panels.forEach(panel=>{panel.details.open=false;});
    addPanel({decision_id:id,decision:'MANUAL WATCH',mode:'WATCH_ONLY',trade_setup:contract,created_at:'No trade approval'});
    panels.get(id).details.open=true;
  });
  // Personal trades (user, 5 Oct): the user's open Kite positions get the same four charts automatically, from the
  // Tracker via the Orchestrator's read-only /personal/positions; closed positions are removed. Watch-only charts:
  // nothing here approves, sizes or places anything. T-229: keyed by the Tracker position id, never auto-opened; a
  // closed position's panel is labelled and removed after monitoring.closed_linger_seconds (0 = at once).
  function dropPanel(id) {
    const panel=panels.get(id);
    if(!panel)return;
    panel.frames.forEach(node => node.charts?.forEach(chart => chart.remove())); panel.details.remove(); panels.delete(id);
  }
  // T-389.1: both polls below (personal 15 s, history 60 s) go through the shared desk poller (one timer each, paused while the tab is hidden).
  const DESK_POLL = window.MIA_DESK_POLL || null;
  const PERSONAL_URL = '/api/orchestrator/personal/positions', HISTORY_URL = '/api/orchestrator/history?limit=200';
  const PERSONAL_POLL_MS = 15000;
  async function loadPersonal() {   // null = Tracker answered non-2xx: nothing changes
    const response = await fetch(PERSONAL_URL);
    return response.ok ? response.json() : null;
  }
  async function syncPersonalCharts() {
    if (DESK_POLL) return DESK_POLL.refreshNow(PERSONAL_URL);
    try { applyPersonal(await loadPersonal()); } catch { /* Tracker unreachable: personal charts simply not shown */ }
  }
  function applyPersonal(body) {
    try {
      if (!body) return;
      const open = new Map((body.items || []).filter(p => p.instrument_token && p.id).map(p => [`personal-${p.id}`, p]));
      const linger = Number(window.MIA_MONITOR?.config?.closed_linger_seconds) || 0;
      panels.forEach((panel, id) => {
        if (!panel.personal || open.has(id) || panel.closing) return;
        if (linger <= 0) { dropPanel(id); return; }
        panel.closing = true;
        const summary = panel.details.querySelector('summary');
        if (summary) summary.textContent = `CLOSED · ${summary.textContent}`;
        setTimeout(() => dropPanel(id), linger * 1000);
      });
      open.forEach((p, id) => {
        if (panels.has(id)) return;
        if (!panels.size) host.textContent = '';
        addPanel({decision_id: id, decision: 'PERSONAL TRADE', mode: 'WATCH_ONLY', personal: true,
          created_at: `your position · ${p.side || ''} ${Math.abs(p.quantity ?? 0) || ''} @ ${p.avg_price ?? '—'}`,
          trade_setup: {instrument_token: Number(p.instrument_token), provider_symbol: p.display_name || p.tradingsymbol,
            display_name: p.display_name || p.tradingsymbol, underlying: p.underlying, option_type: p.option_type,
            strike: p.strike, expiry: p.expiry, entry_trigger_level: p.avg_price,
            underlying_invalidation: p.levels?.underlying_invalidation}});
      });
    } catch { /* Tracker unreachable: personal charts simply not shown */ }
  }
  // 8 Oct 2026 ("UI shows my trades late"): 15 s, was 60 s; the pass-through is a local Tracker database read.
  if (DESK_POLL) DESK_POLL.subscribe(PERSONAL_URL, PERSONAL_POLL_MS, applyPersonal, () => { /* Tracker unreachable: personal charts simply not shown */ }, {load: loadPersonal});
  else { syncPersonalCharts(); setInterval(syncPersonalCharts, PERSONAL_POLL_MS); }
  // Active trades "Charts" button (ideas-view.js): open and show this position's panel; nothing else is collapsed.
  window.addEventListener('focus-position-chart', async event => {
    const id = `personal-${event.detail?.position_id}`;
    if (!panels.has(id)) await syncPersonalCharts();
    const panel = panels.get(id);
    if (!panel) return;
    panel.details.open = true;
    requestAnimationFrame(() => panel.details.scrollIntoView({block: 'start'}));
  });
  window.addEventListener('sample-disabled', () => {
    panels.forEach((panel,id) => { if(panel.demo) { panel.frames.forEach(node=>node.charts?.forEach(chart=>chart.remove())); panel.details.remove(); panels.delete(id); } });
    document.getElementById('sample-chart-label').hidden=true;
  });
  document.getElementById('sample-option-charts').addEventListener('click',async () => {
    document.getElementById('sample-chart-label').hidden=false;
    if(!panels.size) host.textContent='';
    for(const side of ['PE','CE']) {
      const id=`demo-${side}`;
      if(panels.has(id)) {panels.get(id).details.open=true;continue;}
      const response=await fetch(`/api/orchestrator/demo/option-chart?option_type=${side}&timeframe=5m`);
      const data=await window.readMarketJson(response);
      if(!response.ok) {label(host,'Sample chart could not load.');continue;}
      addPanel({decision_id:id,decision:`ALERT_${side}`,mode:'SIMULATED',trade_setup:data.contract,created_at:'UI SAMPLE'});
      panels.get(id).details.open=true;
    }
  });
  async function loadHistory() {
    const response=await fetch(HISTORY_URL);
    if(!response.ok) throw new Error('Alert history unavailable');
    return window.readMarketJson(response);
  }
  function historyFailed(error) { if(!panels.size) host.textContent=error.message; }
  function applyHistory(body) {
    try {
      const alerts=body.items.filter(a=>['ALERT_CE','ALERT_PE'].includes(a.decision));
      if(!panels.size) host.textContent=alerts.length?'':'No triggered CE / PE contracts yet. Watch alerts are not entries.';
      alerts.forEach(alert=>{if(!panels.has(alert.decision_id)) addPanel(alert);window.dispatchEvent(new CustomEvent('orchestrator-entry',{detail:alert}));});
      panels.forEach(panel=>{if(panel.details.open) panel.frames.forEach((_,frame)=>loadFrame(panel,frame));});
    } catch(error) { historyFailed(error); }
  }
  async function refresh() {
    if(busy) return; busy=true;
    try { applyHistory(await loadHistory()); }
    catch(error) { historyFailed(error); }
    finally { busy=false; }
  }
  if (DESK_POLL) DESK_POLL.subscribe(HISTORY_URL, 60000, applyHistory, historyFailed, {load: loadHistory});
  else { refresh(); setInterval(refresh,60000); }
})();
