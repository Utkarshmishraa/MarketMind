// T-3751 (1): System › Settings, "Calibration due": every setting the registry marks as not yet calibrated or not yet
// validated, by the rule it feeds, the ones the code acts on first (the settings overview's `calibration_due` block,
// core/ideas/settings_overview.py). Words only; nothing is computed here but the order the server gave. A report, never a gate.
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** -> {count, decides, headline, rules: [{rule, line, values: [{id, label, status, feeds, decides}]}]} or null when the
 *  overview has no report (an older answer) so the card says it could not be read. */
export function calibrationView(overview) {
  const r = overview?.calibration_due;
  if (!r || !Array.isArray(r.rules)) return null;
  const rules = r.rules.map(g => ({
    rule: g.rule,
    line: [plural(g.count, 'value', 'values'), g.decides ? `${g.decides} the code acts on` : null,
      g.uncalibrated ? `${g.uncalibrated} not yet studied` : null].filter(Boolean).join(' · '),
    values: (g.values || []).map(v => ({id: v.id, label: v.label || v.id, decides: Boolean(v.decides),
      status: v.status === 'UNVALIDATED' ? 'No primary source cited' : 'Not yet studied'})),   // what it feeds stays on the server (developer words)
  }));
  return {count: r.count, decides: r.decides, rules,
    headline: `${plural(r.count, 'setting is', 'settings are')} not yet calibrated or sourced; ${r.decides} of them ` +
      'decide something (a trading rule or a safety limit). A report only: nothing is switched off by it.'};
}
