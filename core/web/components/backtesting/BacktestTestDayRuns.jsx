'use client';
// T-1923: the recorded-day runner and its reports live on Backtest, not Desk Review.
// T-2491 (owner 30 Oct night: the project layout, compact controls): Research › Test a day as cards on the one layout:
//   Run a recorded day   the label (TEST / HISTORICAL REPLAY, SIMULATED), the change-freeze window, the day picker and
//                        Run this day (or why it cannot run now)
//   Runs                 one row per run: state chip, day, what it found; a finished run opens in Ideas
// The run model is the Desk's shared one (desk-review testDayView); nothing here approves, sizes or places a trade.
// T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): these cards are part of Research › Test (./TestTab),
// beside Test a setup; days read as "Thu 12 Nov" (the one IST formatter), the server's sentences in plain words.
import Loading from '@/components/ui/Loading';
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {useTestMode} from '@/hooks/useTestMode';
import {getJson} from '@/lib/get-json';
import {REVIEW, deskApi} from '@/lib/desk-shared';
import GlanceRows from '@/components/ui/GlanceRows';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {istDateWeekday} from '@/lib/ist-format';
import {plainText} from '@/lib/plain-words';
import {optionLaneModel} from './option-lane';
import {PACKAGE_LABEL, packageModel} from './package-block';
import own from './BacktestScreens.module.css';

const STATE_LEVEL = {DONE: 'info', FAILED: 'watch', REFUSED: 'watch', NOT_RUN: 'info'};
/** Owner, 7 Nov 2026 ("long list occupying full height and keeping other spaces empty"): the days a card shows before
 *  "more" (the rest open in place and in the drawer), as News does. The page keeps its one scroll area (T-2170). */
export const DAYS_IN_CARD = 8;

// T-3578 (14 Nov app review: "finished" alone read as a complete day): a finished replay says how complete its evidence
// was, from the report's own gap split (core/backtest/sandbox/report.py gap_summary: ASKED_TOO_EARLY, NEVER_STREAMED,
// TICK_SIZE_MISSING, REAL_LOSS). Pure: every count is the server's; a run without the split says "Not stated".
const count = v => (typeof v === 'number' && Number.isFinite(v) ? v : 0);

/** {state: complete|partial|unknown, word, early, stream, tick, lost, sentence} of one run's summary (null summary: unknown). */
export function evidenceCoverage(summary) {
  const split = summary?.data_gaps?.split;
  if (!split || typeof split !== 'object') {
    return {state: 'unknown', word: 'Not stated', sentence: "Evidence coverage: not stated (this run's report has no gap counts)."};
  }
  const early = count(split.ASKED_TOO_EARLY), stream = count(split.NEVER_STREAMED), tick = count(split.TICK_SIZE_MISSING), lost = count(split.REAL_LOSS);
  const complete = early + stream + tick + lost === 0;
  const lostWords = lost ? `, ${lost} real data lost` : '';
  return {state: complete ? 'complete' : 'partial', word: complete ? 'Complete' : 'Partial', early, stream, tick, lost,
    sentence: `Evidence coverage: ${complete ? 'complete' : 'partial'}. ${early} asked before the first bar or quote, ${stream} never on the stream, `
      + `${tick} tick sizes missing${lostWords}.`};
}

const COVERAGE_TONE = {complete: 'ok', partial: 'act', unknown: 'mute'};
export const DAY_COLUMNS = Object.freeze(['Day', 'Run', 'Coverage', '']);

/** T-3636 (owner 15 Nov 2026: 'Evidence coverage / Early · no stream · no tick' under every day): one table row per day,
 *  one coverage chip on a finished day (its counts in the chip's tooltip, the coverage words said once in the card's help). */
