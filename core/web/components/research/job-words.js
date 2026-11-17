// T-3801: the honest empty state of a Research tab in words: which after-close job fills it, what it said when it last
// ran, and when it runs next (the ideas service reads the jobs' state; nothing is computed here). Pure; words only.
import {dayWords, istClockLabel, isoDaysInWords} from '@/lib/ist-format.js';

const STATUS = {SUCCESS: 'finished', FAILED: 'failed', TIMEOUT: 'ran out of time', SKIPPED: 'skipped',
  DEFERRED: 'put off to later', RUNNING: 'running'};

/** "Mon 16 Nov, finished: <what it said>" or "Not run on this machine yet". */
export function lastRunWords(job) {
  if (!job?.last_session) return 'Not run on this machine yet';
  const when = job.last_finished_at ? `${dayWords(job.last_finished_at)} ${istClockLabel(job.last_finished_at)}`
    : `for the session of ${dayWords(job.last_session)}`;
  const status = STATUS[job.last_status] || 'state not known';
  // only a finished run's own plain line is shown; a failure's raw reason stays on the System page (never on this screen)
  const said = job.last_status === 'SUCCESS' && job.last_result ? `: ${isoDaysInWords(String(job.last_result))}`
    : job.last_status === 'SUCCESS' ? '' : ' (the System page has the details)';
  return `${when}, ${status}${said}`.replace(/\s+/g, ' ').trim();
}

/** "After the close of Tue 17 Nov, from 16:00 IST" or the general rule when the next start is not known. */
export function nextRunWords(job) {
  if (!job?.next_run_at) return 'After the next session’s close (the after-close jobs start about 30 minutes after it)';
  return `After the close of ${dayWords(job.next_run_at)}, from ${istClockLabel(job.next_run_at)}`;
}

/** Label / value rows of one job for an empty-state card. */
export function jobRows(job, does = '') {
  if (!job) return [];
  const name = job.name || 'After-close job';
  return [
    {key: `${job.job}-fills`, label: 'Filled by', value: does ? `${name}: ${does}` : name},
    {key: `${job.job}-last`, label: 'Last ran', value: lastRunWords(job)},
    {key: `${job.job}-next`, label: 'Runs next', value: nextRunWords(job)},
  ];
}
