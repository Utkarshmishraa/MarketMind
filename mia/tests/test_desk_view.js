const {test}=require('node:test');
const assert=require('node:assert/strict');
const V=require('../orchestrator/dashboard/desk-view.js');
const NOW=Date.parse('2026-10-16T11:30:00+05:30');
const item={event_at:new Date(NOW-300000).toISOString(),payload:{symbol:'NIFTY',price:100,contract:{tradingsymbol:'SIMULATED_CE',option_type:'CE',lot_size:65,expiry:'2026-10-27'},detail:{stop:80,targets:[130,150],reasons:['SIMULATED rule basis']}},liquidity:{ask:101.5,as_of:new Date(NOW-17000).toISOString()}};
const src={monitor:{config:{quote_stale_seconds:120}},session:{mode:'LIVE'}};
const row={key:'q:25100',kind:'idea',name:'SIMULATED NIFTY CE',src:item,idea:null,chip:{text:'DECIDE'},flags:[],test:true};
test('age formats switch units without wall-clock input',()=>{
 assert.equal(V.fmtAge(75),'1 min');assert.equal(V.fmtAge(90),'2 min');assert.equal(V.fmtAge(2800),'47 min');assert.equal(V.fmtAge(5520),'1 h 32 min');assert.equal(V.fmtAge(null),'UNKNOWN');
});
test('money and percent follow the Desk formatting contract',()=>{
 assert.equal(V.fmtRupees(1432.9),'₹1,433');assert.equal(V.fmtRupees(285000),'₹2,85,000');assert.equal(V.fmtRupees(62.7),'₹62.70');assert.equal(V.fmtRupees(-1300,true),'−₹1,300');assert.equal(V.fmtRupees(1950,true),'+₹1,950');assert.equal(V.fmtPct(.5),'0.5%');assert.equal(V.fmtPct(1.5,true),'+1.5%');assert.equal(V.fmtRupees(null),'UNKNOWN');
});
test('idea ticket preserves model levels, direction, horizon and rule basis',()=>{
 const t=V.ticketOf(row,[],src,NOW);
 assert.equal(t.entry.value,'100.00');assert.equal(t.stop.value,'80.00');assert.equal(t.stop.sub,'−₹1,300/lot');assert.deepEqual(t.targets.map(t=>t.value),['130.00','150.00']);assert.equal(t.targets[0].sub,'+₹1,950/lot');assert.equal(t.instrument,row.name);assert.match(t.direction,/▲ BUY CE/);assert.match(t.horizon,/OPTION/);assert.equal(t.status,'DECIDE');assert.equal(t.age,'');assert.match(t.ageTitle,/^Quote of /);   /* T-1445: a fresh card has no age chip, the exact time is the tooltip */assert.match(t.basis.text,/SIMULATED rule basis/);assert.equal(t.test,true);
 // T-886 step 8: the model's carry horizon reads as the short ticket chip; the full model text is its tooltip
 assert.equal(t.horizon,'OPTION · may carry');assert.match(t.horizonTip,/^OPTION/);assert.equal(t.glyph,'▲');
});
test('a cut value keeps an ellipsis and stays within the word limit',()=>{
 const cards=V.factCards([{n:4,id:'risk',title:'Risk',lines:[{k:'Worst case',v:'one two three four five six seven eight nine ten eleven twelve thirteen fourteen'}],notes:[]}]);
 assert.match(cards[0].rows[0].value,/ …$/);assert.ok(V.wordCount(cards[0].rows[0].value)<=12);assert.match(cards[0].rows[0].tip,/fourteen$/);
});
// T-1311 follow-up (replaces T-902's "broker GTT target first"): the ticket and the Levels card read MIA's levels from
// level_sources.mia; the GTT stop / target are "your GTT", never SL or T1. Old code: T1 12.00 (the GTT target).
test('T-1311: a position ticket takes SL and T1 from MIA levels and shows your GTT apart',()=>{
 const p={kind:'position',name:'SIMULATED gtt',chip:{text:'HOLD'},src:{side:'BUY',quantity:65,lot_size:65,avg_price:10,current_stop:8.4,targets:[11.5,12.5],ltp:11,
  level_sources:{mia:{source:'MIA_RULE',stop:8.4,initial_stop:8.0,targets:[11.5,12.5]},yours:{source:'BROKER_GTT',gtt_stop:8,gtt_target:12,own_stop:null}},
  broker_gtt:{status:'AVAILABLE',triggers:[{label:'STOP_TRIGGER',trigger:8,price:7.9,quantity:65,covers_position:true},{label:'TARGET_TRIGGER',trigger:12,price:11.9,quantity:65,covers_position:true}]}}};
 const t=V.ticketOf(p,[],src,NOW);
 assert.equal(t.stop.value,'8.40');assert.deepEqual(t.ladder.targets,[11.5,12.5]);assert.equal(t.targets[0].value,'11.50');
 assert.deepEqual(t.allTargets.map(x=>x.value),['11.50','12.50']);
 assert.equal(t.yours.label,'Your GTT');assert.equal(t.yours.text,'SL 8.00 / T 12.00');
 // no MIA levels: NO STOP and no target, even with a GTT on the broker
 const none=V.ticketOf({...p,src:{...p.src,current_stop:null,targets:[],level_sources:{mia:{source:'MIA_RULE',stop:null,targets:[]},yours:p.src.level_sources.yours}}},[],src,NOW);
 assert.equal(none.stop.value,'NO STOP');assert.deepEqual(none.targets,[]);assert.equal(none.yours.text,'SL 8.00 / T 12.00');
});
test('position ticket uses current stop, source quote age and no open P&L',()=>{
 const p={kind:'position',name:'SIMULATED position',chip:{text:'STOP REACHED'},product:'NRML',src:{side:'BUY',quantity:65,lot_size:65,avg_price:100,current_stop:90,targets:[130],ltp:89.5,quote_stale:true,quote_age_seconds:2800,pnl:-682.5}};
 const t=V.ticketOf(p,[],src,NOW);assert.equal(t.entry.value,'100.00');assert.equal(t.stop.value,'90.00');assert.equal(t.now.value,'89.50');assert.match(t.direction,/BUY 65 \(1 lot\)/);assert.match(t.age,/⏸ STALE · 47 min/);assert.doesNotMatch(t.age,/\d+ s/);assert.equal(t.ageState,'stale');assert.equal(t.basis.text,'Your trade');assert.doesNotMatch(JSON.stringify(t),/pnl|682|profit/i);
 assert.match(V.ticketOf(p,[],{...src,session:{mode:'CLOSED'}},NOW).age,/CLOSED/);
 // T-1327: priced from the stream's last trade (no trade since): never STALE / alerts paused by its age alone
 const last=V.ticketOf({...p,src:{...p.src,quote_stale:false,price_source:'KITE_WS_TICK_LAST',price_label:'last trade 10:44:00 · Kite stream (no trade since)'},priceWord:'last trade 10:44:00 · Kite stream (no trade since)'},[],src,NOW);
 assert.notEqual(last.ageState,'stale');assert.doesNotMatch(last.age,/STALE|paused/);assert.match(last.now.sub,/last trade/);
 // code review 23 Oct #1: the Tracker says stale (dead feed / sync too old): the last trade IS stale (old code: never)
 const dead=V.ticketOf({...p,src:{...p.src,quote_stale:true,price_source:'KITE_WS_TICK_LAST',price_label:'last trade 10:44:00 · Kite stream (no trade since)'},priceWord:'last trade 10:44:00 · Kite stream (no trade since)'},[],src,NOW);
 assert.equal(dead.ageState,'stale');assert.match(dead.age,/STALE · 47 min/);
});
test('waiting and watch tickets preserve their own known levels and unknowns',()=>{
 const waiting={kind:'waiting',name:'SIMULATED waiting',chip:{text:'WAITING'},src:{idea:{entry:90,stop:70,targets:[110],contract:item.payload.contract},liquidity:item.liquidity}};
 const t=V.ticketOf(waiting,[],src,NOW);assert.equal(t.entry.value,'90.00');assert.equal(t.stop.value,'70.00');assert.equal(t.targets[0].value,'110.00');assert.equal(t.status,'WAITING');
 const pick={kind:'pick',name:'SIMULATED pick',src:{side:'BUY',trigger:{level:101,kind:'HIGH_20D'},levels:{stop:95,targets:[110]},ltp:100},chip:{text:'WATCH'}};
 const w=V.ticketOf(pick,[],src,NOW);assert.equal(w.entry.value,'101.00');assert.equal(w.stop.value,'95.00');assert.equal(w.targets[0].value,'110.00');assert.equal(w.status,'INFORMATION ONLY');assert.equal(w.ageState,'unknown');
 const unknown=V.ticketOf({...pick,src:{}},[],src,NOW);assert.equal(unknown.entry.value,'UNKNOWN');assert.equal(unknown.stop.value,'none set');
});
test('fact cards retain every source label, compact values and full safe tooltips',()=>{
 const lines=[{k:'1 lot',v:'risk to stop ₹1,300 + charges ₹62.7 + slippage ₹70.2 = ₹1,432.9'},{k:'Spread',v:'1.00 = ₹65/lot (2.5% of the 1-lot risk) · 0.50% (limit ≤ 2.5%)'},{k:'Quality checks',v:'PASS · 1 of 2 evaluated · edge NONE SHOWN'}];
 const cards=V.factCards([{n:4,id:'risk',title:'Risk and size',lines,notes:['SIMULATED source'],actions:[]}]);
 assert.deepEqual(cards[0].rows.map(r=>r.key),lines.map(l=>l.k));assert.equal(cards[0].rows[0].label,'Loss at stop');assert.equal(cards[0].rows[0].value,'₹1,433 all-in');assert.equal(cards[0].rows[0].tip,lines[0].v);assert.match(cards[0].rows[1].value,/0.5%/);assert.ok(cards[0].rows.every(r=>V.wordCount(r.value)<=12));
});
test('a model loading line reads loading… and keeps its sentence as the tooltip',()=>{
 const cards=V.factCards([{n:3,id:'evidence',title:'Evidence',lines:[{k:'Backtest',v:"loading this card's evidence…"}],notes:[]}]);
 assert.equal(cards[0].rows[0].value,'loading…');assert.match(cards[0].rows[0].tip,/evidence/);
});
test('NA cards omitted; loading/error states do not expose old personal-limit prose',()=>{
 const cards=V.factCards([{n:3,id:'evidence',title:'Evidence',na:true,lines:[]},{n:4,id:'risk',title:'Risk',lines:[{k:'Loading',v:"Loading this card sizing, daily budget and card facts"}],notes:['1R and risk percent']}]);
 assert.equal(cards.length,1);assert.equal(cards[0].rows[0].value,'loading…');assert.doesNotMatch(JSON.stringify(cards),/\b1R\b|daily budget|risk percent/i);
});
// T-1048: a personal trade's N/A Idea step that offers "Track with this plan" keeps its card (the button lives there)
test('an NA step with an action keeps its card; an NA step without one is still omitted',()=>{
 const cards=V.factCards([{n:2,id:'idea',title:'Idea',na:true,lines:[],notes:['Personal trade; no MIA idea linked'],actions:[{id:'adopt',label:'Track with this plan'}]},{n:3,id:'evidence',title:'Evidence',na:true,lines:[],actions:[]}]);
 assert.deepEqual(cards.map(c=>c.id),['idea']);assert.equal(cards[0].actionable,true);
});
// T-891 (b): with the ticket, the Idea card keeps only what the ticket lacks; levels it shows large move to its levels row
test('the Idea card drops the levels the ticket shows and keeps side, entry mechanics and horizon',()=>{
 const t=V.ticketOf(row,[],src,NOW);
 const lines=[{k:'Side',v:'BUY CE · bullish'},{k:'Entry condition',v:'only if the premium trades above 100.00 (stop-limit: trigger 100.00, limit a little above)'},{k:'SL',v:'SL 80.00 (−20.00 = −₹1,300/lot)'},{k:'T1',v:'T1 130.00 (+30.00 = +₹1,950/lot)'},{k:'T2',v:'T2 150.00 (+50.00 = +₹3,250/lot)'},{k:'Horizon',v:'OPTION (may be carried; see the overnight risk)'}];
 const [card]=V.factCards([{n:2,id:'idea',title:'Idea',lines,notes:[]}],t);
 assert.deepEqual(card.rows.map(r=>r.key),['Side','Entry condition','Horizon']);assert.deepEqual(card.inTicket,['SL','T1','T2']);
 assert.doesNotMatch(card.rows.map(r=>r.value).join(' '),/100\.00|80\.00|130\.00|150\.00/);
 // T-1512: one phrase list in sentence case, never a '·' dump (the model's text stays the tooltip)
 assert.equal(card.rows[1].value,'Stop-limit, limit a little above');assert.match(card.rows[1].tip,/trades above 100\.00/);
 assert.equal(card.rows[2].value,'OPTION, may carry');assert.match(card.rows[2].tip,/overnight risk/);
 // a level the ticket does NOT show (an approved stop that differs from the current one) stays on the card
 const other=V.factCards([{n:2,id:'idea',title:'Idea',lines:[{k:'SL',v:'SL 75.00 (−25.00)'}],notes:[]}],t)[0];assert.deepEqual(other.rows.map(r=>r.key),['SL']);
 // without a ticket (phone, unit callers) nothing is dropped
 assert.equal(V.factCards([{n:2,id:'idea',title:'Idea',lines,notes:[]}])[0].rows.length,lines.length);
});
// T-891 (c): a fact line (label + value) is at most 12 words; long model text becomes a short value, never a mid-phrase cut
test('long model lines become short label + value lines with the full text as the tooltip',()=>{
 const lines=[{k:'Volume / OI',v:'480 lots (limit ≥ 50 lots) · OI 5,200 lots (limit ≥ 500 lots)'},{k:'At current stop',v:'−₹650 if the stop 90.00 fills (from entry 100.00, gross: charges not included)'},
  {k:'Open risk',v:'Open risk at the stops ₹1,724.28 (your tracked trades)'},{k:'Time',v:'plan exit 12:30 (60 min) · F&O close 15:40 · DTE 14 (calendar)'},{k:'Lots that fit',v:'Lots that fit: UNAVAILABLE (no server sizing for this row: Kite cash and charges unknown)'},
  {k:'Premium now',v:'now 101.50 (+1.5%) · 3 s (ask) · chase limit 10%'},{k:'Historical expectancy',v:'one two three four five six seven eight nine ten eleven twelve thirteen'}];
 const rows=V.factCards([{n:3,id:'evidence',title:'Evidence',lines,notes:[]}])[0].rows;
 const by=Object.fromEntries(rows.map(r=>[r.key,r]));
 assert.equal(by['Volume / OI'].value,'480 / 5,200 lots (≥ 50 / 500)');assert.equal(by['At current stop'].value,'−₹650 gross');assert.equal(by['Open risk'].value,'₹1,724 at the stops');
 // T-1512: sentences and sentence-case status words instead of '·' dumps and capitals
 assert.equal(by.Time.value,'Plan exit 12:30, F&O close 15:40, DTE 14');assert.equal(by['Lots that fit'].value,'Not available');assert.equal(by['Premium now'].value,'Now 101.50, 1.5% above the entry; chase limit 10%');
 for(const r of rows){assert.ok(V.wordCount(r.label)+V.wordCount(r.value)<=12,`${r.label} | ${r.value}`);assert.equal(r.tip,lines.find(l=>l.k===r.key).v);}
 assert.ok(rows.filter(r=>r.value!==r.tip).every(r=>r.more),'a shortened value is flagged so the view marks it (tooltip)');
});
test('the tour names the ticket and the fact cards, never boxes or a day budget (T-891 e)',()=>{
 const T=require('../orchestrator/dashboard/desk-tour.js');const text=T.STEPS.map(s=>s.text).join(' ');
 assert.doesNotMatch(text,/\bbox(es)?\b|day budget|daily budget/i);assert.match(text,/ticket/);assert.match(text,/fact cards/);
});
const fs=require('node:fs'),vm=require('node:vm');
test('browser dual export uses the existing MIA_FMT global',()=>{
 const window={MIA_DESK_MODEL:require('../orchestrator/dashboard/desk-model.js'),MIA_FMT:require('../orchestrator/dashboard/desk-format.js')};
 vm.runInNewContext(fs.readFileSync(require.resolve('../orchestrator/dashboard/desk-view.js'),'utf8'),{window});
 assert.equal(window.MIA_DESK_VIEW.ticketOf(row,[],src,NOW).entry.value,'100.00');
});
// T-1288: an APPROACHING option ticket shows the display quote as NOW with its age, the underlying trigger instead of
// "ENTRY ≥ UNKNOWN" and "not set yet" instead of "none set". Old code: NOW UNKNOWN, "UNKNOWN · quote time missing".
test('T-1288: APPROACHING option ticket reads the display quote and names the trigger',()=>{
 const appr={event_id:'P',event_at:new Date(NOW-180000).toISOString(),payload:{symbol:'SIMJUB',event_type:'APPROACHING',price:1012.4,contract:{tradingsymbol:'SIMJUB26NOV400PE',underlying:'SIMJUB',option_type:'PE',lot_size:1250,expiry:'2026-11-24'},detail:{level:1010,spot:1012.4,distance_atr:0.12}},
  quote_display:{display_only:true,state:'LIVE',bid:15.5,ltp:16,as_of:new Date(NOW-12000).toISOString(),age_s:12,reason:null}};
 const r={key:'q:P',kind:'idea',name:'SIMULATED SIMJUB PE',src:appr,idea:null,chip:{text:'APPROACHING'},flags:[],test:true};
 const t=V.ticketOf(r,[],src,NOW);
 assert.equal(t.now.value,'16.00');assert.equal(t.age,'');assert.match(t.ageTitle,/^Quote of /);assert.equal(t.ageState,'fresh');assert.match(t.now.sub,/LTP · live/);
 assert.equal(t.entry.label,'TRIGGER');assert.match(t.entry.value,/1,?010\.00/);assert.match(t.entry.sub,/SIMJUB below · entry not set yet/);
 assert.equal(t.stop.value,'not set yet');assert.equal(t.stop.sub,'set with the entry');assert.equal(t.ladder.entry,null);
 const old=V.ticketOf({...r,src:{...appr,quote_display:{...appr.quote_display,state:'STALE',as_of:new Date(NOW-300000).toISOString(),reason:'the quote is 300s old (limit 60s)'}}},[],src,NOW);
 assert.equal(old.ageState,'stale');assert.match(old.age,/STALE/);
 const none=V.ticketOf({...r,src:{...appr,quote_display:{display_only:true,state:'UNAVAILABLE',reason:'the live quote is being fetched in the background'}}},[],src,NOW);
 assert.equal(none.now.value,'UNKNOWN');assert.match(none.age,/no quote · the live quote is being fetched/);
});
// T-1512 (owner 23 Oct 22:20: "data in the card details seems like a dump"): the live Evidence / Risk / Outcome / My trade
// lines read as sentences with codes in words, numbers grouped and status words in sentence case; a card's face is its
// 2-4 headline facts and the other lines wait under headings. Old code: the raw '·' dumps with STAGED_BREAKDOWN,
// enforce_negative, UNPROVEN, MODELLED, UNAVAILABLE and T1 BEFORE STOP, every line on the card face.
test('T-1512: the owner-reported dumps read as sentences, and the card face is 2-4 facts with the rest grouped',()=>{
 const P=require('../web/lib/ui-core/plain-words.js');
 const lines=[{k:'Quality checks',v:'PASS · 1 of 2 evaluated · 1 UNAVAILABLE (INCOMPLETE) · edge NONE SHOWN'},
  {k:'Backtest',v:'family STAGED_BREAKDOWN PE · n 29279 · T1 55% · −₹355/lot · no symbol trades · UNPROVEN · LOSES MONEY in this backtest',tone:'crit'},
  {k:'Backtest gate',v:'HOLD · STAGED_BREAKDOWN is UNPROVEN · mode enforce_negative'},{k:'Quote',v:'OK · bid 101.00 / ask 101.50 · as of 11:29'},
  {k:'Premium now',v:'no live quote · chase limit not in this payload'},{k:'Rule basis',v:'rules fitted to 15 alerts of an external app'},
  {k:'Measured',v:'no edge shown (65.0% vs 60.4%, 8 held-out sessions, MODELLED)'},{k:'India VIX',v:'UNAVAILABLE: not read'}];
 const headline=[{k:'Checks',v:'PASS 1/2 (1 UNAVAILABLE)'},{k:'Backtest',v:'STAGED_BREAKDOWN PE · n 29279 · T1 55% · −₹355/lot · UNPROVEN',tone:'crit'},{k:'Measured',v:'no edge shown (65.0% vs 60.4%, 8 held-out sessions, MODELLED)'}];
 const [card]=V.factCards([{n:3,id:'evidence',title:'Evidence',lines,headline,notes:[]}]);
 const by=Object.fromEntries(card.rows.map(r=>[r.key,r.value]));
 assert.equal(by['Quality checks'],'Passed: 1 of 2 checks ran, 1 could not run');
 // a fact row stays within 12 words with its label (T-891 c): the tail after the last '; ' goes to the tooltip
 assert.equal(by.Backtest,'Staged breakdown PE: 29,279 trades, T1 first 55%, −₹355 per lot');
 assert.equal(by['Backtest gate'],'Held back: staged breakdown is not proven');
 assert.ok(card.rows.every(r=>V.wordCount(r.label)+V.wordCount(r.value)<=12),JSON.stringify(card.rows.map(r=>r.value)));
 assert.equal(by.Quote,'OK: bid 101.00, ask 101.50 at 11:29');assert.equal(by['Premium now'],'No live quote; chase limit not sent');
 assert.equal(by['Rule basis'],'Rules fitted to 15 alerts of an external app');
 assert.equal(by.Measured,'No edge: 65.0% vs 60.4% by chance, 8 held-out sessions (modelled)');
 assert.equal(by['India VIX'],'Not available: not read');
 const text=JSON.stringify(card.rows.map(r=>[r.label,r.value]));
 assert.deepEqual(P.internalTokens(text),[]);assert.doesNotMatch(text,/·|\*\*|\bUNPROVEN|UNAVAILABLE|MODELLED|HOLD\b/);
 // the face: the model's three headline facts; the rest under headings; a line the face shows word for word is not
 // repeated, a longer line the face summarises (Quality checks) stays in the details
 assert.deepEqual(card.face.map(r=>r.label),['Checks','Backtest','Measured']);assert.equal(card.face[1].tone,'crit');
 assert.deepEqual(card.groups.map(g=>g.title),['Checks','Price and liquidity','Backtest and study','Context']);
 assert.deepEqual(card.groups.flatMap(g=>g.rows.map(r=>r.key)).sort(),['Backtest gate','India VIX','Premium now','Quality checks','Quote','Rule basis']);
 // My trade, Outcome and Risk lines
 const [t]=V.factCards([{n:6,id:'trade',title:'My trade',lines:[{k:'Fills',v:'BUY 65 (1 lot × 65) @ 100.00 · 10:00'},{k:'Outcome',v:'T1 BEFORE STOP'},{k:'Worst case',v:'UNAVAILABLE (no server sizing)'}],notes:[]}]);
 assert.deepEqual(t.rows.map(r=>r.value),['Bought 65 (1 lot) at 100.00, 10:00','Target 1 before the stop','Not available: no server sizing']);
 assert.equal(t.rows[0].tone,'calm');
});
// T-1512 + T-1120: the server's sizing facts line is one whole fact row per fact (never cut at 12 words)
test('T-1512: the sizing facts line becomes whole fact rows, the first keeping its key and the line as tooltip',()=>{
 const LINE='1 lot costs ₹6,500 (premium ₹100.00 × lot size 65) · loss at stop ₹1,300 per lot · your Kite cash ₹2,85,000 covers 43 lots · charges per lot ₹62.70 · worst case per lot ₹6,512';
 const [card]=V.factCards([{n:4,id:'risk',title:'Risk and size',lines:[{k:'Sizing facts',v:LINE,tone:''},{k:'Open risk',v:'Open risk at the stops ₹1,724.28 (your tracked trades)'}],notes:[]}]);
 const sz=card.rows.filter(r=>/^Sizing facts/.test(r.key));
 assert.deepEqual(sz.map(r=>`${r.label} | ${r.value}`),['Cost of 1 lot | ₹6,500 (premium ₹100.00 × lot size 65)','Loss at stop | ₹1,300 per lot','Kite cash | ₹2,85,000 covers 43 lots','Charges per lot | ₹62.70','Worst case per lot | ₹6,512']);
 assert.equal(sz[0].key,'Sizing facts');assert.ok(sz.every(r=>r.tip===LINE));
 const unk=V.factCards([{n:4,id:'risk',title:'Risk',lines:[{k:'Sizing facts',v:'unknown: the server sent no sizing facts (its Kite cash read failed)',tone:'act'}],notes:[]}])[0].rows[0];
 assert.equal(unk.key,'Sizing facts');assert.equal(unk.tone,'act');assert.match(unk.value,/^Unknown: the server sent no sizing facts/);
});
// Closed-market fix, 23 Oct night (live 23 Oct night: after the close the idea header said "NOW UNKNOWN · distance to entry unknown (no live
// price)"): the server now sends item.quote_display state MARKET_CLOSED with the last premium and its time; the header
// says "last premium ₹X at HH:MM (market closed) · N% to entry", even before the open (desk phase not CLOSED yet), and
// never STALE. Old code: the closed block was read as a live ask, so the header said "N% to entry" and the card STALE.
test('closed market: a closed-market display quote names the last premium, its time and the distance to entry',()=>{
 const held={event_id:'H',status:'HELD_BACKTEST',event_at:new Date(NOW-86400000).toISOString(),payload:{symbol:'SIMCLS',event_type:'ACTIVATED',price:40,contract:{tradingsymbol:'SIMCLS26NOV500PE',underlying:'SIMCLS',option_type:'PE',lot_size:500,expiry:'2026-11-24'},detail:{stop:34,targets:[46]}},
  quote_display:{display_only:true,state:'MARKET_CLOSED',bid:37.8,ask:38.2,ltp:38,as_of:'2026-10-15T15:29:40+05:30',age_s:72020,reason:'market closed: last premium of 15 Oct 15:29 IST',last_premium:38,vs_entry_pct:-5}};
 const r={key:'q:H',kind:'idea',name:'SIMULATED SIMCLS PE',src:held,idea:null,chip:{text:'HELD'},flags:[],test:true};
 const preOpen={monitor:{config:{quote_stale_seconds:120}},session:{mode:'PRE_OPEN'}};
 const t=V.ticketOf(r,[],preOpen,NOW);
 assert.equal(t.act.dist.text,'last premium ₹38.00 at 15 Oct 15:29 (market closed) · 5.0% to entry');
 assert.equal(t.now.value,'38.00');assert.equal(t.now.sub,t.act.dist.text);assert.notEqual(t.ageState,'stale');assert.doesNotMatch(t.age,/STALE/);
 const none=V.ticketOf({...r,src:{...held,quote_display:{display_only:true,state:'MARKET_CLOSED',ltp:null,reason:'market closed: no stored quote for this contract (nothing is fetched while closed)'}}},[],preOpen,NOW);
 assert.match(none.act.dist.text,/^market closed · no stored quote for this contract/);assert.doesNotMatch(none.act.dist.text,/no live price/);
});
// T-1561 (gate d37fdbf2, desk-case-order-ui): after the close the Evidence "Premium now" row read "Last premium ₹104 at
// 15:29, 4.0% above entry": the 12-word fit dropped "(market closed)", the key fact, and compact() rounded the premium
// to whole rupees. It keeps both; the chase limit goes to the tooltip when the row is full.
test('T-1561: the closed-market Premium now row keeps its paise and "(market closed)"',()=>{
 const [card]=V.factCards([{n:3,id:'evidence',title:'Evidence',notes:[],
  lines:[{k:'Premium now',v:'last premium ₹104.35 at 15:29 (market closed) · 4.0% above entry · chase limit 10%'}]}]);
 const row=card.rows.find(r=>r.key==='Premium now');
 assert.equal(row.value,'Last premium ₹104.35 at 15:29 (market closed), 4.0% above entry');
 assert.match(row.tip,/chase limit 10%/);
 const [bare]=V.factCards([{n:3,id:'evidence',title:'Evidence',notes:[],lines:[{k:'Premium now',v:'last premium ₹1,204.50 at 22 Oct 15:29 (market closed) · chase limit 10%'}]}]);
 assert.match(bare.rows[0].value,/^Last premium ₹1,204\.50 at 22 Oct 15:29 \(market closed\)/);
});

