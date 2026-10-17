"use strict";
(() => {
  const host=document.getElementById('option-alert-workspace');
  const items=new Map();
  let generation=0;
  const context=document.createElement('section');context.className='related-market-context panel';
  context.setAttribute('aria-label','Related market context');host.before(context);
  function dispose(){items.forEach(item=>item.charts.forEach(chart=>chart.remove()));items.clear();context.replaceChildren();}
  function text(parent,value,tag='p'){const node=document.createElement(tag);node.textContent=value;parent.appendChild(node);return node;}
  async function updateCandles(item){
    if(item.busy)return;item.busy=true;
    try{
      const values=await Promise.allSettled(item.frames.map(async frame=>{
        const response=await fetch(`/api/orchestrator/watch/chart?instrument_token=${item.contract.instrument_token}&timeframe=${frame}`);
        const data=await window.readMarketJson(response);if(!response.ok)throw new Error(data.detail || 'Candle data unavailable');return data;
      }));
      if(items.get(item.contract.instrument_token)!==item)return;
      values.forEach((result,index)=>{
        if(result.status==='rejected'){item.frameStatus[index].textContent=`${item.frames[index]} unavailable: ${result.reason.message}`;return;}
        try{
          item.series[index].setData(result.value.candles);
          window.MIA_OVERLAYS.update(item.overlays[index],result.value.candles,result.value);   // T-954: the served Supertrend
          window.fitMarketChart(item.charts[index],item.canvases[index]);
          item.frameStatus[index].textContent=result.value.candles.length?'Closed candles':'No closed candles for this timeframe';
        }catch(error){item.frameStatus[index].textContent=`${item.frames[index]} unavailable: ${error.message}`;}
      });
      item.status.textContent='Historical chart refresh every 60s · latest quote below updates every 5s.';
    }catch(error){item.status.textContent=`Market context unavailable: ${error.message}`;}
    finally{item.busy=false;}
  }
  async function quotes(){
    if(!items.size||document.hidden||context.hidden||host.closest('section')?.hidden)return;
    const current=[...items.values()];
    try{
      const params=new URLSearchParams();current.forEach(item=>params.append('symbols',item.contract.provider_symbol));
      const response=await fetch(`/api/market/quotes?${params}`);const data=await window.readMarketJson(response);
      if(!response.ok)throw new Error(data.detail || 'Quotes unavailable');
      current.forEach(item=>{
        const quote=data.quotes.find(row=>row.instrument===item.contract.provider_symbol);
        item.quote.textContent=quote?.status==='VALID'?`Latest quote: ${quote.last_price} · ${window.MIA_FMT.stamp(quote.observed_at || data.as_of)} IST · 5s polling`:`Quote ${quote?.status || 'MISSING'} · do not assume freshness`;
        if(quote?.status==='VALID')item.series.forEach(series=>{
          if(!item.priceLines)item.priceLines=[];
          const index=item.series.indexOf(series);
          if(item.priceLines[index])item.priceLines[index].applyOptions({price:quote.last_price});
          else item.priceLines[index]=series.createPriceLine({price:quote.last_price,color:'#facc15',lineWidth:1,title:'QUOTE'});
        });
      });
    }catch(error){current.forEach(item=>item.quote.textContent=`Live quote unavailable: ${error.message}`);}
  }
  async function related(contract){
    const revision=++generation;
    try{
      const response=await fetch(`/api/orchestrator/watch/related?instrument_token=${contract.instrument_token}`);
      const data=await window.readMarketJson(response);if(!response.ok)throw new Error(data.detail);
      if(revision!==generation)return;dispose();
      text(context,'Related market · 5m and 15m','h2');
      text(context,'Live quotes are separate from closed candles. No artificial intrabar candle is inferred.');
      for(const instrument of data.items){
        const section=document.createElement('section');context.appendChild(section);
        text(section,instrument.provider_symbol,'h3');const quote=text(section,'Loading latest quote…');const status=text(section,'Loading context candles…');
        const grid=document.createElement('div');grid.className='contract-chart-grid';section.appendChild(grid);
        const item={contract:instrument,quote,status,frames:['5m','15m'],charts:[],series:[],overlays:[],canvases:[],frameStatus:[]};
        item.frames.forEach(frame=>{
          const card=document.createElement('div');grid.appendChild(card);text(card,frame,'h4');
          item.frameStatus.push(text(card,'Loading closed candles…'));
          const canvas=document.createElement('div');card.appendChild(canvas);
          item.canvases.push(canvas);
          const chart=window.MIA_CHART.create(canvas,{height:210,autoSize:true,
            layout:{background:{color:'#13131e'},textColor:'#dce6f2'},timeScale:{timeVisible:true,tickMarkFormatter:window.MIA_IST.tick},
            localization:{locale:'en-IN',timeFormatter:t=>new Date(Number(t)*1000).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour12:false})}});
          const series=chart.addCandlestickSeries();item.charts.push(chart);item.series.push(series);
          item.overlays.push(window.MIA_OVERLAYS.add(chart,[],card));
          if(instrument.symbol===contract.underlying || contract.underlying==='NIFTY'&&instrument.symbol==='NIFTY 50'){
            for(const [name,value] of [['Trigger',contract.entry_trigger_level],['Invalidation',contract.underlying_invalidation]]){
              if(Number.isFinite(value)&&value>0)series.createPriceLine({price:value,color:name==='Trigger'?'#38bdf8':'#ef4444',title:name});
            }
          }
        });
        items.set(instrument.instrument_token,item);updateCandles(item);
      }
      quotes();
    }catch(error){if(revision===generation){dispose();text(context,`Related market unavailable: ${error.message}`);}}
  }
  window.addEventListener('watch-contract',event=>related(event.detail));
  window.addEventListener('contract-focus',event=>related(event.detail));
  window.addEventListener('workspace-visible',event=>{
    if(event.detail==='Markets')items.forEach(item=>item.charts.forEach((chart,index)=>window.fitMarketChart(chart,item.canvases[index])));
  });
  setInterval(quotes,5000);
  setInterval(()=>{if(!document.hidden)items.forEach(item=>updateCandles(item));},60000);
})();