function DayRow({row, summary, runDay = null}) {
  const word = row.state === 'DONE' ? 'finished' : String(row.state || 'unknown').replace('_', ' ').toLowerCase();
  const c = row.state === 'DONE' ? evidenceCoverage(summary) : null;
  return <tr data-testid="test-day-row" data-state={row.state} data-level={STATE_LEVEL[row.state]}>
    <th scope="row" data-label={DAY_COLUMNS[0]}>{istDateWeekday(row.session) || row.session}</th>
    <td data-label={DAY_COLUMNS[1]} title={plainText(row.text)}>{word.charAt(0).toUpperCase() + word.slice(1)}</td>
    <td data-label={DAY_COLUMNS[2]}>{c ? <Chip tone={COVERAGE_TONE[c.state]} data-testid="test-day-coverage" data-coverage={c.state} title={c.sentence}>{c.word}</Chip> : '—'}</td>
    <td data-label={DAY_COLUMNS[3]}>{row.canShow ? <a className="ui-btn" href={`/ideas?testRun=${encodeURIComponent(row.id)}`}>Show in Ideas</a> : null}
      {runDay?.can(row.session) ? <button type="button" className="ui-btn" data-testid="test-day-run" data-session={row.session}
        disabled={runDay.busy} title={runDay.title || undefined} onClick={() => runDay.run(row.session)}>▶ Run</button> : null}</td>
  </tr>;
}

function DayTable({rows, summaries, testId, runDay = null}) {
  return <div className={own.tableWrap}><table className={`${own.table} ${own.stackTable}`} data-testid={testId}>
    <thead><tr>{DAY_COLUMNS.map(c => <th key={c || 'open'} scope="col">{c}</th>)}</tr></thead>
    <tbody>{rows.map(r => <DayRow key={r.id} row={r} summary={summaries[r.id]} runDay={runDay} />)}</tbody>
  </table></div>;
}

/** run id -> its summary, from GET /test-day/runs (its `runs` and `daily` rows). */
export function summariesOf(body) {
  const out = {};
  for (const r of [...(Array.isArray(body?.runs) ? body.runs : []), ...(Array.isArray(body?.daily) ? body.daily : [])]) {
    if (r?.run_id && r.summary) out[r.run_id] = r.summary;
  }
  return out;
}

export const TEST_DAY_LIVE = 'Test a day is not available while the market is open';

/** The one sentence of a failed Test a day read or run: a reason that already names Test a day is said as it is, any other
 *  reason follows the lead-in once. */
export const testDayLine = words => (/^Test a day\b/i.test(words) ? words : REVIEW.TEST_DAY_TEXT.unavailable(words));

/** T-3955 (live 17 Nov 2026 in session: 'Test a day unavailable: Test a day unavailable: MARKET_SESSION_LIVE. TEST data
 *  is off...'): why the read of past runs failed, in the server's own sentence, said once: its repeated lead-in and its
 *  reason code are dropped (the code is never on screen). */
export function runsReadWords(error) {
  const raw = String(error?.message || '').trim();
  // T-3955 reopened (live 19 Nov 2026: 'Test a day unavailable: Test a day unavailable: MARKET_SESSION_LIVE ...' in the Run a
  // recorded day card): the service refuses Test a day while the market session is live; that is one plain sentence
  if (/\bMARKET_SESSION_LIVE\b/.test(raw)) return TEST_DAY_LIVE;
  const said = raw.replace(/^(?:Test a day unavailable:\s*)+/i, '').replace(/^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+[.:]?\s*/, '').trim();
  return said || 'the service did not answer';
}

/** The Recorded days card: a compact table, one row per day with one coverage chip, the first days on its face, the others
 *  under "more". `summaries`: run id -> its summary (summariesOf). */
/** UI spec RT7 (16 Nov: a select of days that repeated the Recorded days list): `runDay` = {can(session), run(session),
 *  busy, title}: each runnable day's row carries its own Run button. */
/** T-3955: `readError` = the failed read of past runs: the card then says the runs could not be read and why, never
 *  "No day tested yet" (an empty-history claim the page cannot make from a refused read). */
/** T-4313 (4): 'Finished' beside 'Partial' on every day read as a contradiction; once under the table, in words: the run is done,
 *  its evidence had gaps (the counts are in each chip's tooltip). Only when a finished day is partial. */
export const PARTIAL_LEGEND = 'Finished means the replay ran to the end. Partial means some of the recorded data it asked for was missing (asked before the first bar, never streamed, or without a tick size); hover a Partial chip for the counts.';
const anyPartial = (rows, summaries) => rows.some(r => r.state === 'DONE' && evidenceCoverage(summaries[r.id]).state === 'partial');

