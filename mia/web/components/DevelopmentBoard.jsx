'use client';
import {useEffect,useMemo,useRef,useState} from 'react';
import {getDevelopmentBoard} from '@/lib/api-client';
import styles from './DevelopmentBoard.module.css';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import {istDateTime} from '@/lib/ist-format';

const columns=['TODO','IN PROGRESS','IN REVIEW','READY TO DEPLOY','BLOCKED','DONE','UNKNOWN'];
const labels={TODO:'To do','IN PROGRESS':'In progress','IN REVIEW':'In review','READY TO DEPLOY':'Ready to deploy',BLOCKED:'Blocked',DONE:'Reported done',UNKNOWN:'Unclassified'};
const PREVIEW_LIMIT = 2;
function savedTime(value){const date=value?new Date(value):null;return date&&Number.isFinite(date.getTime())?`${istDateTime(date,true)} IST`:'Unavailable';}
function stageOf(row){return columns.includes(row.state)?row.state:['RULE','SUPERSEDED'].includes(row.state)?row.state:'UNKNOWN';}
// T-467 (T-403 MF6): the repository, branch and freeze window named in the copied handoff (CLAUDE.md, deploy/ops.conf).
export const HANDOFF_WHERE = 'Work in C:\\DONOTDELETE\\MarketMind on branch product-review-2026-10 (pushed to develop and main).';
export const HANDOFF_FREEZE = '08:15-15:45';
// Owner 21 Oct 2026: the target architecture is the reference for every board and review meeting, one link away on this
// page. One copy of the images (public/architecture); the index and the owner's full specification are in
// docs/architecture/target-2026-10/ (README.md, MASTER-SPEC.md).
export const ARCHITECTURE = [
  ['Overview', '00-overview.webp'], ['1 System', '01-system-architecture.png'], ['2 Cache & data flow', '02-redis-cache-and-data-flow.png'],
  ['3 Desk vs Trades', '03-desk-vs-personal-trades.png'], ['4 Cloud vs laptop', '04-cloud-vs-laptop-deployment.png'],
  ['5 Strategy approval', '05-strategy-research-and-approval.png'],
];
export const ARCHITECTURE_DETAIL = [
  ['Platform detail', '10-detail-platform-data-research-aiad.png'], ['MIA detail', '11-detail-mia-trading-intelligence.png'],
  ['Cache detail', '12-detail-redis-hit-miss-invalidation.png'], ['Desk/Trades detail', '13-detail-desk-vs-trades-workflows.png'],
  ['Deployment detail', '14-detail-deployment-cloud-laptop.png'], ['Research detail', '15-detail-quant-research-pipeline.png'],
];

