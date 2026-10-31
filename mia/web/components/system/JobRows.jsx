'use client';
// T-2492 / T-2507 (design 4: Jobs joined Services in System › Services and jobs): one job row and its full record.
//   row         state dot, the job in plain words, its state, last run; then duration and next run; a failure's what to do
//   drawer      a job's name: its full record (what it covers, the incident, last run, schedule, duration, the error, the
//               latest result, every recorded run, the source)
// Every word and level comes from ./jobs-model (jobRows); read-only, triggers no job rerun or broker request.
import {useDrawer} from '@/components/ui';
import {plainText} from '@/lib/plain-words';
import Dot from './Dot';
import {readableValue} from './setting-value';
import {durationOf, when} from './jobs-model';
import styles from './SystemScreens.module.css';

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

/** A job card's rows (or its empty line). */
export const jobRowsBody = (plan) => (plan.rows.length ? <ul className={styles.items} data-card-rows={plan.id}>{plan.rows.map(r => <JobRow key={r.key} row={r} />)}</ul>
  : <p className="ui-state">{plan.empty}</p>);