export function recordedDaysCard(shown, provenance, summaries = {}, runDay = null, readError = null) {
  const base = {id: 'test-day-runs', title: 'Recorded days', urgency: 'info', provenance,
    help: 'One row per recorded trading day: whether its replay ran and how complete its evidence was (Complete, Partial, Not stated; '
      + 'a chip\'s tooltip counts what was asked too early, never on the stream or missing a tick size); a finished day opens in Ideas.'};
  if (readError && !shown.length) return {...base, state: 'na', reason: `Could not read past runs: ${runsReadWords(readError)}`};
  return {...base, count: shown.length,
    body: shown.length ? <>
      <DayTable rows={shown.slice(0, DAYS_IN_CARD)} summaries={summaries} testId="test-day-runs" runDay={runDay} />
      {anyPartial(shown, summaries) ? <p className="ui-small" data-testid="test-day-partial-legend">{PARTIAL_LEGEND}</p> : null}</>
      : <p className={own.line} title={REVIEW.TEST_DAY_TEXT.none}>No day tested yet: each trading day is replayed by itself after the close and shows here.</p>,
    full: shown.length > DAYS_IN_CARD ? <DayTable rows={shown.slice(DAYS_IN_CARD)} summaries={summaries} testId="test-day-runs-more" runDay={runDay} /> : undefined};
}

const ABOUT = 'Each trading day runs by itself after the close, and the button runs any recorded day: the real idea lanes in the jobs container (temporary stores, no Kite, no orders).';

/** T-3273: the options alert lane block of the newest finished run's report (its own read, the report of one run). */
export function optionLaneCard(q, run, provenance) {
  const base = {id: 'option-lane', title: run ? `Options alert lane, ${istDateWeekday(run.label) || run.label}` : 'Options alert lane', urgency: 'info', provenance,
    help: 'The newest finished replay: what the recorded tape should have triggered in the options alert lane, what the lane decided and how fast.'};
  if (!run) return {...base, body: <p className={own.line}>No finished run yet: the first replayed day after the close shows its options lane check here.</p>};
  if (q.error) return {...base, state: 'na', reason: `Could not be read: ${q.error.message || 'network'}`};
  if (!q.data) return {...base, body: <Loading label="Loading…" lines={1} />};
  const v = optionLaneModel(q.data.option_lane);
  if (v.state === 'none') return {...base, state: 'na', reason: 'Could not be read: this run has no options lane block'};
  return {...base, chip: <span title={v.resultTitle} data-testid="option-lane-verdict"><Chip tone={v.tone}>{v.result}</Chip></span>, body: <section data-testid="test-day-option-lane">
    {v.rows.length ? <GlanceRows scope="option-lane" label="Options alert lane" rows={v.rows} /> : null}
    {v.fails.map(f => <p key={f} className={own.line} data-testid="option-lane-fail">{plainText(f)}</p>)}
  </section>};
}

/** T-3553: the multi-leg package block of the newest finished run's report (the same report read as the options lane).
 *  UI spec RT1 (16 Nov: "Not available: Could not be read: this run has no package block"): a run whose report has no
 *  package block (one from before packages were replayed) draws no card at all (null). */
export function packagesCard(q, run, provenance) {
  const base = {id: 'test-day-packages', title: 'Multi-leg packages', urgency: 'info', provenance, chip: <Chip tone="dec">{PACKAGE_LABEL}</Chip>,
    help: "The newest finished replay: that day's Strategy ideas and held strategies entered and exited on the recorded order books, net after costs. Simulated, never an order."};
  if (!run) return {...base, body: <p className={own.line}>No finished run yet.</p>};
  if (q.error) return {...base, state: 'na', reason: `Could not be read: ${q.error.message || 'network'}`};
  if (!q.data) return {...base, body: <Loading label="Loading…" lines={1} />};
  const v = packageModel(q.data.packages);
  if (v.state === 'none') return null;
  if (v.state === 'na') return {...base, state: 'na', reason: `Could not be read: ${plainText(v.reason)}`};
  if (v.state === 'empty') return {...base, body: <p className={own.line}>No Strategy idea or held strategy that day.</p>};
  return {...base, body: <section data-testid="test-day-packages"><GlanceRows scope="test-day-packages" label="Multi-leg packages" rows={v.rows} /></section>};
}

