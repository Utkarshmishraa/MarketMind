"use strict";
(() => {
  // T-1607: the bars, the detail lines and every message are desk-review.js rules shared with the React Desk (read at
  // use time: desk-review.js loads after this file)
  const R=()=>window.MIA_DESK_REVIEW;
  let report=null,chart=null,series=null,overlays=null;
  const summary=document.getElementById('replay-summary'),slider=document.getElementById('replay-position');
  const date=document.getElementById('replay-date'),button=document.getElementById('replay-kite');
  const selector=document.getElementById('replay-timeframe');
  // F7-07: an explanatory empty state instead of an empty 340 px chart box when no session can be shown.
  const box=document.getElementById('replay-chart'),empty=document.createElement('p');
  empty.className='replay-empty';empty.hidden=true;
  empty.style.cssText='margin:8px 0;padding:14px;border:1px dashed #263044;border-radius:8px;color:#9fb0c6;font-size:13px';
  box.before(empty);
  function showEmpty(message){box.style.display='none';empty.textContent=message;empty.hidden=false;}
  function showChart(){box.style.display='';empty.hidden=true;}
  function draw(){
    if(!report?.timeline?.length)return;
    const rows=report.timeline.slice(0,Number(slider.value)+1);
    if(!chart){
      chart=window.MIA_CHART.create(document.getElementById('replay-chart'),{height:340,autoSize:true,
        layout:{background:{color:'#182235'},textColor:'#dce6f2'},timeScale:{timeVisible:true,tickMarkFormatter:window.MIA_IST.tick},
        localization:{locale:'en-IN',timeFormatter:window.MIA_IST.time},
        grid:{vertLines:{color:'#263044'},horzLines:{color:'#263044'}}});
      series=chart.addCandlestickSeries();
      overlays=window.MIA_OVERLAYS.add(chart,[],document.getElementById('replay-chart').parentElement);
    }
    const bars=R().replayBars(report.timeline,slider.value,Number(selector.value));
    series.setData(bars);
    window.MIA_OVERLAYS.update(overlays,bars);
    const row=rows.at(-1);
    document.getElementById('replay-detail').textContent=R().replayDetail(row);
  }
  async function load(session){
    button.disabled=true;showChart();summary.textContent=R().REPLAY_TEXT.loading;
    report=null;document.getElementById('replay-download').disabled=true;
    slider.disabled=true;series?.setData([]);document.getElementById('replay-detail').textContent='';
    try{
      const response=await fetch('/api/orchestrator/replay/kite',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_date:session})});
      const data=await window.readMarketJson(response);if(!response.ok)throw new Error(data.detail);
      if(!Array.isArray(data.timeline))throw new Error(R().REPLAY_TEXT.noTimeline);
      if(!data.timeline.length){summary.textContent=R().REPLAY_TEXT.empty(session);showEmpty(R().REPLAY_TEXT.emptyBox(session));return 'empty';}
      report=data;date.value=session;slider.max=Math.max(data.timeline.length-1,0);slider.value=slider.max;
      slider.disabled=false;
      summary.textContent=R().replaySummary(data,session);
      document.getElementById('replay-download').disabled=false;draw();window.fitMarketChart(chart,document.getElementById('replay-chart'));return true;
    }catch(error){summary.textContent=R().REPLAY_TEXT.fail(error.message);
      showEmpty(R().REPLAY_TEXT.failBox(error.message));
      return String(error.message).includes('No closed session candles')?'empty':false;}
    finally{button.disabled=false;}
  }
  button.addEventListener('click',()=>{if(date.value)load(date.value);});
  slider.addEventListener('input',draw);selector.addEventListener('change',()=>{draw();chart?.timeScale().fitContent();});
  window.addEventListener('workspace-visible',event=>{
    if(event.detail==='Replay'&&report){draw();window.fitMarketChart(chart,document.getElementById('replay-chart'));}
  });
  document.getElementById('replay-download').addEventListener('click',()=>{
    if(!report)return;const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download=`nifty-replay-${report.session_date}.json`;link.click();URL.revokeObjectURL(url);
  });
  async function initial(){
    // F7-07: default to the LAST COMPLETED session: today only counts after the 15:30 IST close (no candles yet before).
    const ist=new Date(Date.now()+19800000),local=ist.toISOString().slice(0,10);
    const candidate=new Date(`${local}T12:00:00Z`);
    if(ist.getUTCHours()*60+ist.getUTCMinutes()<15*60+30)candidate.setUTCDate(candidate.getUTCDate()-1);
    for(let attempt=0;attempt<10;attempt++){
      const session=candidate.toISOString().slice(0,10);date.value=session;
      if(![0,6].includes(candidate.getUTCDay())){const result=await load(session);if(result!=='empty')return;}
      candidate.setUTCDate(candidate.getUTCDate()-1);
    }
    summary.textContent='No recent session returned by Kite. Select an earlier date or check broker access.';
    showEmpty('No recent session with candles was returned. Select an earlier date, or check the Kite login in MIA Settings.');
  }
  // R-1 (FT / UI review): the Kite session is fetched on the FIRST visit to the Replay tab, never on page load.
  let started = false;
  window.addEventListener('workspace-visible', event => { if (event.detail === 'Replay' && !started) { started = true; initial(); } });
})();
