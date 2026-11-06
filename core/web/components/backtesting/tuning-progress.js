// Owner 4 Nov 2026 ("how our tuning is going - any update on what has been tuned so far"): the words of Backtest >
// Tuning's "Tuning so far" card from the `tuning` block of GET /api/ideas/research-loop (core/ideas/tuning_progress.py:
// the research loop's stored nights, the owner's decisions, and the committed studies scored with their pre-registered
// bars, core/backtest/study_results.py). Pure: no fetch, no clock; every figure and verdict comes from the server.
// Faces are glance rows (a short label, a 1-3 word answer); the sentence is the row's tooltip and drawer.
import {changeWords} from './research-loop';
import {percentOf, sentenceMoney} from '@/lib/ui-core/money.js';

const r = v => (typeof v === 'number' && Number.isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)} R` : 'unknown');
const name = (family, side) => `${String(family || '').replace(/_/g, ' ').toLowerCase().replace(/^./, c => c.toUpperCase())} ${side || ''}`.trim();
const VERDICT = {SUPPORTED: ['Supported', 'info'], 'NOT PROVEN': ['Not proven', 'watch'], CANDIDATE: ['Candidate', 'act']};
const verdict = v => VERDICT[v] || [String(v || 'Unknown'), 'unknown'];

/** "5 of 7 test years positive, worst -0.02 R" for a best variant's walk-forward folds. */
export function foldWords(best) {
  if (!best || !best.folds) return 'no fold result';
  return `${best.folds_positive} of ${best.folds} test years positive, worst ${r(best.worst_fold)}`;
}

const STUDY_NAMES = {ema_cross: 'EMA 9/20 vs 9/21', param_search: 'Staged search', strategy_matrix: 'Strategy matrix'};

/** One committed study -> its glance row and the drawer lines. */
export function studyRow(s) {
  const [word, level] = verdict(s.verdict);
  const lines = [];
  if (s.kind === 'param_search') {
    for (const f of s.families || []) {
      const b = f.best;
      lines.push(`${name(f.family, f.side)}: ${f.trials} variants tried; best ${b ? `${changeWords(b.changed)} at ${r(b.objective_r)} per trade against ${r(f.baseline_r)} for the rule in force; ${foldWords(b)}` : 'none'}; ${f.candidates} passed the candidate bar (${verdict(f.verdict)[0].toLowerCase()}).`);
    }
  } else if (s.kind === 'preregistered') {
    for (const f of s.families || []) {
      for (const [id, x] of Object.entries(f.rule_sets || {})) {
        lines.push(`${name(f.family, f.side)} · ${x.primary ? 'main test' : 'check'} ${id}: holdout ${r(x.holdout_r_session)} per session (t ${x.holdout_t ?? '?'}, ${x.holdout_trades ?? '?'} trades), development ${r(x.dev_r_session)}; test years positive ${percentOf(x.folds_positive_share)} → ${verdict(x.verdict)[0].toLowerCase()}.`);
      }
    }
  } else if (s.kind === 'ema_cross') {
    const p = s.pairs_20_vs_21 || {};
    lines.push(`${s.supported} of ${s.variants} variants passed the bar set before the study ran.`);
    lines.push(`9/20 against 9/21 on the newest years: 9/20 better in ${p.slow_20_better ?? 0}, 9/21 better in ${p.slow_21_better ?? 0} of ${(p.slow_20_better ?? 0) + (p.slow_21_better ?? 0) + (p.same ?? 0)} pairs; neither holds up.`);
    if (s.best) lines.push(`Best on the newest years: ${s.best.variant} at ${r(s.best.oos_r)} per trade, but ${r(s.best.selection_r)} in the earlier years (${percentOf(s.best.positive_years)} of them positive) → ${verdict(s.best.verdict)[0].toLowerCase()}.`);
  } else if (s.kind === 'strategy_matrix') {
    lines.push(`${s.supported ?? 0} of ${s.variants} variants passed the bar set before the study ran; ${s.promising ?? 0} are worth a paper test only.`);
    for (const x of s.by_timeframe || []) lines.push(`${tfWords(x.timeframe)}: ${x.variants} variants, ${x.promising} worth a paper test${x.live_rows ? `, ${x.live_rows} live idea type rows` : ''}.`);
  }
  const sentence = `${s.title} (${s.ran}): ${word.toLowerCase()}.${s.rules ? ` Ran on ${s.rules}.` : ''} ${s.label || ''}`.trim();
  return {key: `study-${s.id}`, testId: 'tuning-study', label: `${s.ran} ${STUDY_NAMES[s.kind] || 'Staged targets'}`,
    value: word, level, title: s.title, sentence, lines};
}

// T-2770 (owner 5 Nov: "are we still only backtesting 5 minute?"): the strategy matrix by timeframe (tuning.by_timeframe
// and the Performance read's by_timeframe, core/ideas/tuning_progress.timeframe_rows). MODELLED / RESEARCH rows: the
// live idea cards keep their own 5-minute evidence.
const TF_WORDS = {'5m': '5 min', '15m': '15 min', '30m': '30 min', '60m': '60 min', D: 'daily'};
const STATUS = {SUPPORTED: ['Supported', 'info'], PROMISING: ['Paper test', 'watch'], 'NOT PROVEN': ['Not proven', 'unknown']};
export const tfWords = tf => TF_WORDS[tf] || String(tf || '?');

/** One by-timeframe row -> its words (the timeframe column first). */
export function timeframeRow(x) {
  const parts = String(x.variant || '').split('|');
  const live = Boolean(x.live_family) || parts[0] === 'LIVE';
  const [fam, side] = String(parts[1] || '').split(' ');
  const what = live ? `Live idea type: ${name(fam, side)}` : parts.filter((_, i) => i !== 2).join(' · ');
  // T-3101 (owner 6 Nov 2026: "60 min Live idea type: Intraday breakdown PE unknown unknown Not proven"): this study re-samples
  // a live type's DEVELOPMENT trades. The intraday types have none (their trades are all in recent sessions, the F&O list
  // history is not held), so the row has no figure at all: it says that, not "unknown" and a verdict it never reached.
  if (live && !x.trades && !x.oos_trades && x.selection_r == null && x.oos_r == null) {
    return {key: `tf-${x.variant}`, timeframe: tfWords(x.timeframe), what, live, status: 'Not tested here', level: 'info',
      earlier: 'no trades', newest: 'no trades', trades: 0, source: x.source || '', label: x.label || 'MODELLED / RESEARCH',
      sentence: `${tfWords(x.timeframe)} · ${what}: no trades to re-sample. This study uses the type's trades from the development years and it has none (only recent sessions are tested), so it is not a verdict on the type.`};
  }
  const [word, level] = STATUS[x.status] || [String(x.status || 'Unknown'), 'unknown'];
  return {key: `tf-${x.variant}`, timeframe: tfWords(x.timeframe), what, live, status: word, level,
    earlier: r(x.selection_r), newest: r(x.oos_r), trades: x.trades ?? 0, source: x.source || '', label: x.label || 'MODELLED / RESEARCH',
    sentence: `${tfWords(x.timeframe)} · ${what}: ${r(x.selection_r)} per trade in the earlier years (${x.trades ?? 0} trades), ${r(x.oos_r)} in the newest (${x.oos_trades ?? 0}); ${word.toLowerCase()} (${x.source || 'research'}).`};
}

