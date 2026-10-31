'use strict';
// T-886: presentation only. Prices, risk and side remain the existing model/format helpers' figures.
// T-1512: every fact row goes through the ONE card-detail formatter (mia/web/lib/ui-core/fact-format.js, shared with the
// web).
(function(factory){
  const facts=require('../ui-core/fact-format.js');
  const backtest=require('../ui-core/backtest-status.js');
  const levels=require('../position-levels.js');   // T-2507 audit M7: the one levels reader
  const money=require('../ui-core/money.js');   // T-2507: the shared money and percent formats
  module.exports=factory(require('./desk-model.js'),require('./desk-format.js'),()=>facts,backtest,levels,money);
})(function(M,F,FX,BT,PL,MO){
  const numeric=v=>typeof v==='number'&&Number.isFinite(v);
  const UNKNOWN='UNKNOWN';
  const forbidden=/\b1R\b|1 R =|daily budget|risk percent/i;
  const wordCount=v=>String(v||'').trim().split(/\s+/).filter(Boolean).length;
  // a cut value keeps an ellipsis (the full text is always the tooltip): never a silently shortened figure
  const short=(v,max=12)=>{const w=String(v??'').trim().split(/\s+/).filter(Boolean);return w.length>max?`${w.slice(0,max-1).join(' ')} …`:w.join(' ')};
  const safeTip=v=>forbidden.test(String(v||''))?'':String(v||'');
  // T-2507: rupees and percents in the shared formats (lib/ui-core/money.js): whole rupees from ₹100, paise below
  const rupeeAmount=(value,sign=false)=>(!numeric(value)?UNKNOWN:Math.abs(value)>=100?MO.sentenceMoney(value,{sign}):MO.exactMoney(value,{sign}));
  const percentAmount=(value,sign=false)=>(!numeric(value)?UNKNOWN:sign?MO.signedNumber(value,1,'%'):`${MO.fixed(value,1)}%`);
  const price=v=>numeric(v)?F.price(v):UNKNOWN;
  function compact(raw){
    const text=String(raw??'—');
    if(forbidden.test(text))return /loading/i.test(text)?'loading…':'UNAVAILABLE';
    return text.replace(/([+−-]?)₹([\d,]+(?:\.\d+)?)/g,(_,sign,v)=>rupeeAmount(Number(v.replace(/,/g,''))*(sign==='−'||sign==='-'?-1:1),sign==='+'))
      .replace(/([+−-]?\d+(?:\.\d+)?)\s*%/g,(_,v)=>percentAmount(Number(v.replace('−','-')),v.startsWith('+')));
  }
  const labels={'1 lot':'Loss at stop','Quality checks':'Checks','Volume / OI':'Vol / OI','Capital':'Cash per lot','At current stop':'If stop fills','Entry condition':'Entry','Records':'Record','India VIX':'VIX'};
  // T-891 (c): a fact line (label + value) is at most 12 words. Known long model lines get a short value below; any other
  // long value loses its parentheses first, then its trailing ' · ' parts, then what follows a colon, so it ends on a
  // phrase boundary. Only a value with no boundary at all is cut, and that cut keeps its ellipsis. The model's full
  // wording is always the tooltip (`tip`), and `more` marks a shortened value.
  const LINE_WORDS=12;
  function fit(value,budget){
    const ok=v=>wordCount(v)<=budget;
    if(ok(value))return value;
    let v=value;for(let prev=null;prev!==v;){prev=v;v=v.replace(/\s*\([^()]*\)/g,'');}
    v=v.replace(/\s+/g,' ').trim();
    if(ok(v)&&v)return v;
    const parts=v.split(' · ');let out='';
    for(const part of parts){const next=out?`${out} · ${part}`:part;if(!ok(next))break;out=next;}
    if(out)return out;
    const head=parts[0].split(/:\s/)[0].trim();
    if(head&&ok(head))return head;
    return short(v,Math.max(2,budget));
  }
  const PRICE_RE=/\d[\d,]*\.\d+/g;
  // T-1512: the model's known dump lines said as one short sentence (the model's text stays the tooltip). Each rule reads
  // only the figures already in the line; anything it does not recognise falls through to the generic formatter.
  const VERDICT={PASS:'Passed',BLOCK:'Blocked',BLOCKED:'Blocked',UNAVAILABLE:'Not complete',HOLD:'Held back',HELD:'Held back',FAIL:'Failed',OK:'OK',THIN:'Thin','N/A':'Not run'};
  const verdictWord=v=>VERDICT[v]||v;
  const MODE_WORDS={enforce_negative:'holds only losing backtests',enforce:'holds unproven ideas',shadow:'only shows, never holds',off:'off'};
  const btSentence=s=>{   // 'family STAGED_BREAKDOWN PE · n 29279 · T1 55.0% · -₹355/lot · no symbol trades' (F.btStats)
    const m=/^(?:(family|symbol)\s*)?(?:([A-Z][A-Z0-9_]*(?: (?:CE|PE|BUY|SELL|BULLISH|BEARISH))?)\s*)?(?:·\s*)?(?:n (\d+)|too few trades to judge \(n=(\d+)\))(?: · T1 (\d+(?:\.\d+)?)%)? · ([−-]?₹[\d,.]+)\/lot/.exec(s);
    if(!m)return null;
    const n=Number(m[3]||m[4]),who=m[2]?`${m[2]}: `:m[1]==='symbol'?'This stock: ':'';
    const t1=m[5]?`, T1 first ${m[5]}%`:'';
    return `${who}${n} trades${m[4]?' (too few to judge)':''}${t1}, ${m[6].replace('-','−')} per lot${/LOSES MONEY/.test(s)?'; loses money':''}`;
  };
  function deskSentence(key,raw){
    let m;
    if(/^(Quality checks|Checks)$/.test(key)&&(m=/^([A-Z/]+)(?: · | )(\d+)(?: of |\/)(\d+)(?: evaluated)?(?: · (\d+) UNAVAILABLE \(INCOMPLETE\)| \((\d+) UNAVAILABLE\))?/.exec(raw))){
      const miss=m[4]||m[5];
      return `${verdictWord(m[1])}: ${m[2]} of ${m[3]} checks ran${miss?`, ${miss} could not run`:''}${/NONE SHOWN/.test(raw)?'; no edge shown':''}`;
    }
    if(key==='Backtest'){const b=btSentence(raw);if(b)return b;}
    if(key==='Backtest gate'&&(m=/^([A-Z/]+) · (.*?) · mode ([a-z_?]+)(.*)$/.exec(raw))){
      // T-1578: a held card says what approving it needs ("approve needs a written reason" or "not approvable")
      const held=/HELD: not approvable/.test(m[4])?'; cannot be approved':/HELD: approve needs a written reason/.test(m[4])?'; approve needs a written reason':'';
      return `${verdictWord(m[1])}: ${m[2]}${held}${m[3]!=='?'?`; gate ${MODE_WORDS[m[3]]||m[3]}`:''}`;
    }
    if(key==='Backtest gate'&&(m=/^HELD · (.*?) · HELD: (not approvable|approve needs a written reason)/.exec(raw)))return `Held back: ${m[1]}; ${m[2]==='not approvable'?'cannot be approved':'approve needs a written reason'}`;
    // T-1607 (gate desk-held-families-ui): the card's headline row (T-1578 "HELD · <what approving needs>") said the
    // generic "Held, not approvable" while its detail rows say "Held back: ...": one wording for both
    if(key==='Backtest gate'&&(m=/^HELD · (not approvable|approve needs a written reason)$/.exec(raw)))return `Held back; ${m[1]==='not approvable'?'cannot be approved':'approve needs a written reason'}`;
    if(key==='Quote'&&(m=/^([A-Z]+) · bid ([\d,.—]+) \/ ask ([\d,.—]+)(?: · as of (.+))?$/.exec(raw)))return `${verdictWord(m[1])}: bid ${m[2]}, ask ${m[3]}${m[4]?` at ${m[4]}`:''}`;
    if(key==='Premium now'){
      const lim=/chase limit ([\d.]+)%/.exec(raw),noLim=/chase limit not in this payload/.test(raw);
      const tail=lim?`; chase limit ${Number(lim[1])}%`:noLim?'; chase limit not sent':'';
      if((m=/^now ([\d,.]+)(?: \(([+−-])([\d.]+)%\))?/.exec(raw)))return `Now ${m[1]}${m[2]?`, ${m[3]}% ${m[2]==='+'?'above':'below'} the entry`:''}${/STALE/.test(raw)?' (stale)':''}${tail}`;
      if((m=/^no live quote(?: \((.*?)\))?/.exec(raw)))return `No live quote${m[1]?` (${m[1]})`:''}${tail}`;
      // T-1561: after the close the last premium keeps its paise and "(market closed)", the key fact (the generic fit
      // dropped the parentheses and compact() rounded ₹104.35 to ₹104)
      if((m=/^last premium ₹([\d,.]+) at (.+?) \(market closed\)(?: · (.+?))?(?: · chase limit .*)?$/.exec(raw)))return `Last premium ₹${m[1]} at ${m[2]} (market closed)${m[3]?`, ${m[3]}`:''}${tail}`;
    }
    if(key==='Measured'&&(m=/^(below chance|no edge shown|above chance) \(([\d.]+%) vs ([\d.]+%), (?:(\d+) )?(held-out|development|unknown split) sessions, ([A-Za-z_ ]+)\)$/.exec(raw))){
      return `${m[1]==='no edge shown'?'no edge':m[1]}: ${m[2]} vs ${m[3]} by chance, ${m[4]?`${m[4]} `:''}${m[5]} sessions (${m[6].toLowerCase()})`;
    }
    if(key==='Fills'&&(m=/^(BUY|SELL) ([\d,—]+)(?: \((\d+) lots?[^)]*\))? @ ([\d,.—]+)(?:\s*·\s*(.+))?$/.exec(raw))){
      return `${m[1]==='BUY'?'Bought':'Sold'} ${m[2]}${m[3]?` (${m[3]} lot${m[3]==='1'?'':'s'})`:''} at ${m[4]}${m[5]?`, ${m[5].replace(/\s*·\s*/g,', ')}`:''}`;
    }
    return null;
  }
  // T-1512 + T-1120: the server's one plain line of sizing facts ("1 lot costs ₹6,500 (premium … × lot size …) · loss at
  // stop ₹… per lot · your Kite cash ₹… covers N lots · charges per lot ₹… · worst case per lot ₹…") is shown as one fact
  // row per fact, whole (never cut at 12 words); the first row keeps the line's key and every row the full line as tooltip
  const SIZING_PARTS=[[/^1 (lot|share) costs (.*)$/,m=>`Cost of 1 ${m[1]}`,m=>m[2]],[/^loss at stop (.*)$/,()=>'Loss at stop',m=>m[1]],
    [/^your Kite cash (.*)$/,()=>'Kite cash',m=>m[1]],[/^charges per (lot|share) (.*)$/,m=>`Charges per ${m[1]}`,m=>m[2]],[/^worst case per (lot|share) (.*)$/,m=>`Worst case per ${m[1]}`,m=>m[2]]];
  function expandLine(l){
    if(l.k!=='Sizing facts'||!/ · /.test(String(l.v||'')))return [l];
    return String(l.v).split(' · ').map((part,i)=>{
      for(const [rx,lab,val] of SIZING_PARTS){const m=rx.exec(part);if(m)return {k:i?`Sizing facts: ${lab(m)}`:'Sizing facts',label:lab(m),v:val(m),tone:/unknown/.test(part)?'act':l.tone,tip:l.v,whole:true};}
      return {k:i?`Sizing facts ${i+1}`:'Sizing facts',label:'Sizing fact',v:part,tone:l.tone,tip:l.v,whole:true};
    });
  }
  // T-1512: the small headings a card's "Show details" groups its other facts under
  const GROUPS=[[/^(Quality checks|Checks|Backtest gate|Historical expectancy|Risk reward|.*ban list.*|F&O ban)$/i,'Checks'],[/^(Backtest|Rule basis|Measured)$/,'Backtest and study'],
    [/^(Quote|Spread|Volume \/ OI|Premium now|Premium|Hard to exit|Bid|Ask|Last trade|Spread % of premium|.*lots.*|Exit value|Exit total)$/i,'Price and liquidity'],
    [/^(Events|India VIX|Conflict)$/,'Context'],[/^(1 lot|1 lot loses|Worst case|Break-even|Open risk|At current stop|Trade R now|Sized on)$/,'Money at risk'],
    [/^(Lots that fit|Kite cash|Capital|Sizing facts.*)$/,'Size'],[/^(Time|Theta|Stop vs vol|Related|Horizon)$/,'Time and volatility']];
  const groupOf=r=>{for(const [rx,t] of GROUPS)if(rx.test(r.key))return t;return 'More facts';};
  function factRow(line){
    const raw=String(line.v??'—'),key=String(line.k||'Fact');
    let value=line.whole?raw:compact(raw),label=labels[key]||key;   // a split server fact keeps its own figures
    if(key==='Volume / OI'){
      const m=/^([\d,—]+) lots \(limit ≥ ([\d,—]+) lots\) · OI ([\d,—]+) lots \(limit ≥ ([\d,—]+) lots\)/.exec(raw);
      if(m)value=`${m[1]} / ${m[3]} lots (≥ ${m[2]} / ${m[4]})`;
    }
    if(key==='At current stop'){const m=/^([+−-]?₹[\d,.]+) if the stop .*\bgross\b/.exec(raw);if(m)value=`${compact(m[1])} gross`;}
    if(key==='Open risk'){const m=/^Open risk at the stops (₹[\d,.]+)/.exec(raw);if(m)value=`${compact(m[1])} at the stops`;}
    if(key==='Lots that fit')value=value.replace(/^Lots that fit:\s*/,'');
    if(key==='Premium now'){const m=/^now ([\d,.]+) \(([+−-]?[\d.]+%)\).*chase limit ([\d.]+%)/.exec(value);if(m)value=`now ${m[1]} (${m[2]}) · chase limit ${m[3]}`;}
    if(key==='Horizon'&&/^OPTION\b/.test(raw))value='OPTION · may carry';
    if(key==='1 lot'){
      const total=/=\s*(₹[\d,.]+)/.exec(raw);
      if(total)value=`${compact(total[1])} all-in`;
    }
    if(key==='Quality checks')value=value.replace(/(\d+) of (\d+) evaluated/,'$1/$2 run');
    if(key==='Spread'){
      const spread=/·\s*(\d+(?:\.\d+)?)%\s*\(limit\s*≤\s*(\d+(?:\.\d+)?)%\)/.exec(raw);
      const perLot=/=\s*(₹[\d,.]+)\/lot/.exec(raw);
      if(spread)value=`${percentAmount(Number(spread[1]))} (≤ ${compact(spread[2]+'%')})${perLot?' · '+compact(perLot[1])+'/lot':''}`;
    }
    if(key==='Worst case')value=value.replace(/ per lot if the premium goes to zero/,' / lot');
    if(key==='Records')value='Manual decision';
    if(/^loading\b/i.test(raw))value='loading…';
    if(/P&L|profit/i.test(key)&&/₹/.test(raw)){label='Review';value='See Review';}
    if(forbidden.test(label))label='Account facts';
    if(line.label)label=line.label;   // a fact split out of a longer line (expandLine) brings its own label
    label=short(label,4);
    if(!line.whole)value=fit(value,LINE_WORDS-wordCount(label));
    const said=/^loading\b/i.test(raw)||forbidden.test(raw)?null:deskSentence(key,raw);
    if(said)value=said;
    const X=FX&&FX();
    if(X){value=X.factValue(value);label=X.factLabel(label);}
    // T-891 (c) after the words: a code said in words can be longer than the code, so the row is fitted again, at its
    // last phrase boundary ('; ' then ', '), never mid-phrase; the full text stays the tooltip. A split fact is shown whole.
    const budget=LINE_WORDS-wordCount(label);
    while(!line.whole&&wordCount(value)>budget){const i=Math.max(value.lastIndexOf('; '),value.lastIndexOf(', '));if(i<=0){value=short(value,Math.max(2,budget));break;}value=value.slice(0,i);}
    const tip=safeTip(line.tip||raw);
    return {key,label,value,tone:line.tone||'calm',tip,more:Boolean(tip)&&value!==tip&&value!==compact(raw)};
  }
  // T-891 (b): with the ticket on screen, the Idea card keeps only what the ticket lacks. A level line (SL, T1-T3, or a
  // 'Levels' summary) whose prices the ticket's levels row already shows large is listed in `inTicket` instead of a row;
  // the entry condition keeps its mechanics (stop-limit, limit side) without the trigger price. A level that differs from
  // the ticket (an approved stop that has since trailed) stays a row.
  function ideaRows(lines,ticket){
    const shown=new Set([ticket.entry,ticket.stop,...(ticket.targets||[])].map(x=>x&&x.value).filter(v=>/\d/.test(String(v||''))));
    const prices=v=>String(v||'').match(PRICE_RE)||[];
    const rows=[],inTicket=[];
    for(const l of lines){
      const k=String(l.k||''),p=prices(l.v);
      if((/^(SL|T\d)$/.test(k)&&p.length&&shown.has(p[0]))||(k==='Levels'&&p.length&&p.every(x=>shown.has(x)))){inTicket.push(k);continue;}
      const r=factRow(l);
      if(k==='Entry condition'&&ticket.entry&&shown.has(ticket.entry.value)&&p.includes(ticket.entry.value)){
        const m=/\((stop-limit)[^)]*?(limit a little (?:above|below))\)/.exec(String(l.v));
        r.value=m?`${m[1]} · ${m[2]}`:'see the ticket';r.more=true;
        const X=FX&&FX();if(X)r.value=X.factValue(r.value);
      }
      rows.push(r);
    }
    return {rows,inTicket};
  }
  // T-1512: a collapsed card shows its 2-4 most important facts (the model's own headline picks, `headline`); "Show
  // details" shows the rest of its lines grouped under small headings. A headline fact and the full line it summarises
  // count once (the line moves to the face's tooltip, not to the details).
  const FACE_MAX=4,FACE_ALWAYS=new Set(['Broker GTT']);
  const ALIAS={Checks:'Quality checks',Premium:'Premium now','1 lot loses':'1 lot',Risk:'Status'};
  function faceAndGroups(s,rows,useRows){
    const head=!useRows&&Array.isArray(s.headline)&&s.headline.length?s.headline.filter(h=>h&&h.k).slice(0,FACE_MAX).map(factRow):[];
    if(rows.length<=FACE_MAX)return {face:rows,groups:[]};   // a short step shows every line (My trade: fills, LTP, stop, targets)
    let face=head.length?head:rows.slice(0,Math.min(3,rows.length));
    // a line the face already shows word for word is not repeated; a face fact that summarises a longer line keeps that
    // line in the details (the full figures, basis and limits) and its text as the face's tooltip
    const same=r=>face.some(f=>f.key===r.key&&f.value===r.value);
    face=face.map(r=>{const k=ALIAS[r.key]||r.key,full=rows.find(x=>x.key===k);return full&&full!==r&&full.tip?{...r,tip:full.tip,more:true}:r;});
    for(const r of rows)if(face.length<FACE_MAX&&r.tone==='crit'&&!face.some(f=>f.key===r.key||ALIAS[f.key]===r.key))face=[...face,r];
    // T-900: the broker's GTT always sits on the My trade face, right after the stop (the face keeps at most FACE_MAX facts)
    for(const r of rows.filter(x=>FACE_ALWAYS.has(x.key)&&!face.some(f=>f.key===x.key))){
      const at=face.findIndex(f=>/stop/i.test(f.key));face=[...face.slice(0,at+1),r,...face.slice(at+1)];
      while(face.length>FACE_MAX){const drop=face.map((f,i)=>[f,i]).reverse().find(([f])=>!FACE_ALWAYS.has(f.key)&&f.tone!=='crit');if(!drop)break;face=face.filter((_,i)=>i!==drop[1]);}
    }
    const groups=[];
    for(const r of rows){
      if(face.includes(r)||same(r))continue;
      const title=groupOf(r);let g=groups.find(x=>x.title===title);
      if(!g){g={title,rows:[]};groups.push(g);}
      g.rows.push(r);
    }
    return {face,groups};
  }
  function factCards(steps,ticket){
    // T-1048: a not-applicable step still gets a card when it carries an action (personal trade: "Track with this plan")
    return (steps||[]).filter(s=>(s.actions||[]).length||(!s.na&&(s.lines||[]).length)).map(s=>{
      const split=ticket&&s.id==='idea'?ideaRows(s.lines||[],ticket):{rows:(s.lines||[]).flatMap(expandLine).map(factRow),inTicket:[]};
      const {face,groups}=faceAndGroups(s,split.rows,Boolean(ticket&&s.id==='idea'));
      return {id:s.id,n:s.n,title:s.id==='risk'?'Risk for 1 lot':short(s.title),rows:split.rows,face,groups,inTicket:split.inTicket,
        tip:(s.notes||[]).map(safeTip).filter(Boolean).join('\n'),state:s.state,actionable:Boolean(s.actions?.length)};
    });
  }
  // T-1480 (design review 23 Oct, proposal 5): the three act-now facts of an open or near-entry card, always in the case
  // header: the stop, the loss at the stop (per lot) and how far the price is from what happens next (an idea: its entry,
  // or the trigger of an approaching one; an open trade: its stop). Each says plainly when it is not known. Words only from
  // figures the ticket already has; null for the other kinds (picks, watch rows, ended rows).
  // T-2507: how far the price is above (a short: below) the stop, the case header's "to stop" for every card with a stop
  function toStopText(stop,current,side){
    if(!numeric(stop))return 'no stop set';
    if(!numeric(current)||current<=0)return 'distance to stop unknown (no price)';
    const gap=(side==='SELL'?stop-current:current-stop)/current*100;
    return gap<=0?'at or past the stop':`${MO.percentOf(gap/100,gap<1?2:1)} ${side==='SELL'?'below':'above'} the stop`;
  }
  function actNow({kind,isPosition,appr,stop,current,side,premium,perLot,lv}){
    if(!isPosition&&kind!=='idea'&&kind!=='waiting')return null;
    const stopFact={label:isPosition?'Current stop':'Stop',text:numeric(stop)?price(stop):appr?'not set yet':'none set'};
    const lossText=appr&&!numeric(stop)?'set with the entry':!numeric(stop)?'no stop, loss not limited':perLot('SL')||'loss per lot unknown (lot size missing)';
    let dist;
    if(appr){
      const spot=lv&&numeric(lv.spot)?lv.spot:null;
      const gap=numeric(appr.trigger)&&numeric(spot)&&spot>0?Math.abs(spot-appr.trigger)/spot*100:null;
      dist=gap!==null?`${MO.percentOf(gap/100,gap<1?2:1)} to trigger (event spot)`:'distance to trigger unknown';
    }else if(isPosition)dist=toStopText(stop,current,side);
    else dist=premium?.closed?premium.text:numeric(premium?.vsEntry)?M.toEntryText(premium.vsEntry):'distance to entry unknown (no live price)';
    return {stop:stopFact,loss:{label:'Loss at the stop',text:lossText},dist:{label:appr?'To trigger':isPosition?'To stop':'To entry',text:dist}};
  }
  function ticketOf(row,steps,src,now){
    const r=row||{},s=r.src||{},kind=r.kind,idea=kind==='waiting'?s.idea:r.idea;
    const isIdea=['idea','waiting','ended','decided'].includes(kind);
    const isPosition=kind==='position';
    const phase=M.phaseOf(src?.session,src?.dayPolicy,now);
    let closed=phase.id==='closed';
    let entry=null,stop=null,targets=[],unit='price',lot=null,side='UNKNOWN',sideLabel='UNKNOWN',premium=null;
    let plain=null,contract=null,appr=null,yours=null,itemLv=null,posLv=null,levels=null,indexQ=null;
    if(isIdea){
      if(kind!=='waiting')itemLv=M.levelsOfItem(s,idea);   // T-1529: read once (the act-now facts reuse it)
      const lv=kind==='waiting'?{entry:idea?.entry,stop:idea?.stop,targets:idea?.targets||[],c:idea?.contract}:itemLv;
      ({entry,stop,targets, c:contract}=lv);unit=contract?'premium':'price';lot=F.lotOf(contract?.lot_size,s.liquidity?.lot_size,s.lot_size);
      const sd=M.ideaSideOf(s,{...(idea||{}),contract});side=sd.side;sideLabel=sd.label;premium=M.premiumFacts(s,now,src?.monitor?.config?.quote_stale_seconds);closed=closed||Boolean(premium.closed)/* Closed-market fix: pre-open too */;
      /* T-1288: an APPROACHING row has no premium entry or stop yet; the ticket shows the underlying trigger instead */appr=kind!=='waiting'&&M.approachPlan?M.approachPlan(s,idea):null;
    }else if(isPosition){
      /* T-1311 follow-up: SL and targets are MIA's (level_sources.mia), the same as the row; your GTT rides along as yours */
      const lv=PL.positionLevels(s);posLv=lv;entry=s.avg_price;stop=lv.stop;targets=lv.targets;yours=lv.yoursText?{label:/^your GTT/.test(lv.yoursText)?'Your GTT':'Yours',text:lv.yoursText.replace(/^your GTT /,''),...lv.yours}:null;unit=s.kind==='OPTION'?'premium':'price';side=s.side||'UNKNOWN';lot=s.lot_size;
      const lots=numeric(s.quantity)&&numeric(lot)&&lot>0&&s.quantity%lot===0?` (${s.quantity/lot} lot${s.quantity/lot===1?'':'s'})`:'';
      sideLabel=`${side} ${s.quantity??'UNKNOWN'}${lots}`;
      plain=F.plainPosition(s,{noPnl:true});
    }else if(kind==='watch'){
      /* T-2394 (live 30 Oct: 'TRIGGER UNKNOWN · NOW UNKNOWN · quote time missing'): a watch row read the cards of the other
         watch kinds. An index watch says its two levels and the live index price (the shell's index read); a contract watch
         says its underlying trigger, the idea's stop and targets and the live premium, as the approaching ticket does */
      const pay=s.payload||{},f=r.waitFacts||{};
      if(pay.contract){
        appr=M.approachPlan(s,null,{watch:true});contract=pay.contract;premium=f.premium||null;unit='premium';
        stop=numeric(f.stop)?f.stop:null;targets=f.targets||[];lot=F.lotOf(contract.lot_size);
        const sd=M.ideaSideOf(s,{contract});side=sd.side;sideLabel=sd.label;
      }else{
        levels={up:numeric(pay.bullish_above)?pay.bullish_above:null,down:numeric(pay.bearish_below)?pay.bearish_below:null,sym:pay.symbol||s.symbol||'NIFTY'};
        indexQ=r.indexQuote||null;unit='index';
      }
    }else{
      plain=F.plainWatchRow(r);const cards=plain?.cards||[];
      const read=re=>{const value=cards.find(c=>re.test(c.label))?.value;return value&&!/UNKNOWN|UNAVAILABLE|—/.test(value)?Number(value.replace(/,/g,'')):null};
      entry=read(/Trigger/);stop=read(/^Stop/);targets=(s.levels?.targets||s.targets||[]).filter(numeric);
      if(!targets.length){const target=read(/^Target/);if(numeric(target))targets=[target];}
      side=s.side||'UNKNOWN';sideLabel=side;unit=s.option_type||s.contract?'premium':'price';
    }
    const facts=M.levelFacts({entry,stop,targets:(targets||[]).filter(numeric),lotSize:lot,side,all:true});
    const perLot=label=>{const value=facts.find(f=>f.label===label)?.perLot;return numeric(value)?rupeeAmount(value,true)+'/lot':''};
    const seconds=isPosition?s.quote_age_seconds:isIdea||premium?premium?.ageS:levels?indexQ?.ageS:s.price?.age_seconds??s.quote_age_seconds??s.age_seconds;
    /* T-1327: a position priced from the stream's last trade (no trade since) is not ageing by its trade time; code review
       23 Oct #1: it is STALE exactly when the Tracker says so (quote_stale from its own stale answer), never by its source */
    const lastTrade=isPosition&&M.isLastStreamTrade(s);
    const stale=!closed&&(lastTrade?Boolean(s.quote_stale):Boolean(s.quote_stale)||Boolean(premium?.stale)||numeric(seconds)&&numeric(src?.monitor?.config?.quote_stale_seconds)&&seconds>src.monitor.config.quote_stale_seconds);
    // Half the server stale limit is an ageing presentation cue, never a gate or trading rule.
    const ageing=!lastTrade&&numeric(seconds)&&numeric(src?.monitor?.config?.quote_stale_seconds)&&seconds>src.monitor.config.quote_stale_seconds*.5;
    const ageState=closed?'closed':stale?'stale':!numeric(seconds)?'unknown':ageing?'ageing':'fresh';
    const detected=isIdea&&s.event_at?` · detected ${F.stamp(s.event_at).replace(/ IST$/,'')}`:'';
    const age=closed?`CLOSED · last ${src?.monitor?.as_of?F.stamp(src.monitor.as_of).replace(/ IST$/,''):'UNKNOWN'}`:
      stale?`⏸ ${F.staleAge(seconds)} · alerts paused`:numeric(seconds)?'':premium?.display&&premium.reason?`no quote · ${premium.reason}`:levels?`${levels.sym} price not available`:'UNKNOWN · quote time missing';
    /* T-1445 (owner 23 Oct: no timers running on cards): a fresh card shows NO age chip; the exact time is its tooltip.
       The chip shows only when the card is stale, closed or has no data, in whole minutes. */
    const ageTitle=numeric(seconds)&&!closed&&!stale?`Quote of ${F.stamp(new Date(now-seconds*1000).toISOString()).replace(/ IST$/,'')}${detected}`:'';
    const why=M.whyLine(r);
    const reason=(s.payload?.detail?.reasons||idea?.reasons||[])[0]||why.text||'Information only';
    const basis=isPosition?(s.link?'From MIA idea':'Your trade'):isIdea?reason:'Information only · UNPROVEN';
    const rawHorizon=isIdea?M.horizonOf(s,idea,contract):'';
    const horizon=isPosition?r.product||s.product||'PRODUCT UNKNOWN':isIdea?(/^OPTION/.test(rawHorizon)?'OPTION · may carry':/^see the notification/.test(rawHorizon)?'HORIZON UNKNOWN':short(rawHorizon,4)):'';
    const current=isPosition?s.ltp:isIdea||premium?premium?.live:levels?indexQ?.value:s.ltp??s.price?.value;
    const act=actNow({kind,isPosition,appr,stop,current,side,premium,perLot,lv:itemLv});
    /* T-1480: an idea's NOW sub is its distance to the entry (or trigger) in words (act.dist); a position keeps its price
       word there and shows the distance to its stop in a cell of its own */
    const nowSub=isIdea&&act&&!appr?act.dist.text:isIdea&&premium?.display?(numeric(premium.live)?`${premium.basis} · ${premium.stale?'STALE':'live'}`:premium.reason||'no quote'):isIdea?'':isPosition?(r.priceWord||M.positionPriceWord(s)||'Kite quote'):premium?(numeric(premium.live)?`premium ${premium.basis} · ${premium.stale?'STALE':'live'}`:premium.reason||'no live quote'):levels?(indexQ?`${levels.sym} index · live`:'no index price'):plain?.cards?.find(c=>/Distance/.test(c.label))?.value||'';
    const noSide=!isIdea&&!isPosition&&side==='UNKNOWN';
    return {instrument:r.name||UNKNOWN,direction:noSide?'— no side':`${/bearish|SELL|PE/.test(sideLabel)?'▼':'▲'} ${sideLabel}`,glyph:noSide?'':/bearish|SELL|PE/.test(sideLabel)?'▼':'▲',sideLabel,horizonTip:rawHorizon,status:isIdea||isPosition?r.chip?.text||UNKNOWN:'INFORMATION ONLY',
      horizon,age:age?short(age):'',ageTitle,ageState,test:Boolean(r.test),gone:Boolean(r.gone),kind,
      entry:appr?{label:'TRIGGER',value:numeric(appr.trigger)?price(appr.trigger):UNKNOWN,sub:`${appr.underlying} ${appr.dir} · entry not set yet`}:
        /* T-2394: an index watch's two levels, each with its side */
        levels?{label:'TRIGGERS',value:[numeric(levels.up)?`above ${price(levels.up)}`:'',numeric(levels.down)?`below ${price(levels.down)}`:''].filter(Boolean).join(' / ')||'no levels in this answer',sub:`${levels.sym} index · calls above, puts below`}:{label:isPosition?'AVG':isIdea?`ENTRY ${side==='SELL'?'≤':'≥'}`:'TRIGGER',value:price(entry),sub:unit},
      /* T-1480: the stop cell's sub is the loss at the stop for every open or near-entry card (a position's too); a
         position's trailed-from note rides in `note` (the Levels card and the cell's tooltip) */
      stop:{label:isPosition?'CURRENT STOP':'STOP',value:numeric(stop)?price(stop):appr?'not set yet':isPosition?'NO STOP':levels?'none':'none set',sub:act?act.loss.text:isPosition?'current stop':appr&&!numeric(stop)?'set with the entry':levels?'levels only, not a trade':perLot('SL'),
        /* T-2050: a position's stop is the one in force; its source and a tighter MIA trail are said beside it, never as the stop */
        note:isPosition?[posLv&&posLv.sourceText?posLv.sourceText.replace(/^ \((.*)\)$/,'$1'):'',posLv&&posLv.trailText,(!posLv||posLv.source==='MIA_RULE')&&s.stop_trailed&&numeric(s.initial_stop)?`initial ${price(s.initial_stop)}`:''].filter(Boolean).join(' · '):''},
      act,
      targets:(targets||[]).filter(numeric).slice(0,3).map((v,i)=>({label:`T${i+1}`,value:price(v),sub:perLot(`T${i+1}`)})),
      now:{label:'NOW',value:levels&&!numeric(current)?'not available':price(current),sub:isIdea&&act&&!appr?nowSub:short(compact(nowSub))},
      basis:{text:short(safeTip(basis)||'Information only',8),tip:safeTip(reason)},
      /* owner 23 Oct: the Levels card is the FULL ladder (every target, not the header's T1-T3) */
      allTargets:(targets||[]).filter(numeric).map((v,i)=>({label:`T${i+1}`,value:price(v),sub:perLot(`T${i+1}`)})),   // T-1529: levelFacts' money, no second copy
      yours,
      ladder:{entry,stop,targets:(targets||[]).filter(numeric).slice(0,3),unit,ltp:current,ltpLabel:'now',side}};
  }
  // T-888: an alert text over `max` words is cut at its last phrase boundary inside the limit (': ', ' · ', '; ', ', ', ' ('),
  // never mid-phrase ("Stop level reached: your plan" lost "says exit"); with no boundary, the first words and an ellipsis
  function phraseCut(text,max=12){
    const t=String(text??'').trim().replace(/\s+/g,' ');
    if(wordCount(t)<=max)return t;
    let best='';const re=/: | · |; |, | \(/g;
    for(let m=re.exec(t);m;m=re.exec(t)){const head=t.slice(0,m.index).trim();if(wordCount(head)<=max)best=head;else break;}
    return best||short(t,max);
  }
  // T-1574 (the Desk moves into the web app): the case card's header as data, for the React Desk (and, at switch-over,
  // the only header builder). Line 1: name, side, status, horizon (the expiry when one is known), then at most two
  // warnings ranked (past SL, weak entry, hard to exit, held, conflict, chase, the rest) and a "+n" holding the others;
  // the act-now facts ride on the level cells; the guard / chase sentences under it; line 2: age, symbol, Kite, quick view,
  // why?, the measured edge and the decision. Words and figures only from the model and the ticket (T); nothing new.
  const WARN_RANK=t=>(/PAST SL/.test(t)?0:/weak|R:R/i.test(t)?1:/HARD TO EXIT/.test(t)?2:/HELD/.test(t)?3:/CONFLICT/.test(t)?4:/Price ran/.test(t)?5:6);
  const KIND_LABEL={ended:'Ended today · read-only',waiting:'Approved idea · waiting for your entry',idea:'Idea to approve',pick:"Today's pick",observed:'Observed signal',watch:'Index watch',approaching:'Paper idea (approaching)',closed:'Closed today',decided:'Decided today'};
  const kindLabel=row=>row.kindLabel||(row.kind==='position'?(row.src&&row.src.link?'Active · from an MIA idea':'Active · personal position'):KIND_LABEL[row.kind]||String(row.kind||'').replaceAll('_',' '));
  function caseHead(row,steps,T,src,ctx){
    const c0=ctx||{},now=c0.now,phase=c0.phase||M.phaseOf(src&&src.session,src&&src.dayPolicy,now);
    const s=row.src||{},isIdea=row.kind==='idea',ideaLike=isIdea||row.kind==='position';
    const weak=ideaLike?M.weakEntryOf(s):null;
    const guards=isIdea?M.guardWarnings(s):[];
    const chase=ideaLike?M.chaseOf(s):null;
    const c=isIdea?M.levelsOfItem(s,row.idea).c:row.kind==='waiting'?s.idea&&s.idea.contract:null;
    const sd=isIdea||row.kind==='waiting'?M.ideaSideOf(s,isIdea?{...(row.idea||{}),contract:c}:s.idea):null;
    const exp=row.expiry||(c&&c.expiry?M.expiryFacts(c.expiry,phase,now,src&&src.sessionDays):null);
    // the chips in the order the old header drew them; then ranked
    const chips=[];
    if(weak)chips.push({text:weak.text,tone:'crit',tip:weak.tip,testid:'weak-entry',rank:1});
    guards.forEach(g=>chips.push({text:g.chip,tone:'act',tip:`${g.text}. ${M.ADVISORY_TEXT}.`,testid:`guard-${g.name}`,rank:7}));
    if(chase)chips.push({text:chase.short,tone:chase.tone,tip:chase.tip,testid:'chase-warning',state:chase.state,rank:7});
    const tags=[];
    if(row.gone||T.gone)tags.push({text:'LEFT THE LIST',tone:'mute'});
    if(exp)tags.push({text:exp.text,tone:exp.today?'act':'mute',expiry:true});
    (row.flags||[]).forEach(f=>tags.push({text:f,tone:'act'}));
    if(row.test)tags.push({text:'TEST',tone:'test'});
    const ideas=Array.isArray(src&&src.ideas)?src.ideas:[];
    const carryIdea=row.kind==='approaching'?s:row.ideaId?ideas.find(i=>i.idea_id===row.ideaId):null;
    const carry=carryIdea?M.carryFacts(carryIdea,(src&&src.sessionDays)||null,now):null;
    if(carry){
      tags.push({text:'CARRIED OVERNIGHT',tone:'act',tip:carry.notes.join(' ')});
      if(carry.dteText)tags.push({text:carry.dte===null?'Trading days to expiry not known':`${carry.dte} trading day${carry.dte===1?'':'s'} to expiry`,tone:carry.dteLow?'crit':'mute'});
    }
    const warns=[...chips,...tags.filter(t=>!(exp&&t.text===exp.text)).map(t=>({...t,rank:WARN_RANK(t.text)}))]
      .map((w,i)=>({...w,i})).sort((a,b)=>a.rank-b.rank||a.i-b.i);
    const horizon=T.horizon?{text:exp?exp.text:T.horizon,tone:exp&&exp.today?'act':'',tip:T.horizonTip||T.horizon}:null;
    const why=M.whyLine(row);
    const basisTip=`${['idea','waiting','ended','decided'].includes(row.kind)?'Rule':'Basis'}: ${T.basis.tip||T.basis.text}`;
    // T-2507 (design 8.1): the Past results chip (net per lot after costs, trades, the date the results run to; "not
    // current" when the night's backtest did not finish) replaces the Measured chip and the Desk's backtest banner
    const fe=row.familyEvidence;
    const bt=src&&src.dayPolicy&&src.dayPolicy.backtest_results?BT.backtestStatus(src.dayPolicy.backtest_results,{now:now||Date.now()}):null;
    const pr=isIdea||row.kind==='waiting'?M.pastResults(s,bt):null;
    const past=pr?{text:pr.text,tone:pr.tone,stale:pr.stale,tip:[pr.tip,fe&&fe.tip,basisTip].filter(Boolean).join('\n'),label:`${pr.text}. ${basisTip}.`}:null;
    const na=(steps||[]).filter(x=>x.na);
    const naChip=na.length&&['pick','observed','watch','approaching'].includes(row.kind)?{text:'Not takeable now',tip:F.naLine(na,row.kind)}:null;
    // T-2507 (design 8.1): the header keeps the stop and how far the price is from it; entry, targets and the price now
    // are the Trade levels card's. An approaching idea (no stop yet) says how far its trigger is; an index watch shows
    // its two levels.
    const lad=T.ladder||{};
    const cells=T.entry.label==='TRIGGERS'?[{field:'entry',kind:'entry',...T.entry}]:[{field:'stop',kind:'stop',...T.stop,act:T.act?{value:'stop',sub:'loss'}:null},
      T.entry.label==='TRIGGER'&&T.act?{field:'dist',kind:'dist',label:T.act.dist.label,value:T.act.dist.text,sub:'',act:{value:'dist'}}
        :{field:'dist',kind:'dist',label:'To stop',value:toStopText(lad.stop,lad.ltp,lad.side),sub:'',act:{value:'dist'},state:T.ageState}];
    cells.forEach(x=>{x.keepSub=x.kind==='stop';x.title=`${x.label} ${x.value}${x.sub?` ${x.sub}`:''}${x.kind==='stop'&&T.stop.note?` · ${T.stop.note}`:''}`;});
    return {name:row.name,side:sd?{side:sd.side,label:sd.label,glyph:T.glyph||'▲'}:null,direction:T.direction,
      kind:sd?null:kindLabel(row),status:{text:T.status,tone:(row.chip&&row.chip.tone)||'info'},horizon,
      warnings:warns.slice(0,2),more:warns.slice(2),cells,act:T.act,
      guardNote:guards.length?`${guards.map(g=>g.text).join(' · ')}`:'',chaseNote:chase?{text:chase.text,tone:chase.tone}:null,advisory:M.ADVISORY_TEXT,
      age:{text:T.age,state:T.ageState,title:T.ageTitle},symbol:F.kiteSymbolText(row.symbol)||'',exchange:row.exchange||'NFO',
      kite:Boolean(row.symbol&&(row.kind==='position'||isIdea||row.kind==='waiting')),
      why:why.text?{label:`Why am I seeing this: ${row.chip?row.chip.text:String(row.kind||'').replaceAll('_',' ')}`,text:`${why.text}${why.source?` Source: ${why.source}.`:''}`,term:why.term||null}:null,
      // T-2018: a paper-only option idea says why in one plain line (the server refuses its approval)
      paperNote:row.paperOnly?row.paperOnly.reason:'',
      past,naChip,test:Boolean(T.test),gone:Boolean(T.gone||row.gone)};
  }
  // Owner 23 Oct: the Trade levels card: the entry (or average, or an approaching idea's trigger), the stop (current /
  // trailed), EVERY target T1..Tn with its rupees per lot and (T-2507) the price now with its distance; null when the
  // ticket has no level at all. T-1512: the price and its rupees per lot are two parts of one value; `sub` is said in
  // words by the caller's factValue.
  function levelsCardOf(T){
    const lad=T&&T.ladder||{};
    if(!T||!(numeric(lad.entry)||numeric(lad.stop)||(T.allTargets||[]).length||T.entry.label==='TRIGGER'))return null;
    const rows=[{key:'entry',label:T.entry.label,value:T.entry.value,sub:T.entry.label==='TRIGGER'?T.entry.sub:'',tone:''},
      {key:'stop',label:T.stop.label,value:T.stop.value,sub:[T.stop.sub==='current stop'?'':T.stop.sub,T.stop.note].filter(Boolean).join(' · ').replace(/\s*·\s*/g,', '),tone:'act'},
      ...(T.allTargets||[]).map(t=>({key:t.label,label:t.label,value:t.value,sub:String(t.sub||'').replace(/\s*·\s*/g,', '),tone:''}))];
    if(T.yours&&T.yours.text)rows.push({key:'yours',label:T.yours.label||'Your GTT',value:T.yours.text,sub:'yours, for reference',tone:'mute'});   // T-1311: never SL / T1
    rows.push({key:'now',label:T.now.label,value:T.now.value,sub:String(T.now.sub||'').replace(/\s*·\s*/g,', '),tone:T.ageState==='stale'?'act':''});
    return {rows,label:`${lad.unit==='premium'?'option premium':'price'} in ₹, per lot where known`};
  }
  // owner 23 Oct: the case cards in the order a trader reads them (the Levels card first, then what to do now, risk at the
  // stop and money, evidence and the four questions, the idea's details, outcome, market context, this row's events)
  // T-2507 (design 8.2 Desk): act now (Decision, Size), watch (Trade levels, Against the plan, Past results), information
  // (Option strike context, This idea's alerts, AI note); then the step cards of trades and ended ideas.
  const CARD_ORDER=Object.freeze(['decision','size','levels','plan','past','strike','events','ai','alert','trade','evidence','idea','outcome','exit-liquidity','process']);
  const CARD_NAMES=Object.freeze({decision:'Decision',size:'Money needed per lot',levels:'Trade levels',plan:'Against the plan',past:'Past results',
    strike:'Option strike context',events:"This idea's alerts",ai:'AI note',score:'How it was ranked'});
  // ── T-1601 (part B): the rules both Desks draw for the chart, TEST data, the alert cap / flood line and the phone ──
  // The chart of a row (desk-v2 openChart, React DeskChart): a live watch row by its Kite token, otherwise the idea's own
  // stored candles. null = no chart for this row; a TEST row has none (T-1851: its run's sandbox has no chart read).
  function chartSourceOf(row){
    if(!row||row.test)return null;
    const token=Number(row.token);
    if(token>0)return {kind:'watch',token};
    if(row.ideaId)return {kind:'idea',ideaId:row.ideaId,instrument:row.symbol&&row.exchange==='NFO'?'contract':'underlying'};
    return null;
  }
  // the chart's entry / stop / targets of a row (the lines drawn on it and the chips over it)
  function chartLevelsOf(row){
    const s=(row&&row.src)||{};
    if(!row)return {};
    if(row.kind==='position'){const lv=PL.positionLevels(s);return {entry:s.avg_price,stop:lv.unavailable?s.current_stop??s.stop:lv.stop,targets:s.targets||[]};}   // T-2050: the stop in force (a row without a level block keeps its own stop)
    if(row.kind==='idea'){const l=M.levelsOfItem(s,row.idea);return {entry:l.entry,stop:l.stop,targets:l.targets||[]};}
    if(row.kind==='waiting')return {entry:s.idea&&s.idea.entry,stop:s.idea&&s.idea.stop,targets:(s.idea&&s.idea.targets)||[]};
    if(row.kind==='pick')return {entry:s.levels&&s.levels.entry,stop:s.levels&&s.levels.stop,targets:(s.levels&&s.levels.targets)||[]};
    if(row.kind==='paper')return {entry:s.entry,stop:s.stop,targets:s.targets||[]};
    return {};
  }
  // [{key: 'Entry' | 'SL' | 'T1'.., price, tone}] of chartLevelsOf (at most three targets; unknown levels left out)
  function chartLevelList(row){
    const lv=chartLevelsOf(row),out=[];
    if(numeric(lv.entry)&&lv.entry>0)out.push({key:'Entry',price:lv.entry,tone:'info'});
    if(numeric(lv.stop)&&lv.stop>0)out.push({key:'SL',price:lv.stop,tone:'crit'});
    (lv.targets||[]).slice(0,3).forEach((t,i)=>{if(numeric(t)&&t>0)out.push({key:`T${i+1}`,price:t,tone:'dec'});});
    return out;
  }
  // the chart's timeframes: [label, watch timeframe, idea timeframe (1m is not stored for an idea)]
  const CHART_TFS=Object.freeze([['1m','1m',null],['5m','5m','5m'],['15m','15m','15m'],['1h','60m','60m'],['1D','day','day']]);
  // the timeframe a chart opens on: an NSE stock / index watch row on 15m, everything else on 5m
  const chartDefaultTf=(row,src)=>(src&&src.kind==='watch'&&row&&row.exchange==='NSE'?'15m':'5m');
  // the read of one chart (apiBase: '/api/orchestrator'): {url, tf, note}
  function chartRequest(apiBase,src,tfLabel){
    const spec=CHART_TFS.find(t=>t[0]===tfLabel)||CHART_TFS[1];
    if(src.kind==='watch')return {url:`${apiBase}/watch/chart?instrument_token=${src.token}&timeframe=${spec[1]}`,tf:spec[0],note:''};
    const tf=spec[2]||'5m',note=spec[2]?'':' · 1m is not stored for this idea, showing 5m';
    return {url:`${apiBase}/ideas/${encodeURIComponent(src.ideaId)}/chart?mode=live&instrument=${src.instrument}&timeframe=${tf}`,tf:spec[0],note};
  }
  // the chart's one status line: reference only, closed candles, the last candle's time, and TEST DATA on a replayed row
  function chartStatus(row,tf,lastSec,note){
    return `Reference only · ${tf} closed candles${numeric(lastSec)?` · last ${F.istClock(new Date(lastSec*1000).toISOString())} IST`:' · none yet'}${row&&row.stale?' · LTP stale':''}${row&&row.test?' · TEST DATA':''}${note||''}`;
  }
  // TEST data: the one state line while the Desk shows replayed rows (testMode = GET /test-mode)
  function testBanner(testMode){
    const t=testMode||{};
    return `TEST DATA · ${t.label||'replay'} (${((t.replay&&t.replay.default_sessions)||[]).join(', ')}) · never forwarded, never approvable · your live trades stay on top · press Live to return`;
  }
  // T-1607: the Orchestrator-down line over the case (both Desks): the rows stay the last known, never blanked or inferred
  function monitorDownLine(monitor,error){
    if(!error)return null;
    const at=monitor&&monitor.as_of?F.istClock(monitor.as_of):'';
    return {text:`Orchestrator DOWN · rows as of ${at||'UNKNOWN'} · retrying`,
      title:`Orchestrator not answering (${error}); retrying. Rows are the last known${at?` (${at})`:''}; nothing is inferred.`};
  }
  // R-101: the daily cap line under To decide ("+N more today (cap reached)"; open: "Hide the N capped ideas")
  function capLineOf(lane,cap,open){
    const n=lane&&lane.capped;
    if(!n)return null;
    return {text:open?`Hide the ${n} capped idea${n===1?'':'s'} (cap ${cap} reached)`:`+${n} more today (cap reached)`,
      title:`Your daily cap of ${cap} new-idea alerts (Alerts/day, saved for every device) is reached: later ideas fold here and stay in Review → Alert history. Alerts about your own trades are never capped.`};
  }
  // T-1270: an alert on no row. A service kind gets its own label, its plain line and the colour of its severity.
  function looseTagOf(g){
    const a=(g&&g.latest)||{},kind=M.alertKindOf(a),def=M.SERVICE_ALERT_KINDS[kind],line=M.serviceAlertText(a);
    const tail=`${F.istClock(a.event_at)}${g.count>1?` ×${g.count}`:''}`;
    if(!def||!line)return {kind:null,label:'',text:`${F.words(a.event_type).toLowerCase()} ${tail}`,tone:g.tier==='critical'?'crit':'act',css:`t-${g.tier==='critical'?'crit':'act'}`};
    return {kind,label:def.label,text:` ${line} ${tail}`,tone:g.tier==='critical'?'crit':g.tier==='action'?'act':'info',css:`${M.severityTone(g.tier)} ${def.css}`};
  }
  // the row an alert on no row is acknowledged under (its name in the ack record)
  const looseAckRow=g=>({name:(g&&g.latest&&(g.latest.tradingsymbol||g.latest.symbol||g.latest.title))||'alert not on a row'});
  // Flood mode (monitor.alert_stats.flood) and the alerts on no row: the one state line over the case and its list (drawer).
  // null when there is nothing to say. Nothing is dropped: CRITICAL stays on its row, every alert stays in the history.
  function alertLineOf(d){
    const fl=d&&d.flood,lo=(d&&d.looseOpen)||[];
    if(!fl&&!lo.length)return null;
    const events=fl?fl.groups.reduce((n,g)=>n+g.events,0):0;
    return {button:fl?`Flood mode · ${events} alerts grouped · show`:`${lo.length} alert${lo.length===1?'':'s'} not on a row · show`,
      tone:lo.some(g=>g.tier==='action')?'action':'',
      flood:fl?{head:'Flood mode',text:` more than ${fl.threshold??'?'} alerts in ${fl.windowMinutes??'?'} min: ACTION grouped by type, CRITICAL unchanged, nothing dropped. `,
        groups:fl.groups.map(g=>({type:g.type,text:`${F.words(g.type).toLowerCase()} ×${g.events}${g.rows?` on ${g.rows} row${g.rows===1?'':'s'}`:''}`,firstKey:g.firstKey||null,
          title:g.firstKey?'Select the first row with this alert':'Not tied to a row: see Review → Alert history'}))}:null,
      loose:lo.length?{head:`${lo.length} alert${lo.length===1?'':'s'} not on a row:`,tags:lo.slice(0,4).map(looseTagOf),
        more:lo.length>4?` +${lo.length-4} more (Review → Alert history)`:'',canAck:lo.some(g=>g.tier==='action'),
        ackTitle:'Acknowledge the ACTION alerts not on a row (Shift+A); CRITICAL alerts one by one'}:null};
  }
  // R-101: which alerts the Desk showed, grouped (flood) or capped, for the alert history's marks (POST /alerts/history/marks)
  function displayMarks(d){
    const shown=[],collapsed=[],capped=[];
    for(const lane of (d&&d.lanes)||[]){
      if(lane.id==='decide'){capped.push(...(lane.cappedEvents||[]).map(String));lane.rows.filter(r=>r.kind==='idea'&&!r.capped&&r.src&&r.src.event_id).forEach(r=>shown.push(String(r.src.event_id)));}
    }
    for(const r of (d&&d.rows)||[])(r.alerts||[]).forEach(g=>{if(g.tier==='critical'||(g.tier==='action'&&!d.flood))shown.push(...g.ids.map(String));else if(g.tier==='action')collapsed.push(...g.ids.map(String));});
    return {shown,collapsed,capped};
  }
  // T-1348: the phone's two tabs: your trades, and every idea section (Ready to take, Watch only, Finished). T-2129: the
  // second tab says the lane words (was 'Ideas', the pre-T-2111 name).
  const PHONE_TABS=Object.freeze([['active','Trades'],['ideas','Ready / watch']]);
  const phoneTabOf=laneId=>(laneId==='active'?'active':'ideas');
  function phoneTabCounts(lanes){
    const n={active:0,ideas:0};
    (lanes||[]).forEach(l=>{n[phoneTabOf(l.id)]+=l.total||0;});
    return PHONE_TABS.map(([id,label])=>({id,label,count:n[id],text:`${label} ${n[id]}`}));
  }
  // T-1607: the Desk's keys, ONE map for both Desks (spec 9 + trader review; no key approves or rejects). deskKeyOf(key,
  // gPending) -> {id, ...} or null; the help sheet's lines are KEY_HELP. Ack / snooze targets: the selected row's first
  // unacknowledged CRITICAL or ACTION alert (snooze: ACTION only, never CRITICAL); Shift+A = every ACTION alert, never CRITICAL.
  const STEP_IDS=Object.freeze(['alert','idea','evidence','risk','decision','trade','outcome']);
  const KEY_HELP=Object.freeze([['j / ↓, k / ↑','next / previous row'],['Enter','into the case file'],['1 … 7',"bring that step's card into view (flash)"],['Esc','clear the flash · back to the list · close the chart or a popover'],
    ['a','acknowledge the selected row\'s alert'],['Shift+A','acknowledge all ACTION alerts (never CRITICAL)'],['s','snooze the selected ACTION alert 15 min (never CRITICAL)'],
    ['c','copy the Kite symbol'],['f','open the chart (reference only)'],['g then 1-4','jump to a section: 1 My trades, 2 Ready, 3 Not takeable now, 4 Done today'],['?','this sheet']]);
  const SNOOZE_KEY_MIN=15;
  const typingIn=t=>Boolean(t&&(/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName||'')||t.isContentEditable));
  function deskKeyOf(k,gPending){
    if(gPending&&/^[1-6]$/.test(k))return {id:'lane',n:Number(k)};
    if(/^[1-7]$/.test(k))return {id:'step',n:Number(k),step:STEP_IDS[Number(k)-1]};
    if(k==='j'||k==='ArrowDown')return {id:'move',dir:1};
    if(k==='k'||k==='ArrowUp')return {id:'move',dir:-1};
    if(k==='Enter')return {id:'enter'};
    if(k==='a')return {id:'ack'};
    if(k==='A')return {id:'ackAll'};
    if(k==='s')return {id:'snooze',minutes:SNOOZE_KEY_MIN};
    if(k==='c')return {id:'copy'};
    if(k==='f'||k==='F')return {id:'chart'};
    if(k==='g')return {id:'g'};
    if(k==='?')return {id:'help'};
    return null;
  }
  const ackTargetOf=(row,isAcked)=>(row&&row.alerts||[]).find(x=>!isAcked(x)&&(x.tier==='critical'||x.tier==='action'))||null;
  const snoozeTargetOf=(row,isAcked)=>(row&&row.alerts||[]).find(x=>!isAcked(x)&&x.tier==='action')||null;
  function ackAllTargets(d,isAcked){
    const out=[];
    ((d&&d.rows)||[]).forEach(r=>(r.alerts||[]).filter(g=>g.tier==='action'&&!isAcked(g)).forEach(g=>out.push({g,row:r})));
    ((d&&d.looseOpen)||[]).filter(g=>g.tier==='action'&&!isAcked(g)).forEach(g=>out.push({g,row:looseAckRow(g),loose:true}));
    return out;
  }
  /** The section (lane) of key g then n: numbered in display order (T-606). */
  const laneOfKey=(d,n)=>M.lanesInOrder(d,M.laneOrder())[n-1]||null;
  // T-937 / T-1607: the phone boot hold, both Desks. On a phone the Desk is drawn hidden under a loading mask until every
  // source it reads at load answered once (data or error), then shown in one frame at its settled geometry; wider screens
  // never hold ('off'); BOOT_HOLD_MAX_MS bounds a source that never answers ('timeout': shown as it is).
  const BOOT_HOLD_MAX_MS=8000;
  function bootPhase({phone,waiting,answered,timedOut}){
    if(!phone)return 'off';
    if((waiting||[]).every(n=>answered.has(n)))return 'ready';
    return timedOut?'timeout':'hold';
  }
  // owner 23 Oct ("cards are disappearing"): the line under an idea section when cards wait below the list's edge (both
  // Desks); '' when nothing waits below. BELOW_LANES = the sections that carry it.
  const BELOW_LANES=Object.freeze(['decide','watch','done']);
  const belowText=(shown,total,below)=>(below>0?`Showing ${shown} of ${total} · ${below} more below ↓`:'');
  // T-2507 (design 8.4.6): what changed since you last looked: a lane's rows that arrived after your last visit
  // (`since` = epoch ms, a per-viewer convenience); '' when none or no earlier visit is known
  function newSinceText(rows,since){
    if(!numeric(since))return '';
    const n=(rows||[]).filter(r=>numeric(r&&r.sortAt)&&r.sortAt>since).length;
    return n?`${n} new since ${F.istClock(new Date(since).toISOString())}`:'';
  }
  // T-1607: the Decide KPI drawer's pointer to the rows that left the Desk (both Desks)
  const DECIDE_NOTE="Picks and observed signals: open Watching on the Desk. Earlier days: Review › Today.";
  // T-1607: the Desk's own state lines over the case, urgent first, one line each with the full sentence as the title
  // (both Desks): Orchestrator down (rows stay the last known), positions unknown, option quotes unavailable, prices
  // stale, the quiet opening window. TEST data is testBanner; CRITICAL / URGENT are the web shell's Alert box.
  // ctx: {desk (buildDesk), monitor, monitorError, src (srcBundle), now}. -> [{key, tone: 'bad'|'warn'|'info', text, title}]
  function stateLines(ctx){
    const c=ctx||{},d=c.desk||{},mon=c.monitor||null,out=[];
    const down=monitorDownLine(mon,c.monitorError);
    if(down)out.push({key:'mon',tone:'bad',text:down.text,title:down.title});
    else if(d.trackerDown){const t=`Positions UNKNOWN since ${F.istClock(mon&&mon.as_of)}: Trade Tracker unavailable (${(mon&&mon.active_reason)||'no reason given'}).`;out.push({key:'tracker',tone:'warn',text:t,title:t});}
    const qf=mon&&mon.quote_feed;
    if(!c.monitorError&&qf&&qf.state==='UNAVAILABLE'){const t=`Option quotes unavailable: ${qf.detail}. Option ideas cannot pass the liquidity checks (shown NO QUOTE) until Kite answers again; nothing is approved or ordered.`;out.push({key:'quotes',tone:'bad',text:t,title:t});}
    const phase=(d.phase&&d.phase.id)||'unknown';
    const sf=c.src?M.stripFacts(c.src,c.now):null;
    const ageTxt=v=>(numeric(v)?F.ageLabel(v):'?');
    if(sf&&sf.anyStale&&['live','last','opening'].includes(phase))out.push({key:'stale',tone:'warn',text:`⏸ Prices STALE ${ageTxt(sf.kiteAge)} (limit ${ageTxt(sf.staleLimit)}) · stop/target alerts paused`,
      title:`Prices ${Math.round(sf.kiteAge)} s old (limit ${sf.staleLimit ?? '?'} s): stops and targets are not watched; stop/target alerts are paused until quotes are fresh.`});
    if(phase==='opening'){const t=`${d.phase.label}: new ideas are collected silently; CRITICAL on your trades still interrupts.`;out.push({key:'quiet',tone:'info',text:t,title:t});}
    return out;
  }
  // T-978 / T-1645: the night backtest run did not finish (laptop asleep / failed), so old results are never shown as
  // current: GET /desk/day-policy backtest_results {stale, covered_through, message}. null while they are current or unknown.
  // One wording for the React Desk's state line and the framed Desk's strip pill.
  // T-1645: the framed Desk's other two tools-line pills, one wording for both Desks. The alert load of the last window
  // (monitor alert_stats): green says nothing, amber / red name the load. The advisory entry count (user 8 Oct, D-006:
  // a plain fact, nothing blocked), shown only once it is reached. null when there is nothing to say.
  function alertLoadLine(monitor){
    const s=monitor&&monitor.alert_stats;
    if(!s||s.level==='green')return null;
    return {key:'load',tone:s.level==='amber'?'warn':'bad',text:`Alerts ${String(s.level).toUpperCase()} ${s.current_window}/${s.window_minutes}m`,
      title:`Alert load: ${s.current_window} alerts in the last ${s.window_minutes} minutes (${s.level}); flood mode groups ACTION alerts by type above ${s.flood_threshold ?? '?'}`};
  }
  function entriesLine(stripFacts){
    const e=stripFacts&&stripFacts.discipline&&stripFacts.discipline.entries;
    if(!e||!e.reached)return null;
    return {key:'entries',tone:'warn',text:e.text,title:e.title};
  }
  // T-2507: the losing-streak warning over the case (desk-day lossPatternBanner), advisory; it replaces the Losses in a row
  // KPI (a Trades fact). null when there is no warning.
  function lossLine(banner){
    if(!banner)return null;
    const text=`⚠ ${banner.head||'Loss check unknown'}: ${banner.text} · ${banner.advisory}`;
    return {key:'loss',tone:banner.state==='WARN'?'warn':'info',text,title:banner.tip};
  }
  return Object.freeze({ticketOf,factCards,wordCount,phraseCut,caseHead,kindLabel,WARN_RANK,levelsCardOf,CARD_ORDER,CARD_NAMES,
    chartSourceOf,chartLevelsOf,chartLevelList,chartStatus,CHART_TFS,chartDefaultTf,chartRequest,testBanner,monitorDownLine,capLineOf,looseTagOf,looseAckRow,alertLineOf,displayMarks,PHONE_TABS,phoneTabOf,phoneTabCounts,
    STEP_IDS,KEY_HELP,SNOOZE_KEY_MIN,typingIn,deskKeyOf,ackTargetOf,snoozeTargetOf,ackAllTargets,laneOfKey,BOOT_HOLD_MAX_MS,bootPhase,BELOW_LANES,belowText,newSinceText,DECIDE_NOTE,stateLines,lossLine,alertLoadLine,entriesLine});
});
