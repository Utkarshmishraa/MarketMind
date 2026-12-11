// The words for the nightly backtest and research run on Research › Strategies. Formatting only.
import {backtestStatus} from '@/lib/ui-core/backtest-status';
import {durationText} from '@/lib/ui-core/age.js';
import {istClock, istDateWeekday} from '@/lib/ist-format';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const PART_NAMES = {backtest: 'Nightly backtest', research: 'Research rules', register: 'Rules and live results',
  curves: 'Equity curves', my_strategies: 'My strategies'};

/** Tonight's run in one line: {word, tone, text, title}. The backtest's freshness is the one shared wording. */
export function runLine(run, now = Date.now()) {
  const bt = run?.backtest || {}, rr = run?.research || {};
  if (!run) return {word: 'Loading', tone: 'mute', text: '', title: ''};
  const status = backtestStatus(bt.state === 'UNAVAILABLE' && !bt.freshness ? null : bt.freshness, {now, olderRules: bt.state === 'OLDER_VERSION'});
  // UI spec RR8 (16 Nov: "Rebuilding" chip; "Backtest 16 Nov 06:07 · Research rules 13 Nov (116 wait for the next night)"):
  // "Results are being rebuilt (started 06:07) · rules last run Fri 13 Nov (116 run next night)"
  // T-4216 (live 19 Nov: "Results are being rebuilt" while no rebuild ran; a deploy no longer starts one): "being rebuilt"
  // only while the server says a rebuild runs; results built for older rules are said to be the previous build's
  const rebuilding = Boolean(bt.rebuilding) || (status.kind === 'rules' && Boolean(bt.freshness?.rules?.rebuild));
  const older = !rebuilding && status.kind === 'rules';
  const builtAt = `${istDateWeekday(bt.finished_at)} ${istClock(bt.finished_at)}`;
  const backtest = !bt.finished_at ? 'Backtest not run'
    : rebuilding ? `Results are being rebuilt (last built ${builtAt})`
      : older ? `Results are from the previous build, built ${builtAt}`
        : `Backtest ${builtAt}`;
  // T-3958 ('rules last run Tue 17 Nov' here, 'Last run Mon 16 Nov' on the Research rules card): one day for the run,
  // the session it covers (the card's); the time it was built only where the read names no session
  const ruleDay = rr.session ? istDateWeekday(`${rr.session}T12:00:00+05:30`) || rr.session : rr.built_at ? istDateWeekday(rr.built_at) : '';
  const research = rr.state === 'OK' ? `rules last run ${ruleDay || 'day not known'}` : 'research rules could not be read';
  const problems = [rr.failed ? `${rr.failed} failed` : '', rr.waiting ? `${rr.waiting} run next night` : ''].filter(Boolean).join(', ');
  const bad = status.kind === 'unavailable' || rr.state !== 'OK' || rr.failed;
  const word = bad ? 'Check' : status.kind === 'current' && !bt.rebuilding ? 'Done' : rebuilding ? 'Being rebuilt' : older ? 'Previous build' : 'Not current';
  return {word, tone: word === 'Done' ? 'ok' : 'act', text: [backtest, `${research}${problems ? ` (${problems})` : ''}`].join(' · '),
    title: [status.text, rr.state !== 'OK' ? rr.reason : ''].filter(Boolean).join('. ')};
}

const retryWords = p => (num(p.retry_in_s) === null ? '' : `; tried again in ${durationText(p.retry_in_s)}`);
const PART_WORDS = {
  UNAVAILABLE: p => `could not be read (${p.reason || 'no reason given'}${retryWords(p)})`,
  STALE: p => `last good build${num(p.age_s) === null ? '' : `, ${durationText(p.age_s)} old`}; the newer build failed (${p.reason || 'no reason given'}${retryWords(p)})`,
  RETRYING: p => `trying again now${num(p.age_s) === null ? '' : ` (showing the last good build, ${durationText(p.age_s)} old)`}`,
};

/** T-3545: every part that is not current, in plain words: [{key, label, state, text, reason}]. UNAVAILABLE "could not
 *  be read" with the reason and when it is tried again; STALE the last good build with its age; RETRYING "trying again". */
export function partNotes(parts) {
  return Object.entries(parts || {}).filter(([, p]) => p && PART_WORDS[p.state])
    .map(([key, p]) => ({key, label: PART_NAMES[key] || key, state: p.state, text: PART_WORDS[p.state](p), reason: p.reason || ''}));
}
