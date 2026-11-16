'use client';
// one job row and its full record.
// row         glance row (components/ui/GlanceRows): state dot, the job in plain words, its state; a failure's
//               link (Kite and accounts) beside it
//   drawer      the row: its full record (what it covers, the incident, what to do, last run, schedule, duration, next
//               run, the error, the latest result, every recorded run, the source)
// Every word and level comes from ./jobs-model (jobRows); read-only, triggers no job rerun or broker request.
import GlanceRows from '@/components/ui/GlanceRows';
import {plainText} from '@/lib/plain-words';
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
  </div>;
}

/** A row that is not a recorded job (an alert that names no listed job, the missing ban list): its sentence and what to do. */
function NoticeRecord({row}) {
  return <div className={styles.detail} data-testid="job-record" data-job={row.key}>
    {row.sub ? <p className={styles.line}>{row.sub}</p> : null}
    {row.todo ? <p className={styles.warn}>What to do: {row.todo}</p> : null}
  </div>;
}

/** one job as a glance row (dot, name, state); the row opens its full record; a failure's link beside it. */
export const jobGlance = row => ({key: row.key, testId: 'job-row', level: row.level, label: row.name, value: row.state, title: row.name,
  sentence: [row.sub, row.todo ? `What to do: ${row.todo}` : null].filter(Boolean).join(' ') || undefined,
  detail: row.job ? <JobRecord row={row} /> : <NoticeRecord row={row} />,
  action: row.action ? <a className="ui-btn" href={row.action.href}>{row.action.label}</a> : null});

/** A job card's glance rows (or its empty line); the after-close card ends with when the chain ended.
 *  UI refinement S1: the after-close card's face is its count line, its failures, the extra rows and when it ended;
 *  every job (plain names) is in the "All N jobs" fold-out. */
export function jobRowsBody(plan) {
  const ended = plan.ended ? [{key: 'chain-ended', label: 'Chain ended', value: plan.ended.at, sentence: plan.ended.text, title: 'After-close chain'}] : [];
  if (plan.id === 'chain' && plan.summary) {
    const face = [{key: 'chain-count', label: 'Tonight', value: plan.summary.text, level: plan.summary.level, title: 'After-close jobs'},
      ...(plan.failures || []).map(jobGlance), ...(plan.extraRows || []), ...ended];
    return <>
      <GlanceRows scope="jobs-chain" label={plan.title} rows={face} testId="jobs-rows-chain" />
      {plan.rows.length ? <details className={styles.group} data-testid="jobs-chain-all">
        <summary>All {plan.summary.total} jobs <span>{plan.summary.done} done</span></summary>
        <GlanceRows scope="jobs-chain-all" label={`${plan.title}: every job`} rows={plan.rows.map(jobGlance)} testId="jobs-rows-chain-all" />
      </details> : null}
    </>;
  }
  const rows = [...plan.rows.map(jobGlance), ...(plan.extraRows || []), ...ended];
  return rows.length ? <GlanceRows scope={`jobs-${plan.id}`} label={plan.title} rows={rows} testId={`jobs-rows-${plan.id}`} />
    : <p className="ui-state">{plan.empty}</p>;
}
