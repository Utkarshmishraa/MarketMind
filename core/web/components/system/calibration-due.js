// T-3751 (1), reworked 21 Nov 2026 (T-4336): System › Settings, "Calibration due": every setting still to be calibrated,
// sourced or studied, by CLASS (market, safety, source), with its reason and next step, and what has been closed and how
// (the settings overview's `calibration_due` block, core/ideas/settings_overview.py). Words only; nothing is computed here
// but the order the server gave. A report, never a gate. A value leaves it only through a recorded study, a citation, a
// documented effect or a justified reclassification: the card never hides a value.
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const CLASS_WORDS = {MARKET: 'Market values', SAFETY: 'Safety limits', SOURCE: 'Values from a primary source', NOT_CLASSIFIED: 'Not classified yet'};
const STATE_WORDS = {DUE_STUDY: 'study still to run', NEEDS_DATA: 'waiting for data to be recorded',
  AWAITING_EDGE_STUDY: 'covered by the edge search, its result is not stored yet', SOURCE_DUE: 'citation still to add', NOT_CLASSIFIED: 'not classified yet'};
const CLOSED_WORDS = {STUDIED: 'studied', SOURCED: 'cited', EFFECT_DOCUMENTED: 'safety switch with a fixed effect', OPERATIONAL: 'no market meaning'};
// what the studies found, in the words of a trader (the verdict of each recorded study)
const VERDICT_WORDS = {KEPT: 'current value kept', FLAT: 'the value does not matter in the range tried', CHANGE_PROPOSED: 'a better value is proposed',
  EFFECT_MEASURED: 'effect measured', NO_EDGE: 'no measured edge, context only', UNKNOWN: 'verdict not stated'};

/** -> {count, decides, headline, closedLine, classes: [{cls, title, line, values: [{id, label, decides, state, why, next}]}]}
 *  or null when the overview has no report (an older answer) so the card says it could not be read. */
export function calibrationView(overview) {
  const r = overview?.calibration_due;
  if (!r || !Array.isArray(r.rules)) return null;
  const all = r.rules.flatMap(g => (g.values || []).map(v => ({...v, rule: g.rule})));
  const order = Object.keys(CLASS_WORDS);
  const classes = order.map(cls => {
    const values = all.filter(v => (v.class || 'NOT_CLASSIFIED') === cls).map(v => ({id: v.id, label: v.label || v.id, decides: Boolean(v.decides),
      rule: v.rule, state: STATE_WORDS[v.state] || STATE_WORDS.NOT_CLASSIFIED, why: v.why || null, next: v.next || null, earliest: v.earliest || null}));
    const byState = {};
    values.forEach(v => { byState[v.state] = (byState[v.state] || 0) + 1; });
    return {cls, title: CLASS_WORDS[cls], count: values.length, values,
      line: [plural(values.length, 'value', 'values'), ...Object.entries(byState).map(([k, n]) => `${n} ${k}`)].join(' · ')};
  }).filter(c => c.count > 0);
  const closed = r.closed && r.closed.count ? Object.entries(r.closed.by_state || {}).map(([k, n]) => `${n} ${CLOSED_WORDS[k] || k}`).join(', ') : '';
  const verdicts = Object.entries(r.closed?.by_verdict || {}).map(([k, n]) => `${n} ${VERDICT_WORDS[k] || VERDICT_WORDS.UNKNOWN}`).join(', ');
  return {count: r.count, decides: r.decides, classes,
    headline: `${plural(r.count, 'setting is', 'settings are')} still to be calibrated, sourced or studied; ${r.decides} of them ` +
      'decide something (a trading rule or a safety limit). A report only: nothing is switched off by it.',
    closedLine: closed ? `${plural(r.closed.count, 'setting is', 'settings are')} closed: ${closed}.` : null,
    verdictLine: verdicts ? `What the studies found: ${verdicts}.` : null};
}