/** The Test a day cards (run a recorded day, the recorded days, the options lane of the newest run), for ./TestTab. */
export function useTestDayCards() {
  const {status} = useTestMode();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const runs = useQuery({queryKey: ['backtest-test-day-runs'], retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/test-day/runs`),
    refetchInterval: query => ((query.state.data?.runs || []).some(run => run.state === 'QUEUED' || run.state === 'RUNNING') ? 15000 : false)});
  const view = REVIEW.testDayView(runs.data ?? null, status ?? null, false);
  const done = [...view.dayRows, ...view.rows].find(r => r.state === 'DONE') || null;
  const lane = useQuery({queryKey: ['backtest-test-day-report', done?.id], enabled: Boolean(done?.id), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/test-day/runs/${encodeURIComponent(done.id)}/report`)});
  const shown = view.dayRows.length ? view.dayRows : view.rows;
  const facts = Object.fromEntries((view.blocks.find(b => b.t === 'kv')?.rows || []).map(r => [r.k, r.v]));
  const run = async day => {
    if (busy || view.run.disabled || !day) return;
    setBusy(true); setMessage('');
    try {
      const response = await fetch(`${deskApi()}/test-day/runs`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session: day})});
      let data = {}; try { data = await response.json(); } catch { /* empty */ }
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
      setMessage(REVIEW.TEST_DAY_TEXT.queued);
      runs.refetch();
    } catch (error) { setMessage(REVIEW.TEST_DAY_TEXT.failed(runsReadWords(error))); }   // the reason once, in words, never its code
    finally { setBusy(false); }
  };
  // T-2642 Part 8: a recorded day replayed (the one vocabulary); the server's own TEST label stays the run's name
  const replayLabel = provenanceLabel(facts.Label || 'TEST / HISTORICAL REPLAY (SIMULATED)', 'market');
  const label = <Chip tone="dec">Test</Chip>;
  return [
    {id: 'test-day', title: 'Run a recorded day', urgency: 'info', chip: label, provenance: replayLabel,
      help: 'Replays one recorded trading day through the real idea lanes in the jobs container (temporary stores, no Kite, no orders) and keeps its report.',
      body: <section aria-label="Recorded-day test" data-testid="backtest-test-day-runs">
      {/* T-2532: what it runs as glance rows (the sentence opens in the drawer). UI spec RT4: no change-freeze row (a
          development rule, not the trader's) */}
      <GlanceRows scope="test-day" label="Recorded-day test" rows={[
        {key: 'about', label: 'Runs', value: 'Daily, after the close', sentence: ABOUT},
        ...(view.run.disabled && view.run.title ? [{key: 'why', testId: 'test-day-why', label: 'Run now', value: 'Not now', level: 'watch', sentence: view.run.title}] : []),
      ]} />
      {runs.error ? null : <p className={own.line} data-testid="test-day-pick">{view.days.length ? 'Run a day from its row' : 'No recorded day yet'}</p>}
      {runs.error ? <p className={own.said} data-ok="no" role="status" data-testid="test-day-unavailable">{testDayLine(runsReadWords(runs.error))}</p> : null}
      {message ? <p className={own.said} role="status">{message}</p> : null}
    </section>},
    // T-2532: one glance row per run (day, state); what it found is the row's sentence; a finished run opens in Ideas.
    // T-3101: one row per recorded day; a day with no run says "Not run" and why
    recordedDaysCard(shown, replayLabel, summariesOf(runs.data), {can: s => view.days.includes(s) && !view.run.disabled, run, busy, title: view.run.title}, runs.error || null),
    optionLaneCard(lane, done ? {id: done.id, label: done.session} : null, replayLabel),
    packagesCard(lane, done ? {id: done.id, label: done.session} : null, replayLabel),
  ].filter(Boolean);
}
