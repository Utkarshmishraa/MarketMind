"use strict";
(() => {
  const app=document.getElementById('app');
  const sections=[...app.querySelectorAll(':scope > section')];
  const watch=sections.find(section=>section.querySelector('#market-picker'));
  const replay=sections.find(section=>section.querySelector('#replay-date'));
  const triggered=document.getElementById('triggered-ideas');
  const evidence=[app.querySelector('.intel-grid'),app.querySelector('.setup-panel')].filter(Boolean);
  const operations=[document.getElementById('release-readiness'),app.querySelector('.health-bar'),app.querySelector('.operations-report'),app.querySelector('.audit-section')].filter(Boolean);
  const nav=document.createElement('nav');nav.className='workspace-tabs';nav.setAttribute('aria-label','Market workspace');
  app.querySelector('.topbar-tabs').appendChild(nav);
  const views={Triggered:[triggered],Markets:[watch],Replay:[replay],Evidence:evidence,Operations:operations};
  for(const [name,nodes] of Object.entries(views)) {
    const button=document.createElement('button');button.type='button';button.textContent=name;
    button.addEventListener('click',()=>select(name));nav.appendChild(button);
    nodes.forEach(node=>{if(node) app.appendChild(node);});
  }
  function select(name) {
    Object.entries(views).forEach(([view,nodes])=>nodes.forEach(node=>{if(node)node.hidden=view!==name;}));
    [...nav.children].forEach(button=>button.setAttribute('aria-pressed',String(button.textContent===name)));
    requestAnimationFrame(()=>{
      window.dispatchEvent(new Event('resize'));
      window.dispatchEvent(new CustomEvent('workspace-visible',{detail:name}));
    });
  }
  select('Triggered');
  // T-229: the Active trades "Charts" button opens the Markets tab (the panel itself is focused by option-alerts.js).
  window.addEventListener('workspace-select',event=>{if(views[event.detail])select(event.detail);});
  const status=document.getElementById('watch-status');
  const marketPicker=document.getElementById('market-picker'),underlyingPicker=document.getElementById('option-underlying');
  const contractPicker=document.getElementById('contract-picker');
  let markets=[],contracts=[],catalogue=null;
  let savedWatches=[];
  try{savedWatches=JSON.parse(localStorage.getItem('market-contract-watches')||'[]').filter(Number.isInteger).slice(-6);}catch{}
  function option(select,value,text){const node=document.createElement('option');node.value=value;node.textContent=text;select.appendChild(node);}
  function watchContract(contract){if(contract)window.dispatchEvent(new CustomEvent('watch-contract',{detail:contract}));}
  async function loadContracts(){
    contractPicker.replaceChildren();option(contractPicker,'','Loading contracts…');
    const wanted=underlyingPicker.value;
    try {
      const response=await fetch(`/api/orchestrator/watch/contracts?underlying=${encodeURIComponent(wanted)}`);
      const data=await window.readMarketJson(response);if(!response.ok)throw new Error(data.detail);
      if(underlyingPicker.value!==wanted)return;
      contracts=data.items;contractPicker.replaceChildren();
      option(contractPicker,'',contracts.length?'Select expiry / strike / type':'No listed options for this underlying');
      contracts.sort((a,b)=>a.expiry.localeCompare(b.expiry)||a.strike-b.strike||a.option_type.localeCompare(b.option_type))
        .forEach(row=>option(contractPicker,row.instrument_token,`${row.expiry} · ${row.strike} ${row.option_type} · lot ${row.lot_size}`));
    }catch(error){status.textContent=`Contract discovery unavailable: ${error.message}`;}
  }
  underlyingPicker.addEventListener('change',loadContracts);
  document.getElementById('watch-market').addEventListener('click',()=>watchContract(markets.find(row=>String(row.instrument_token)===marketPicker.value)));
  document.getElementById('watch-contract').addEventListener('click',()=>watchContract(contracts.find(row=>String(row.instrument_token)===contractPicker.value)));
  async function boot(){
    try{
      const response=await fetch('/api/orchestrator/watch/catalogue');catalogue=await window.readMarketJson(response);
      if(!response.ok)throw new Error(catalogue.detail);
      const indexNames=new Set(Object.values(window.MIA_DESK_MODEL?.INDEX_SPOT_NAMES||{}));
      const supportedIndices=catalogue.indices.filter(row=>indexNames.has(row.symbol));
      markets=[...supportedIndices,...catalogue.stocks];marketPicker.replaceChildren();underlyingPicker.replaceChildren();
      const indexGroup=document.createElement('optgroup');indexGroup.label='Indices';marketPicker.appendChild(indexGroup);
      const stockGroup=document.createElement('optgroup');stockGroup.label='NIFTY 50 stocks';marketPicker.appendChild(stockGroup);
      supportedIndices.forEach(row=>option(indexGroup,row.instrument_token,row.symbol));
      catalogue.stocks.forEach(row=>option(stockGroup,row.instrument_token,row.symbol));
      catalogue.option_underlyings.forEach(name=>option(underlyingPicker,name,name));
      const nifty=supportedIndices.find(row=>row.symbol==='NIFTY 50');
      if(nifty){marketPicker.value=String(nifty.instrument_token);watchContract(nifty);}
      let removed=0;
      for(const token of savedWatches){
        if(token===nifty?.instrument_token)continue;
        const known=markets.find(row=>row.instrument_token===token);
        if(known){watchContract(known);continue;}
        try{
          const response=await fetch(`/api/orchestrator/watch/chart?instrument_token=${token}&timeframe=5m`);
          if(response.ok)watchContract((await window.readMarketJson(response)).contract);else removed+=1;
        }catch{removed+=1;/* Removed/expired contracts are never silently replaced. */}
      }
      if(catalogue.option_underlyings.includes('NIFTY'))underlyingPicker.value='NIFTY';
      status.textContent=`WATCH ONLY · contracts are not trade approval. NIFTY 50 membership: ${catalogue.membership?.quality || 'UNAVAILABLE'}.`
        +(removed?` ${removed} saved watch(es) not shown: contract expired or no longer listed (T-229).`:'');
      loadContracts();
    }catch(error){status.textContent=`Watch catalogue unavailable: ${error.message}. Sample charts remain available.`;}
  }
  boot();
})();
