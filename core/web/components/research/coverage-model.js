// T-3721 (Research > Coverage): the words of GET /api/ideas/coverage-matrix. Pure: the served body in, table rows and lines out. Counts
// of what the live ideas store alerted under each market condition; a gap is a fact about what alerted, never a claim that a rule would
// be right there. RESEARCH / READ-ONLY: nothing here alerts, gates, sizes or approves anything.

import {dayWords} from '@/lib/ist-format.js';

export const COVERAGE_PATH = '/api/ideas/coverage-matrix';

const CONDITION_WORDS = Object.freeze({up_trend_day: 'Up-trend days', down_trend_day: 'Down-trend days', reversal_day: 'Reversal days',
  range_day: 'Range days', gap_up_open: 'Days that opened gapped up', gap_down_open: 'Days that opened gapped down'});
const KIND_WORDS = Object.freeze({index_option_calls: 'Index calls', index_option_puts: 'Index puts', stock_option_calls: 'Stock calls',
  stock_option_puts: 'Stock puts', stocks: 'Stocks'});
const STATE_WORDS = Object.freeze({GAP: 'No alert', THIN: 'Thin', COVERED: 'Covered', 'NOT SEEN': 'Not seen yet'});
const STATE_TONES = Object.freeze({GAP: 'act', THIN: 'watch', COVERED: 'ok', 'NOT SEEN': 'mute'});

export const conditionWords = c => CONDITION_WORDS[c] || String(c).replace(/_/g, ' ');
export const kindWords = k => KIND_WORDS[k] || String(k).replace(/_/g, ' ');
export const stateWords = s => STATE_WORDS[s] || String(s || '').toLowerCase();

/** The matrix as table rows: one per condition, each cell with its state in words, its alert count and the sessions it alerted on. */
export function matrixRows(body) {
  const kinds = body?.kinds || [];
  return (body?.conditions || []).map(c => {
    const row = (body.matrix || {})[c] || {};
    const cells = Object.fromEntries(kinds.map(k => {
      const cell = row[k] || {};
      return [k, {state: cell.state, words: stateWords(cell.state), tone: STATE_TONES[cell.state] || 'mute', alerts: cell.alerts ?? 0,
        days: cell.sessions_with_alert ?? 0, families: Object.keys(cell.families || {})}];
    }));
    return {key: c, label: conditionWords(c), sessions: row.sessions ?? 0, history: (body.history_sessions || {})[c] ?? 0, cells};
  });
}

/** What the table says about its own size: how many recorded sessions, since when, and the fewest that make a gap worth reading. */
export function sampleLine(body) {
  if (!body?.recorded_sessions) return 'No recorded session yet.';
  const thin = body.recorded_sessions < (body.min_sessions || 0) ? ` That is fewer than ${body.min_sessions}: read every gap as unknown.` : '';
  return `${body.recorded_sessions} recorded sessions since ${dayWords(body.first_recorded_session)}.${thin}`;
}

/** A served reason with any condition or kind code said in words (no code on screen). */
export function plain(text) {
  return Object.keys({...CONDITION_WORDS, ...KIND_WORDS}).reduce((t, code) =>
    t.replace(new RegExp(`\\b${code}\\b`, 'g'), (CONDITION_WORDS[code] || KIND_WORDS[code]).toLowerCase()), String(text || ''));
}

/** The cells that could be calibrated now and those that cannot, each with its reason in words. */
export function calibrationLines(body) {
  const cal = body?.calibratable || {};
  const line = cell => {
    const [cond, kind] = String(cell).split(' | ');
    return `${conditionWords(cond)} · ${kindWords(kind)}: ${plain(((cal.cells || {})[cell] || {}).why)}`.trim();
  };
  return {now: (cal.calibratable_now || []).map(line), blocked: (cal.blocked || []).map(line)};
}
