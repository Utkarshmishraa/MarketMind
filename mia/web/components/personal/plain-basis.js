// T-1433: the Trade Tracker labels every figure with an internal basis code. The trader reads one plain sentence;
// the raw label stays available only as a hover tooltip (title).
const SENTENCES = [
  ['SINCE_ENTRY_FILLS_FIFO_V1', 'Counted from your own fills since entry, first in first out; before charges'],
  ['TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1', "Carried lots are valued from yesterday's close, today's fills first in first out"],
  ['TODAY_OPENED_TODAY_FILLS_FIFO_V1', "Counted from today's own fills, first in first out"],
  ['FILLS_FIFO_V1', 'Counted from your own fills, first in first out'],
  ['MIA_ESTIMATE_COSTS_YAML', "Estimated from MIA's charge rates, not the broker contract note"],
  ['net_since_entry = gross_since_entry - charges_since_entry', 'Net is gross minus charges'],
  ['net_today = pnl_today - charges_today', "Net today is today's profit or loss minus today's charges"],
];

/** {text, title}: a plain sentence for a basis or reason string; title keeps the raw label when it was rewritten. */
export function plainBasis(raw) {
  const s = raw == null ? '' : String(raw).trim();
  if (!s) return {text: '', title: undefined};
  const hit = SENTENCES.find(([code]) => s.startsWith(code));
  let text = hit ? hit[1] : s;
  text = text.replace(/risk_inputs\.entry_charges\s*\/\s*partial_exit_charges/g, 'entry and part-exit charges')
    .replace(/risk_inputs\.([a-z_]+)/g, (_, f) => f.replace(/_/g, ' '))
    .replace(/\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g, m => m.toLowerCase().replace(/_v\d+$/, '').replace(/_/g, ' '));
  return {text, title: text === s ? undefined : s};
}

/** Plain text only, for sentences built into longer strings. */
export const plainText = raw => plainBasis(raw).text;