// T-1645 (T-978): the backtest-results line, one wording for both Desks; null while the results are current or unknown
test('backtestLine: stale results name their date and reason; unavailable says so; current or unknown is no line',()=>{
 const stale=V.backtestLine({backtest_results:{stale:true,covered_through:'2026-10-15',message:'SIMULATED reason'}});
 assert.deepEqual(stale,{key:'backtest',tone:'warn',text:'⚠ Backtest results from 15 Oct · not current',title:'SIMULATED reason'});
 assert.equal(V.backtestLine({backtest_results:{stale:true,covered_through:null}}).text,'⚠ Backtest results unavailable');
 assert.equal(V.backtestLine({backtest_results:{stale:false,covered_through:'2026-10-16'}}),null);
 assert.equal(V.backtestLine(null),null);
});
// T-1645: the framed Desk's alert-load and entries pills as the React Desk's lines (one wording)
test('alertLoadLine: green or unknown says nothing; amber warns, red is bad, with the window and the flood threshold',()=>{
 assert.equal(V.alertLoadLine(null),null);
 assert.equal(V.alertLoadLine({alert_stats:{level:'green',current_window:1,window_minutes:10}}),null);
 assert.deepEqual(V.alertLoadLine({alert_stats:{level:'amber',current_window:7,window_minutes:10,flood_threshold:12}}),{key:'load',tone:'warn',text:'Alerts AMBER 7/10m',
  title:'Alert load: 7 alerts in the last 10 minutes (amber); flood mode groups ACTION alerts by type above 12'});
 assert.equal(V.alertLoadLine({alert_stats:{level:'red',current_window:15,window_minutes:10}}).tone,'bad');
});
test('entriesLine: only once the advisory entry count is reached',()=>{
 assert.equal(V.entriesLine({discipline:{entries:{reached:false,text:'2 of 3 entries',title:'t'}}}),null);
 assert.deepEqual(V.entriesLine({discipline:{entries:{reached:true,text:'3 of 3 entries (advisory)',title:'SIMULATED basis'}}}),{key:'entries',tone:'warn',text:'3 of 3 entries (advisory)',title:'SIMULATED basis'});
 assert.equal(V.entriesLine(null),null);
});