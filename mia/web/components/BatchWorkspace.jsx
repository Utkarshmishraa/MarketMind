'use client';
import {useState} from 'react';
import Link from 'next/link';
import {useBatchHealth,useBatchOverview,useDailyDecisionReports} from '@/hooks/useSystem';
import {banListHint,batchAlertLines,schedulerJobCards} from '@/lib/batch-health';
import styles from './WorkspaceOperations.module.css';
import PageHeader from './ui/PageHeader';
import BanListPanel from './BanListPanel';
import {istStamp} from '@/lib/ist-format';
import {readableValue} from './system/setting-value';

// F7-14: unambiguous dates ("5 Oct 2026, 09:15 am"), not 5/10/2026 which reads as May 10 to half the readers.
const when=value=>istStamp(value,true)||'Not recorded';   // FT-32: one IST stamp with the zone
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
export default function BatchWorkspace(){
  const overview=useBatchOverview({pollMs:POLL_MS}),daily=useDailyDecisionReports({pollMs:POLL_MS}),healthQuery=useBatchHealth({pollMs:POLL_MS});
  const [selected,setSelected]=useState('news-ingestion');
  const queries=[overview,daily,healthQuery];
  const loaded=queries.every(q=>q.status!=='pending'),busy=queries.some(q=>q.isFetching);
  const data=overview.data??null,health=healthQuery.data??null,reportsLoaded=daily.data!==undefined;
  const reports=daily.data?.items||daily.data?.summaries||[];
  const errors=[overview.isError&&'MarketMind server job status unavailable',daily.isError&&'Orchestrator reports unavailable',healthQuery.isError&&'Orchestrator batch health unavailable (after-close job failures cannot be shown)'].filter(Boolean);
  // First reads may add incident cards and open the ban-list form. Do not paint a false empty board first.
  if(!loaded)return <main className={styles.page} aria-busy="true"><p className={styles.empty} role="status">Loading batch job status…</p></main>;
  const banHint=banListHint(health),alerts=batchAlertLines(health).filter(alert=>!(banHint&&alert.kind==='FO_BAN_LIST_NOT_LOADED'));
  const jobs=[...schedulerJobCards(health),...(data?.jobs||[]),{id:'daily-decisions',name:'Daily decision report',owner:'Orchestrator',status:errors.includes('Orchestrator reports unavailable')?'UNAVAILABLE':!reportsLoaded?'LOADING':reports.length?'REPORTS_AVAILABLE':'NO_RECORDED_REPORTS',history:reports.map(row=>({at:row.generated_at||row.date,status:'RECORDED',...row})),coverage:'Stored decision summaries. Counts are not win rate, net P&L or verified strategy accuracy.',source:'Orchestrator /batch/daily HTTP API',href:'/orchestrator'}];
  const job=jobs.find(item=>item.id===selected)||jobs[0];
  return <main className={styles.page}><PageHeader title="Batch jobs" purpose="Background data jobs that run after the close. Check the incidents first; healthy jobs need no action." meta={busy?'Refreshing…':`Observed ${when(data?.observed_at)} · read-only`} />{errors.length>0&&<p role="alert" className={styles.error}>{errors.join(' · ')}. Retained results may be old.</p>}
    {alerts.length>0&&<section aria-label="Batch incidents and warnings">{alerts.map((alert,index)=>{const target=jobs.find(item=>item.id===`scheduler-${alert.job}`||item.id===alert.job||item.name===alert.job)||jobs[0];return <p key={`${alert.kind}-${index}`} role={alert.severity==='INCIDENT'?'alert':undefined} className={alert.severity==='INCIDENT'?styles.error:styles.warning}><strong>{alert.severity}</strong> · <a href={`#job-${target?.id||''}`} style={{color:'inherit'}} onClick={()=>target&&setSelected(target.id)}>{alert.jobLabel}</a>{alert.summary.slice(alert.jobLabel.length)}</p>;})}{banHint&&<p role="alert" className={styles.error}>{banHint}</p>}</section>}
    <BanListPanel missing={Boolean(banHint)} onLoaded={()=>{healthQuery.refetch();}}/>
    <div className={styles.jobsLayout}><nav className={styles.jobList} aria-label="Batch jobs">{jobs.map(item=><button id={`job-${item.id}`} key={item.id} aria-pressed={job.id===item.id} className={styles.ticket} onClick={()=>setSelected(item.id)}><strong>{item.name}</strong><small>{item.owner}</small><span className={styles.ticketStatus}>{item.status}</span></button>)}</nav><section className={styles.jobDetail} aria-label="Selected job details"><div className={styles.header}><h2>{job.name}</h2><Link href={job.href}>Open workspace ↗</Link></div><p>{job.coverage}</p><div className={styles.stats}><span>Last run<strong>{when(job.last_run_at)}</strong></span><span>Schedule<strong>{job.interval_seconds?`Every ${job.interval_seconds}s`:'Manual / not recorded'}</strong></span><span>Duration<strong>{typeof job.duration_ms==='number'?`${job.duration_ms}ms`:'Not recorded'}</strong></span></div>{job.error&&<p role="alert">{job.error}</p>}
      <details open><summary>Latest result</summary><ValueLines value={job.result} empty="No result details recorded." /></details>
      <h3>Recorded runs · {job.history?.length||0}</h3>{job.history?.length?<div className={styles.runList}>{job.history.map((run,index)=><details key={`${run.at}-${index}`}><summary>{when(run.at)} · {run.status}</summary><ValueLines value={run} empty="No run details recorded." /></details>)}</div>:<p className={styles.empty}>No run history is recorded for this job.</p>}
      <details className={styles.jobSource}><summary aria-label="Job source details">ⓘ</summary><p>Source details: {job.source||'not recorded'}</p></details></section></div><footer className={styles.footer}>No job reruns or broker requests are triggered by this page. Status refreshes every 30s.</footer></main>;
}
