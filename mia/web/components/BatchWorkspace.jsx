'use client';
import {useState} from 'react';
import Link from 'next/link';
import {useBatchHealth,useBatchOverview,useDailyDecisionReports} from '@/hooks/useSystem';
import {banListHint,batchAlertLines,schedulerJobCards} from '@/lib/batch-health';
import styles from './WorkspaceOperations.module.css';
import PageHeader from './ui/PageHeader';
import Popover from './ui/Popover';
import BanListPanel from './BanListPanel';
import {istStamp} from '@/lib/ist-format';
import {readableValue} from './system/setting-value';
import {plain,plainText} from '@/lib/plain-words';

// F7-14: unambiguous dates ("5 Oct 2026, 09:15 am"), not 5/10/2026 which reads as May 10 to half the readers.
// T-1451 (owner 23 Oct): epoch 0 / any date before 2001 is "no time recorded", never "1 Jan 1970"; a duration only counts with a run time
const recorded=value=>{const n=typeof value==='number'?(value<1e11?value*1000:value):Date.parse(value);return Number.isFinite(n)&&n>Date.UTC(2001,0,1)?n:null;};
const when=value=>recorded(value)===null?'Not recorded':(istStamp(recorded(value),true)||'Not recorded');   // FT-32: one IST stamp with the zone
const shortWhen=value=>recorded(value)===null?'—':(istStamp(recorded(value),false)||'—');
const durationOf=job=>typeof job.duration_ms==='number'&&recorded(job.last_run_at)!==null&&job.duration_ms>0?(job.duration_ms<1000?`${job.duration_ms} ms`:job.duration_ms<60000?`${(job.duration_ms/1000).toFixed(1)} s`:`${Math.round(job.duration_ms/60000)} min`):'—';
const nextRun=job=>{const last=recorded(job.last_run_at);if(String(job.id).startsWith('scheduler-'))return 'next session';return last!==null&&job.interval_seconds>0?shortWhen(last+job.interval_seconds*1000):'—';};
const BAD=/^(FAILED|TIMEOUT|ERROR|CRITICAL|INCIDENT)$/i,WARN=/^(WARNING|WARN|DEGRADED|STALE|PARTIAL|UNAVAILABLE|CONFIG_VERSION_MISMATCH)$/i;
const isAi=job=>/aiad|^ai[-_ ]|\bAI\b/i.test(`${job.owner||''} ${job.id||''}`);
const toneOf=state=>BAD.test(state)?'crit':WARN.test(state)?'act':/^(SUCCESS|OK|REPORTS_AVAILABLE|RUNNING)$/i.test(state)?'ok':'info';
const SOURCE_FIELDS = /^(source|module|path|file)$/i;
function resultLines(value) {
  const plain = value && typeof value === 'object' && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value).filter(([key]) => !SOURCE_FIELDS.test(key))) : value;
  const formatted = readableValue(plain);
  return formatted.lines?.slice(0, 4) || (formatted.text ? [['Result', formatted.text]] : []);
}
function ValueLines({value, empty}) {
  const lines = resultLines(value);
  return lines.length ? <ul className={styles.valueLines}>{lines.map(([name, text], index)=><li key={`${name}-${index}`}><strong>{name}:</strong> {text}</li>)}</ul> : <p>{empty}</p>;
}
// T-1227: the three reads through hooks/useSystem (React Query, polled every 30 s while the tab is visible; the batch
// health key is shared with the System overview). A failed read keeps the last answer and says so.
const POLL_MS=30_000;
const severityWord=severity=>severity==='INCIDENT'?'Urgent':severity==='WARNING'?'Warning':'Status';
export default function BatchWorkspace(){
  const overview=useBatchOverview({pollMs:POLL_MS}),daily=useDailyDecisionReports({pollMs:POLL_MS}),healthQuery=useBatchHealth({pollMs:POLL_MS});
  const [selected,setSelected]=useState(null);
  const queries=[overview,daily,healthQuery];
  const loaded=queries.every(q=>q.status!=='pending'),busy=queries.some(q=>q.isFetching);
  const data=overview.data??null,health=healthQuery.data??null,reportsLoaded=daily.data!==undefined;
  const reports=daily.data?.items||daily.data?.summaries||[];
  const errors=[overview.isError&&'MarketMind server job status unavailable',daily.isError&&'Orchestrator reports unavailable',healthQuery.isError&&'Orchestrator batch health unavailable (after-close job failures cannot be shown)'].filter(Boolean);
  // First reads may add incident cards and open the ban-list form. Do not paint a false empty board first.
  if(!loaded)return <main className={styles.page} aria-busy="true"><p className={styles.empty} role="status">Loading batch job status…</p></main>;
  const banHint=banListHint(health),alerts=batchAlertLines(health).filter(alert=>!(banHint&&alert.kind==='FO_BAN_LIST_NOT_LOADED'));
  const base=[...schedulerJobCards(health),...(data?.jobs||[]),{id:'daily-decisions',name:'Daily decision report',owner:'Orchestrator',status:errors.includes('Orchestrator reports unavailable')?'UNAVAILABLE':!reportsLoaded?'LOADING':reports.length?'REPORTS_AVAILABLE':'NO_RECORDED_REPORTS',history:reports.map(row=>({at:row.generated_at||row.date,status:'RECORDED',...row})),coverage:'Stored decision summaries. Counts are not win rate, net P&L or verified strategy accuracy.',source:'Orchestrator /batch/daily HTTP API',href:'/orchestrator'}];
  // ONE state per job, from the job's own status and the incident banner about it (they used to disagree: banner WARNING, list SUCCESS)
  const alertFor=item=>alerts.find(a=>item.id===`scheduler-${a.job}`||item.id===a.job||item.name===a.job||String(item.id).replace(/^scheduler-/,'')===a.job);
  const jobs=base.map(item=>{const al=alertFor(item);const stopped=isAi(item)&&/^UNAVAILABLE$/i.test(item.status||'');
    const state=stopped?'AI stopped':al?severityWord(al.severity):item.status;
    return {...item,alert:al||null,state,stateTone:stopped?'info':al?(al.severity==='INCIDENT'?'crit':'act'):toneOf(item.status||'')};});
  const worst=jobs.find(j=>j.stateTone==='crit')||jobs.find(j=>j.stateTone==='act');
  const job=jobs.find(item=>item.id===selected)||worst||jobs[0];   // opens on the first failed / warning job
  return <main className={styles.page}><PageHeader title="Batch jobs" purpose="Background data jobs that run after the close. Check the incidents first; healthy jobs need no action." meta={busy?'Refreshing…':`Observed ${when(data?.observed_at)} · read-only`} />{errors.length>0&&<p role="alert" className={styles.error}>{errors.join(' · ')}. Retained results may be old.</p>}
    {alerts.length>0&&<section aria-label="Batch incidents and warnings">{alerts.map((alert,index)=>{const target=jobs.find(item=>item.alert===alert)||jobs[0];return <p key={`${alert.kind}-${index}`} role={alert.severity==='INCIDENT'?'alert':undefined} className={alert.severity==='INCIDENT'?styles.error:styles.warning}><strong>{severityWord(alert.severity)}</strong> · <a href={`#job-${target?.id||''}`} style={{color:'inherit'}} onClick={()=>target&&setSelected(target.id)}>{alert.jobLabel}</a>{alert.summary.slice(alert.jobLabel.length)}</p>;})}{banHint&&<p role="alert" className={styles.error}>{banHint}</p>}</section>}
    <nav className={styles.jobTableWrap} aria-label="Batch jobs"><table className={styles.jobTable} data-testid="job-table"><thead><tr><th scope="col">Job</th><th scope="col">Status</th><th scope="col">Last run</th><th scope="col">Duration</th><th scope="col">Next run</th></tr></thead><tbody>
      {jobs.map(item=><tr key={item.id} data-state={item.stateTone} aria-current={job.id===item.id||undefined}><th scope="row"><button id={`job-${item.id}`} aria-pressed={job.id===item.id} className={styles.jobBtn} title={item.owner||undefined} onClick={()=>setSelected(item.id)}>{item.name}</button></th><td><span className={styles.ticketStatus} data-tone={item.stateTone} title={item.alert?item.alert.summary:plain(item.state).title}>{plainText(item.state)}</span></td><td>{shortWhen(item.last_run_at)}</td><td>{durationOf(item)}</td><td>{nextRun(item)}</td></tr>)}</tbody></table></nav>
    <section className={styles.jobDetail} aria-label="Selected job details"><div className={styles.header}><h2>{job.name}</h2><Link href={job.href}>Open workspace ↗</Link></div><p>{plainText(job.coverage)}</p>{job.alert&&<p role="status" className={job.alert.severity==='INCIDENT'?styles.error:styles.warning}>{severityWord(job.alert.severity)} · {job.alert.summary}</p>}<div className={styles.stats}><span>Last run<strong>{when(job.last_run_at)}</strong></span><span>Schedule<strong>{job.interval_seconds?`Every ${job.interval_seconds}s`:'Manual / not recorded'}</strong></span><span>Duration<strong>{durationOf(job)==='—'?'Not recorded':durationOf(job)}</strong></span></div>{job.error&&<p role="alert">{job.error}</p>}
      <details open><summary>Latest result</summary><ValueLines value={job.result} empty="No result details recorded." /></details>
      <h3>Recorded runs · {job.history?.length||0}</h3>{job.history?.length?<div className={styles.runList}>{job.history.map((run,index)=><details key={`${run.at}-${index}`}><summary>{when(run.at)} · {run.status}</summary><ValueLines value={run} empty="No run details recorded." /></details>)}</div>:<p className={styles.empty}>No run history is recorded for this job.</p>}
      <div className={styles.jobSource}><Popover label="Job source details" trigger="ⓘ" triggerClassName={styles.jobSourceBtn} panelClassName={styles.jobSourceText} align="end" width={360}>Source details: {job.source||'not recorded'}</Popover></div></section>
    <BanListPanel missing={Boolean(banHint)} onLoaded={()=>{healthQuery.refetch();}}/>
    <footer className={styles.footer}>No job reruns or broker requests are triggered by this page. Status refreshes every 30s.</footer></main>;
}
