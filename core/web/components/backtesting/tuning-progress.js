// Owner 4 Nov 2026 ("how our tuning is going - any update on what has been tuned so far"): the words of Backtest >
// Tuning's "Tuning so far" card from the `tuning` block of GET /api/ideas/research-loop (core/ideas/tuning_progress.py:
// the research loop's stored nights, the owner's decisions, and the committed studies scored with their pre-registered
// bars, core/backtest/study_results.py). Pure: no fetch, no clock; every figure and verdict comes from the server.
// Faces are glance rows (a short label, a 1-3 word answer); the sentence is the row's tooltip and drawer.
import {changeWords} from './research-loop';

const r = v => (typeof v === 'number' && Number.isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)} R` : 'unknown');
const pct = v => (typeof v === 'number' && Number.isFinite(v) ? `${Math.round(v * 100)}%` : '?');
const name = (family, side) => `${String(family || '').replace(/_/g, ' ').toLowerCase().replace(/^./, c => c.toUpperCase())} ${side || ''}`.trim();
const VERDICT = {SUPPORTED: ['Supported', 'info'], 'NOT PROVEN': ['Not proven', 'watch'], CANDIDATE: ['Candidate', 'act']};
const verdict = v => VERDICT[v] || [String(v || 'Unknown'), 'unknown'];

/** "5 of 7 test years positive, worst -0.02 R" for a best variant's walk-forward folds. */
export function foldWords(best) {
  if (!best || !best.folds) return 'no fold result';
  return `${best.folds_positive} of ${best.folds} test years positive, worst ${r(best.worst_fold)}`;
}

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
        lines.push(`${name(f.family, f.side)} · ${x.primary ? 'main test' : 'check'} ${id}: holdout ${r(x.holdout_r_session)} per session (t ${x.holdout_t ?? '?'}, ${x.holdout_trades ?? '?'} trades), development ${r(x.dev_r_session)}; test years positive ${pct(x.folds_positive_share)} → ${verdict(x.verdict)[0].toLowerCase()}.`);
      }
    }
  } else if (s.kind === 'ema_cross') {
    const p = s.pairs_20_vs_21 || {};
    lines.push(`${s.supported} of ${s.variants} variants passed the bar set before the study ran.`);
    lines.push(`9/20 against 9/21 on the newest years: 9/20 better in ${p.slow_20_better ?? 0}, 9/21 better in ${p.slow_21_better ?? 0} of ${(p.slow_20_better ?? 0) + (p.slow_21_better ?? 0) + (p.same ?? 0)} pairs; neither holds up.`);
    if (s.best) lines.push(`Best on the newest years: ${s.best.variant} at ${r(s.best.oos_r)} per trade, but ${r(s.best.selection_r)} in the earlier years (${pct(s.best.positive_years)} of them positive) → ${verdict(s.best.verdict)[0].toLowerCase()}.`);
  }
  const sentence = `${s.title} (${s.ran}): ${word.toLowerCase()}.${s.rules ? ` Ran on ${s.rules}.` : ''} ${s.label || ''}`.trim();
  return {key: `study-${s.id}`, testId: 'tuning-study', label: `${s.ran} ${s.kind === 'ema_cross' ? 'EMA 9/20 vs 9/21' : s.kind === 'param_search' ? 'Staged search' : 'Staged targets'}`,
    value: word, level, title: s.title, sentence, lines};
}

/** The card model: state, glance rows (face), drawer sections. */
export function tuningModel(body, isError = false) {
  if (isError) return {state: 'na', reason: 'Tuning progress unreadable'};
  if (!body) return {state: 'loading'};
  const t = body.tuning;
  if (!t) return {state: 'na', reason: 'Tuning progress not served yet'};
  const n = t.nights || {}, d = t.decisions || {};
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
    ...(t.studies || []).map(studyRow),
  ];
  return {state: 'ok', rows, studies: (t.studies || []).map(studyRow), liveCards: t.live_cards, label: t.label,
    waiting: (t.families || []).some(f => f.candidates_found)};
}
