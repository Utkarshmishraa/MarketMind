'use client';
import {useEffect,useState} from 'react';
import Link from 'next/link';
import {getBatchHealth,getBatchOverview,getDailyDecisionReports} from '@/lib/api-client';
import {banListHint,batchAlertLines,schedulerJobCards} from '@/lib/batch-health';
import styles from './WorkspaceOperations.module.css';
import PageHeader from './ui/PageHeader';
import BanListPanel from './BanListPanel';
import {istStamp} from '@/lib/ist-format';

// F7-14: unambiguous dates ("5 Oct 2026, 09:15 am"), not 5/10/2026 which reads as May 10 to half the readers.
const when=value=>istStamp(value,true)||'Not recorded';   // FT-32: one IST stamp with the zone
export default function BatchWorkspace(){
  const [loaded,setLoaded]=useState(false);
  const [data,setData]=useState(null),[reports,setReports]=useState([]),[errors,setErrors]=useState([]),[selected,setSelected]=useState('news-ingestion'),[busy,setBusy]=useState(false),[reportsLoaded,setReportsLoaded]=useState(false),[health,setHealth]=useState(null);
  useEffect(()=>{let active=true,loading=false;async function load(){if(loading||document.hidden)return;loading=true;setBusy(true);const results=await Promise.allSettled([getBatchOverview(),getDailyDecisionReports(),getBatchHealth()]);if(active){const failures=[];if(results[0].status==='fulfilled')setData(results[0].value);else failures.push('MarketMind server job status unavailable');if(results[1].status==='fulfilled'){setReports(results[1].value.items||results[1].value.summaries||[]);setReportsLoaded(true);}else failures.push('Orchestrator reports unavailable');if(results[2].status==='fulfilled')setHealth(results[2].value);else failures.push('Orchestrator batch health unavailable (after-close job failures cannot be shown)');setErrors(failures);setBusy(false);setLoaded(true);}loading=false;}load();const timer=setInterval(load,30000);
    // F7-13: a page opened in a background tab skips its first load; load as soon as it becomes visible.
    const onVisible=()=>{if(!document.hidden)load();};document.addEventListener('visibilitychange',onVisible);window.addEventListener('focus',onVisible);
    return()=>{active=false;clearInterval(timer);document.removeEventListener('visibilitychange',onVisible);window.removeEventListener('focus',onVisible);};},[]);
  // First reads may add incident cards and open the ban-list form. Do not paint a false empty board first.
  if(!loaded)return <main className={styles.page} aria-busy="true"><p className={styles.empty} role="status">Loading batch job status…</p></main>;
  const banHint=banListHint(health),alerts=batchAlertLines(health).filter(alert=>!(banHint&&alert.kind==='FO_BAN_LIST_NOT_LOADED'));
  const jobs=[...schedulerJobCards(health),...(data?.jobs||[]),{id:'daily-decisions',name:'Daily decision report',owner:'Orchestrator',status:errors.includes('Orchestrator reports unavailable')?'UNAVAILABLE':!reportsLoaded?'LOADING':reports.length?'REPORTS_AVAILABLE':'NO_RECORDED_REPORTS',history:reports.map(row=>({at:row.generated_at||row.date,status:'RECORDED',...row})),coverage:'Stored decision summaries. Counts are not win rate, net P&L or verified strategy accuracy.',source:'Orchestrator /batch/daily HTTP API',href:'/orchestrator'}];
  const job=jobs.find(item=>item.id===selected)||jobs[0];
  return <main className={styles.page}><PageHeader title="Batch jobs" purpose="Background data jobs that run after the close. Check the incidents first; healthy jobs need no action." meta={busy?'Refreshing…':`Observed ${when(data?.observed_at)} · read-only`} />{errors.length>0&&<p role="alert" className={styles.error}>{errors.join(' · ')}. Retained results may be old.</p>}
    {alerts.length>0&&<section aria-label="Batch incidents and warnings">{alerts.map((alert,index)=>{const target=jobs.find(item=>item.id===`scheduler-${alert.job}`||item.id===alert.job||item.name===alert.job)||jobs[0];return <p key={`${alert.kind}-${index}`} role={alert.severity==='INCIDENT'?'alert':undefined} className={alert.severity==='INCIDENT'?styles.error:styles.warning}><strong>{alert.severity}</strong> · <a href={`#job-${target?.id||''}`} style={{color:'inherit'}} onClick={()=>target&&setSelected(target.id)}>{alert.jobLabel}</a>{alert.summary.slice(alert.jobLabel.length)}</p>;})}{banHint&&<p role="alert" className={styles.error}>{banHint}</p>}</section>}
    <BanListPanel missing={Boolean(banHint)} onLoaded={()=>{getBatchHealth().then(setHealth).catch(()=>{});}}/>
    <div className={styles.jobsLayout}><nav className={styles.jobList} aria-label="Batch jobs">{jobs.map(item=><button id={`job-${item.id}`} key={item.id} aria-pressed={job.id===item.id} className={styles.ticket} onClick={()=>setSelected(item.id)}><strong>{item.name}</strong><small>{item.owner}</small><span className={styles.ticketStatus}>{item.status}</span></button>)}</nav><section className={styles.jobDetail} aria-label="Selected job details"><div className={styles.header}><h2>{job.name}</h2><Link href={job.href}>Open workspace ↗</Link></div><p>{job.coverage}</p><div className={styles.stats}><span>Last run<strong>{when(job.last_run_at)}</strong></span><span>Schedule<strong>{job.interval_seconds?`Every ${job.interval_seconds}s`:'Manual / not recorded'}</strong></span><span>Duration<strong>{typeof job.duration_ms==='number'?`${job.duration_ms}ms`:'Not recorded'}</strong></span></div>{job.error&&<p role="alert">{job.error}</p>}
      <details open><summary>Latest result</summary>{Object.keys(job.result||{}).length?<pre>{JSON.stringify(job.result,null,2)}</pre>:<p>No structured latest result recorded.</p>}</details>
      <h3>Recorded runs · {job.history?.length||0}</h3>{job.history?.length?<div className={styles.runList}>{job.history.map((run,index)=><details key={`${run.at}-${index}`}><summary>{when(run.at)} · {run.status}</summary><pre>{JSON.stringify(run,null,2)}</pre></details>)}</div>:<p className={styles.empty}>No run history available for this job. Worker liveness does not establish successful completion.</p>}
      <small>Source: {job.source}</small></section></div><footer className={styles.footer}>No job reruns or broker requests are triggered by this page. Status refreshes every 30s.</footer></main>;
}