/** The by-timeframe block -> {rows, counts, label, note}; null when nothing has run yet. */
export function timeframeModel(block) {
  if (!block || !(block.rows || []).length) return null;
  return {label: block.label || 'MODELLED / RESEARCH', note: block.note || '', rows: block.rows.map(timeframeRow),
    counts: (block.timeframes || []).map(c => `${tfWords(c.timeframe)}: ${c.promising} of ${c.variants} worth a paper test (${c.source})`)};
}

/** The card model: state, glance rows (face), drawer sections. */
export function tuningModel(body, isError = false) {
  if (isError) return {state: 'na', reason: 'Tuning progress unreadable'};
  if (!body) return {state: 'loading'};
  const t = body.tuning;
  if (!t) return {state: 'na', reason: 'Tuning progress not served yet'};
  const n = t.nights || {}, d = t.decisions || {};
  const tf = timeframeModel(t.by_timeframe);
  const fc = t.forward_candidate && t.forward_candidate.ready_to_take === false ? t.forward_candidate : null;
  const rows = [
    {key: 'nights', testId: 'tuning-nights', label: 'Nightly tuning', value: n.count ? `${n.count} night${n.count > 1 ? 's' : ''}` : 'Not run yet',
      level: n.count ? 'info' : 'watch',
      sentence: n.count ? `The nightly research loop ran ${n.count} night(s), ${n.first} to ${n.last}: ${t.trials_total} variants tried in all, ${n.candidates_found} candidate(s) found.`
        : 'The nightly research loop has not run yet on this machine; the results below are the offline studies.'},
    ...(t.families || []).map(f => ({key: `fam-${f.family}-${f.side}`, testId: 'tuning-family', label: name(f.family, f.side),
      value: `${f.trials} tried`, level: f.candidates_found ? 'act' : 'info',
      sentence: `${name(f.family, f.side)}: ${f.trials} variants tried over ${f.nights_searched} night(s)${f.trial_budget ? ` (budget ${f.trial_budget} a year)` : ''}; best ${f.best ? `${changeWords(f.best.changed)} at ${r(f.best.objective_r)} against ${r(f.baseline_r)} now, ${foldWords(f.best)}` : 'none yet'}.`})),
    {key: 'decisions', testId: 'tuning-decisions', label: 'Your decisions',
      value: `${d.approved || 0} approved · ${d.rejected || 0} rejected`, level: 'info',
      sentence: `${d.approved || 0} approved, ${d.rejected || 0} rejected, ${d.rolled_back || 0} rolled back.`},
    {key: 'live', testId: 'tuning-live', label: 'Live cards', value: t.applied_to_live_cards ? `${t.applied_to_live_cards} changed` : 'Nothing applied',
      level: 'info', sentence: t.live_cards},
    ...(tf ? [{key: 'by-timeframe', testId: 'tuning-timeframes', label: 'By timeframe',
      value: `${tf.counts.length} timeframe${tf.counts.length === 1 ? '' : 's'}`, level: 'info',
      sentence: `${tf.label}: ${tf.counts.join('; ')}. ${tf.note}`, timeframes: tf}] : []),
    ...(fc ? [{key: 'forward-candidate', testId: 'tuning-forward-candidate', label: 'Paper candidate', value: 'Watch only',
      level: 'watch', sentence: `${fc.rule} (${fc.label}): ${fc.sessions} session(s) since ${fc.start}, ${fc.trades} trade(s)${fc.net_per_trade == null ? '' : `, ${sentenceMoney(fc.net_per_trade, {sign: true})} per trade`}. It never shows as ready to take.`}] : []),
    ...(t.studies || []).map(studyRow),
  ];
  return {state: 'ok', rows, timeframes: tf, studies: (t.studies || []).map(studyRow), liveCards: t.live_cards, label: t.label,
    waiting: (t.families || []).some(f => f.candidates_found)};
}
