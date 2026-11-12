// Owner 12 Nov 2026 ("make sure the user wins money"): the selected idea's "Take this?" summary at the top of the Desk's
// case column: one answer (Ready / Not yet / Paper only), then entry zone, stop and T1 with the money per lot, R:R, how
// many lots today's room allows, the risk to the stop and the charges for one lot, one line why, and the regime and
// scenario the idea was judged in. Every figure is served: the row (core/ideas/desk_view.py idea_row and its
// `setting`), the idea's case read (core/ideas/idea_detail.py: the Decision verdict and notes, the Trade levels rows) and
// the Size card's view (lib/desk-logic/size-view.js sizeView). This file only picks and orders them. It states limits
// only and never suggests a size; nothing here approves, sizes or orders anything. Pure: no DOM, fetch or clock.

const num = (row, name) => (Array.isArray(row?.numbers) ? row.numbers.find(n => n && n.name === name)?.value ?? null : null);
const card = (idea, id) => (Array.isArray(idea?.cards) ? idea.cards.find(c => c && c.id === id) || null : null);
const levelRow = (idea, key) => (card(idea, 'levels')?.rows || []).find(r => r && r.key === key) || null;
const sizeRow = (size, key) => (Array.isArray(size?.rows) ? size.rows.find(r => r && r.key === key) || null : null);
const withSub = (value, sub) => (value ? (sub ? `${value} (${sub})` : value) : null);

/** The answer to "Take this?" from the served status word: {word, tone}. */
export function takeAnswer(row) {
  if (row?.status === 'Ready') return {word: 'Ready: your call', tone: 'ok'};
  if (row?.status === 'Paper') return {word: 'Paper only: do not take', tone: 'info'};
  return {word: 'Not yet', tone: 'act'};
}

/** "NIFTY uptrend · Opening range retest · Experimental" from the row's served setting; '' when none. */
export function settingLine(row) {
  const s = row?.setting && typeof row.setting === 'object' ? row.setting : null;
  return s ? [s.regime, s.scenario, s.maturity].filter(Boolean).join(' · ') : '';
}

/** MM-MVP-028: "Used option lane · settings 225165d800cb · quote 09:42" from the served setting's trace; '' when none. */
export function traceLine(row) {
  const s = row?.setting && typeof row.setting === 'object' ? row.setting : null;
  if (!s) return '';
  const parts = [s.strategy_id, s.config_hash ? `settings ${s.config_hash}` : '', s.quote_at ? `quote ${s.quote_at}` : ''].filter(Boolean);
  return parts.length ? `Used ${parts.join(' · ')}` : '';
}

/**
 * row: the Desk row; idea: the case read's idea (null while it loads); size: sizeView's {rows} (null when the idea has
 * no sizing). -> {answer, facts: [{key, label, value, tone}], why, warn, setting, trace, experimental}
 */
export function takeSummary({row, idea = null, size = null}) {
  const decision = card(idea, 'decision');
  const entry = num(row, 'Entry'), now = num(row, 'Now');
  const stop = levelRow(idea, 'stop'), t1 = levelRow(idea, 't1');
  const facts = [
    {key: 'entry', label: 'Entry zone', value: entry ? (now ? `${entry} · now ${now}` : entry) : null},
    {key: 'stop', label: 'Stop', value: withSub(stop?.value || num(row, 'Stop'), stop?.sub), tone: 'act'},
    {key: 't1', label: 'T1', value: withSub(t1?.value || num(row, 'T1'), t1?.sub)},
    {key: 'rr', label: 'R:R', value: num(row, 'R:R')},
    {key: 'room', label: 'Lots your room allows', value: sizeRow(size, 'room')?.value || null, tone: sizeRow(size, 'room')?.tone || ''},
    {key: 'risk', label: 'Risk to stop', value: sizeRow(size, 'risk')?.value || null},
    {key: 'cost', label: 'Charges', value: sizeRow(size, 'charges')?.value || null},
  ].filter(f => f.value);
  const chase = (decision?.notes || []).find(n => n && n.tone === 'act')?.text || '';
  const setting = settingLine(row);
  return {answer: takeAnswer(row), facts, why: decision?.verdict?.text || row?.why || '', warn: chase, setting,
    trace: traceLine(row), experimental: Boolean(row?.setting?.maturity)};
}

/** Every word the summary draws (the screen-words test). */
export function takeStrings(summary) {
  return [summary.answer.word, ...summary.facts.flatMap(f => [f.label, f.value]), summary.why, summary.warn, summary.setting, summary.trace].filter(Boolean);
}
