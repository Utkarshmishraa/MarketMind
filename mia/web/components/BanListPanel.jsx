'use client';
import {useState} from 'react';
import {loadFnoBanList} from '@/lib/api-client';
import {buildBanPayload,defaultBanDate,loadedMessage,parseBanListText} from '@/lib/ban-list';
import {useServedSchedule} from '@/hooks/query-core';
import styles from './WorkspaceOperations.module.css';

// T-216: manual F&O ban-list load. Shown open while batch health says the list is missing, collapsed otherwise.
// Nothing is stored in the browser; the Orchestrator route keeps its own cross-site guard and validation.
export default function BanListPanel({missing=false,onLoaded=()=>{},load=loadFnoBanList,today=null,open=false}){
  const schedule=useServedSchedule();   // the exchange days of the shell's config/context read (holidays, special sessions)
  const [text,setText]=useState(''),[dateEdit,setDateEdit]=useState(null),[noBans,setNoBans]=useState(false),[busy,setBusy]=useState(false),[result,setResult]=useState(null);
  const parsed=parseBanListText(text);
  const date=dateEdit??parsed.headerDate??(today?today():defaultBanDate(new Date(),schedule));
  async function submit(event){
    event.preventDefault();
    const built=buildBanPayload({text,date,noBans});
    if(!built.ok){setResult({ok:false,message:built.error});return;}
    setBusy(true);setResult(null);
    try{const response=await load(built.payload);setResult({ok:true,message:loadedMessage(response,built.payload.symbols.length)+(built.payload.symbols.length?'':' (no stocks in ban)')});setText('');setNoBans(false);onLoaded(response);}
    catch(error){setResult({ok:false,message:error?.message||'The ban list could not be loaded'});}
    finally{setBusy(false);}
  }
  // T-1141 root cause (phone CLS on /system): the panel opened itself when the nightly-job read said the list was missing,
  // ~200 px appearing after the page had drawn and pushing every card below it. It stays closed; the warning is in its title.
  // T-2492: `open` only where the trader asked for it (System › Health "Load ban list" opens it in the drawer).
  return <details open={open||undefined} data-missing={missing||undefined} style={{border:missing?"1px solid var(--crit, #ff8a80)":"1px solid var(--border)",borderRadius:10,padding:"8px 12px"}} aria-label="Load F&O ban list"><summary><strong>Load F&amp;O ban list</strong>{missing?<span style={{color:'var(--crit, #ff8a80)',fontWeight:600}}>{' · today\'s list is missing'}</span>:''}</summary>
    <form onSubmit={submit}>
      <p className={styles.empty}>Paste NSE's list ("Securities in Ban For Trade Date 06-OCT-2026:" then "1,SYMBOL" rows), one symbol per line, or comma-separated symbols. Replaces the list for the chosen date.</p>
      <label>Ban list<textarea aria-label="Ban list text" rows={5} value={text} onChange={e=>setText(e.target.value)} disabled={noBans} placeholder={'Securities in Ban For Trade Date 06-OCT-2026:\n1,SAIL'} style={{width:'100%'}}/></label>
      <div className={styles.toolbar}>
        <label>Trade date<input type="date" aria-label="Trade date" value={date} onChange={e=>setDateEdit(e.target.value)}/></label>
        <label><input type="checkbox" checked={noBans} onChange={e=>setNoBans(e.target.checked)}/> No stocks in ban</label>
        <button type="submit" disabled={busy}>{busy?'Loading…':'Load'}</button>
      </div>
      {!noBans&&text.trim()&&<small>{parsed.invalid.length?`Not valid: ${parsed.invalid.slice(0,5).join(', ')}`:`${parsed.symbols.length} symbol${parsed.symbols.length===1?'':'s'} recognised`}{parsed.headerDate&&dateEdit===null?` · date taken from the list header (${parsed.headerDate})`:''}</small>}
      {result&&<p role={result.ok?'status':'alert'} className={result.ok?styles.empty:styles.error}>{result.message}</p>}
    </form></details>;
}
