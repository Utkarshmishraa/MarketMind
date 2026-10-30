'use client';
// T-2492 follow-up (live check 30 Oct night: Jobs still had the old table): System › Jobs on the one-layout template.
//   KPI strip   did tonight's jobs run (done of all), what failed, warnings, when the next run is, when the chain ended
//   cards       Needs a look (only when something does: failures first, each with ONE what-to-do line) · After-close
//               jobs · Through the day · F&O ban list (the loader form, kept on Jobs)
//   row         state dot, the job in plain words, its state, last run; then duration and next run
//   drawer      a job's name: its full record (what it covers, the incident, last run, schedule, duration, the error,
//               the latest result, every recorded run, the source)
// Container only: the reads the old page made (hooks/useSystem useBatchHealth + useBatchOverview, polled every 30 s
// while the tab is visible) and the served session calendar -> ./jobs-model (every word, level and order) -> PageLayout.
// Read-only except the ban-list load; triggers no job rerun or broker request.
import {PageLayout, useDrawer} from '@/components/ui';
import {useBatchHealth, useBatchOverview} from '@/hooks/useSystem';
import {useServedSchedule} from '@/hooks/query-core';
import {plainText} from '@/lib/plain-words';
import BanListPanel from '@/components/BanListPanel';
import Dot from './Dot';
import {readableValue} from './setting-value';
import {durationOf, jobRows, jobsCardPlan, jobsKpis, nextChainRun, when} from './jobs-model';
import styles from './SystemScreens.module.css';

const POLL_MS = 30_000;
const SOURCE_FIELDS = /^(source|module|path|file)$/i;

function resultLines(value) {
  const shown = value && typeof value === 'object' && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value).filter(([key]) => !SOURCE_FIELDS.test(key))) : value;
  const formatted = readableValue(shown);
  return formatted.lines?.slice(0, 4) || (formatted.text ? [['Result', formatted.text]] : []);
}
function ValueLines({value, empty}) {
  const lines = resultLines(value);
  return lines.length ? <ul className={styles.valueLines}>{lines.map(([name, text], i) => <li key={`${name}-${i}`}><span>{name}</span><span>{text}</span></li>)}</ul>
    : <p className={styles.line}>{empty}</p>;
}

/** A job's full record (the drawer). */
export function JobRecord({row}) {
  const job = row.job;
  return <div className={styles.detail} data-testid="job-record" data-job={row.key}>
    {job.coverage ? <p className={styles.line}>{plainText(String(job.coverage))}</p> : null}
    {row.alert ? <p className={styles.warn}>{row.alert.summary}</p> : null}
    {row.todo ? <p className={styles.warn}>What to do: {row.todo}</p> : null}
    <dl className={styles.rows}>
      <div className={styles.row}><dt>State</dt><dd>{row.state}</dd></div>
      <div className={styles.row}><dt>Last run</dt><dd>{when(job.last_run_at)}</dd></div>
      <div className={styles.row}><dt>Duration</dt><dd>{durationOf(job) === '—' ? 'Not recorded' : durationOf(job)}</dd></div>
      <div className={styles.row}><dt>Schedule</dt><dd>{job.interval_seconds ? `Every ${Math.round(job.interval_seconds / 60) || 1} min` : row.kind === 'chain' ? 'After the close, in the chain' : 'Manual / not recorded'}</dd></div>
      <div className={styles.row}><dt>Next run</dt><dd>{row.nextRun}</dd></div>
    </dl>
    {job.error ? <p className={styles.warn} role="alert">{plainText(String(job.error))}</p> : null}
    <h3 className={styles.sub}>Latest result</h3>
    <ValueLines value={job.result} empty="No result details recorded." />
    <h3 className={styles.sub}>Recorded runs · {job.history?.length || 0}</h3>
    {job.history?.length ? <ul className={styles.causes}>{job.history.map((run, i) => <li key={`${run.at}-${i}`}>{when(run.at)} · {plainText(String(run.status || ''))}</li>)}</ul>
      : <p className={styles.line}>No run history is recorded for this job.</p>}
    <p className={styles.line}>Source: {job.source || 'not recorded'}</p>
  </div>;
}

/** One job: dot, name (opens its record), state, last run; then duration and next run; a failure's what to do. */
export function JobRow({row}) {
  const drawer = useDrawer();
  const open = () => drawer.open({id: `job:${row.key}`, title: row.name, size: 'wide', body: <JobRecord row={row} />});
  return <li className={styles.item} data-testid="job-row" data-job={row.key} data-level={row.level}>
    <span className={styles.itemHead}>
      <Dot level={row.level} />
      {row.job ? <button type="button" className={styles.jobName} onClick={open} title="Open the full record">{row.name}</button>
        : <span className={styles.jobName} data-plain="">{row.name}</span>}
      <b className={styles.itemState}>{row.state}</b>
      {row.job ? <span className={styles.itemMeta} title="Last run">{row.lastRun}</span> : null}
    </span>
    {row.job ? <span className={styles.jobTimes}>{row.duration !== '—' ? `took ${row.duration} · ` : ''}next: {row.nextRun}</span> : null}
    {row.sub ? <span className={styles.jobWhy}>{row.sub}</span> : null}
    {row.todo ? <span className={styles.todo} data-testid="job-todo"><span>What to do: {row.todo}</span>
      {row.action ? <a className="ui-btn" href={row.action.href}>{row.action.label}</a> : null}</span> : null}
  </li>;
}

const rowsBody = (plan) => (plan.rows.length ? <ul className={styles.items} data-card-rows={plan.id}>{plan.rows.map(r => <JobRow key={r.key} row={r} />)}</ul>
  : <p className="ui-state">{plan.empty}</p>);

export default function JobsView() {
  const overview = useBatchOverview({pollMs: POLL_MS});
  const health = useBatchHealth({pollMs: POLL_MS});
  const schedule = useServedSchedule();
  const ready = overview.status !== 'pending' && health.status !== 'pending';
  const hb = health.isError ? null : health.data ?? null;
  const ob = overview.isError ? null : overview.data ?? null;
  const next = nextChainRun(schedule, Date.now(), hb?.chain || null);
  const rows = ready ? jobRows({health: hb, overview: ob, next}) : [];
  const kpis = jobsKpis({health: hb, rows, next, ready, failed: {health: health.isError, overview: overview.isError}});
  const plans = ready ? jobsCardPlan(rows, {health: hb, overviewFailed: overview.isError, healthFailed: health.isError}) : [];
  const asOf = hb?.observed_at || ob?.observed_at || null;
  const cards = plans.map(p => (p.id === 'ban'
    ? {id: 'ban', title: p.title, urgency: p.missing ? 'act' : 'info', chip: p.missing ? <span className="ui-chip" data-tone="crit">MISSING</span> : null,
      body: <>
        <p className="ui-state">{p.missing ? 'Today’s list was not loaded by the nightly job: paste it below.' : 'Load or replace a day’s list by hand when the nightly job could not.'}</p>
        <BanListPanel missing={p.missing} onLoaded={() => health.refetch()} />
      </>}
    : {id: p.id, title: p.title, urgency: p.urgency, count: p.rows.length, state: p.state, reason: p.reason, footer: p.footer,
      ...(asOf ? {asOf, staleAfterS: 600} : {}), body: rowsBody(p)}));
  return <main className={styles.screen} data-page="system-jobs" data-system-view="jobs">
    <h1 className="ui-sr">System · Jobs</h1>
    <PageLayout label="System · Jobs" kpis={kpis} fill
      top={ready ? null : <p className="ui-state" role="status">Reading the job status…</p>} cards={cards} />
  </main>;
}