export default function DevelopmentBoard(){
  const [data,setData]=useState(null),[error,setError]=useState(''),[owner,setOwner]=useState('All'),[query,setQuery]=useState(''),[category,setCategory]=useState('Tasks'),[selected,setSelected]=useState(null),[copied,setCopied]=useState(false);
  const [stage,setStage]=useState('All'),[refreshing,setRefreshing]=useState(true),[fetchedAt,setFetchedAt]=useState('');
  const refresh=useRef(()=>{});
  useEffect(()=>{
    let active=true,busy=false;
    async function load(){
      if(busy||document.hidden)return;
      busy=true;if(active)setRefreshing(true);
      try{const result=await getDevelopmentBoard();if(active){setData(result);setError('');setFetchedAt(new Date().toISOString());}}
      catch{if(active)setError('Development board unavailable. It is local-only and may be disabled by MIA_DEVELOPMENT_BOARD_ENABLED.');}
      finally{busy=false;if(active)setRefreshing(false);}
    }
    refresh.current=load;
    const onVisible=()=>{if(!document.hidden)load();};
    load();const timer=setInterval(load,30000);
    document.addEventListener('visibilitychange',onVisible);window.addEventListener('focus',onVisible);
    return()=>{active=false;clearInterval(timer);document.removeEventListener('visibilitychange',onVisible);window.removeEventListener('focus',onVisible);};
  },[]);
  const rows=useMemo(()=>(data?.items||[]).filter(row=>(owner==='All'||(row.owner||'').includes(owner))&&(category==='All'||category==='Tasks'&&['TASK','REVIEW'].includes(row.category)||category==='Findings'&&row.category==='FINDING'||category==='Requirements'&&row.category==='REQUIREMENT')&&`${row.id} ${row.title} ${row.scope} ${row.reported_status}`.toLowerCase().includes(query.toLowerCase())),[data,owner,query,category]);
  const selectedRow=data?.items?.find(row=>row.id===selected);
  const counts=useMemo(()=>Object.fromEntries(columns.map(state=>[state,rows.filter(row=>stageOf(row)===state).length])),[rows]);
  const visibleColumns=columns.filter(state=>stage==='All'?state!=='UNKNOWN'||counts.UNKNOWN>0:state===stage);
  const referenceRows=rows.filter(row=>['RULE','SUPERSEDED'].includes(stageOf(row)));
  async function copyHandoff(){if(!selectedRow)return;const r=selectedRow;try{await navigator.clipboard.writeText(`${HANDOFF_WHERE} Read CLAUDE.md, docs/CODEX-ONBOARDING.md and docs/BOARD.md (status block, then your ticket row).\nTask ${r.id}: ${r.title}\nOwner: ${r.owner}; reviewer: ${r.reviewer}.\nScope/acceptance: ${r.scope}\nCurrent status: ${r.reported_status}\nTicket first: set it IN PROGRESS before editing; commit only your files (git commit -- paths); run the tests; never --no-verify; set IN REVIEW with the commit. No worktrees, no broker orders, no deploys ${HANDOFF_FREEZE} IST on trading days.`);setCopied(true);}catch{setCopied(false);}}
  return <main className={styles.page} data-development-board>
    <PageHeader title="Development board" purpose="Progress of the build tasks (read-only). Open items are listed first." meta={data?`${data.done_count}/${data.task_count} tasks/reviews reported done · read-only tracker`:error?'Unavailable':'Loading…'}
      actions={<IconButton icon="refresh" label={refreshing?'Refreshing…':'Refresh board'} busy={refreshing} onClick={()=>refresh.current()} />} />
    {error&&<p className={styles.error} role="alert">{error}{data&&' Showing the last fetched snapshot; current stages may have changed.'}</p>}
    <div className={styles.toolbar}><label>Owner <select value={owner} onChange={e=>setOwner(e.target.value)}>{['All','Codex','Claude','User'].map(item=><option key={item}>{item}</option>)}</select></label><label>Show <select value={category} onChange={e=>setCategory(e.target.value)}>{['Tasks','Findings','Requirements','All'].map(item=><option key={item}>{item}</option>)}</select></label><input aria-label="Search tasks" placeholder="Search task, blocker or requirement" value={query} onChange={e=>setQuery(e.target.value)}/></div>
    <nav className={styles.architecture} aria-label="Target architecture" data-testid="dev-architecture"><b title="Owner 21 Oct 2026: cross-check every ticket and review against these">Target architecture</b>
      {ARCHITECTURE.map(([label,file])=><a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}
      <details><summary>Detail views</summary>{ARCHITECTURE_DETAIL.map(([label,file])=><a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}</details></nav>
    <div className={styles.filterSummary}><span>{data?`${rows.length} matching ${category==='Tasks'?'tasks/reviews':'items'} · stage counts follow filters`:error?'No snapshot available':'Reading tracker…'}</span><span title={data?.completion_basis}>Review or deployment pending is not complete</span></div>
    <nav className={styles.stages} aria-label="Task stages"><button type="button" aria-pressed={stage==='All'} onClick={()=>setStage('All')}>All stages <b>{columns.reduce((total,key)=>total+counts[key],0)}</b></button>{columns.map(state=><button type="button" key={state} aria-pressed={stage===state} onClick={()=>setStage(state)}>{labels[state]} <b>{counts[state]}</b></button>)}</nav>
    <div className={styles.boardScroll} aria-busy={refreshing}>
      {data&&<><div className={styles.board}>{visibleColumns.map(state=>{
        const stageRows=rows.filter(row=>stageOf(row)===state), visibleRows=stageRows.slice(0,PREVIEW_LIMIT), hiddenRows=stageRows.slice(PREVIEW_LIMIT);
        const renderTicket=row=><button type="button" key={row.id} className={styles.ticket} onClick={()=>{setSelected(row.id);setCopied(false);}}><span className={styles.ticketMeta}>{row.id} · {row.priority}</span><strong>{row.title}</strong><small>{row.owner}</small><span className={styles.ticketStatus}>{row.reported_status}</span></button>;
        return <section key={state} className={styles.column} data-stage={state} aria-label={state}><h2>{labels[state]} <span>{counts[state]}</span></h2>{visibleRows.map(renderTicket)}{hiddenRows.length>0&&<details className={styles.moreTickets}><summary>Show {hiddenRows.length} more</summary>{hiddenRows.map(renderTicket)}</details>}{!counts[state]&&<p className={styles.empty}>No matching {category==='Tasks'?'tasks':'items'}</p>}</section>;
      })}</div>{referenceRows.length>0&&<details className={styles.references}><summary>Standing rules / superseded decisions · {referenceRows.length}</summary>{referenceRows.map(row=><button type="button" className={styles.reference} key={row.id} onClick={()=>{setSelected(row.id);setCopied(false);}}>{row.id} · {row.title} · {row.reported_status}</button>)}</details>}</>}
      {!data&&!refreshing&&<p className={styles.empty}>No tracker snapshot loaded. Refresh to retry.</p>}
    </div>
    <footer className={styles.footer}><span>Source: {data?.source||'docs/BOARD.md'} · Saved {savedTime(data?.updated_at)}</span><span role="status">{error&&data?'Retained snapshot · ':''}Last successful fetch {savedTime(fetchedAt)} · checks every 30s while visible</span></footer>
    {selectedRow&&<div className={styles.backdrop} onClick={()=>setSelected(null)}><section className={styles.dialog} role="dialog" aria-modal="true" aria-labelledby="task-title" onClick={e=>e.stopPropagation()} onKeyDown={e=>{if(e.key==='Escape')setSelected(null);}}><header className={styles.header}><h2 id="task-title">{selectedRow.id}</h2><button autoFocus onClick={()=>setSelected(null)} aria-label="Close task details" title="Close">×</button></header><h3>{selectedRow.title}</h3><dl><dt>Owner</dt><dd>{selectedRow.owner}</dd><dt>Reviewer</dt><dd>{selectedRow.reviewer}</dd><dt>Status / blocker</dt><dd>{selectedRow.reported_status}</dd><dt>Files, acceptance and dependencies</dt><dd>{selectedRow.scope||'See linked tracker section; scope must be claimed before implementation.'}</dd><dt>Section</dt><dd>{selectedRow.section}</dd></dl><button onClick={copyHandoff}>{copied?'Copied':'Copy agent handoff'}</button></section></div>}
  </main>;
}
