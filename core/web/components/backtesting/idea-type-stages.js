// T-2642 (owner mandate Part 8.2): Backtest > Idea types' "Idea type stages" card and the Desk's evidence line, from
// the server's ONE lifecycle (core/ideas/ideas/type_lifecycle.py, GET /api/ideas/idea-types/stages and the Desk
// monitor's queue.proven_types.stages). RESEARCH -> BACKTESTED -> PAPER TESTING -> PROVEN -> READY FOR USER REVIEW, with
// WATCH apart. Pure: no fetch, no clock, no rule (every state and sentence is the server's).
import {familyName} from '@/lib/plain-words';

export const LADDER = Object.freeze(['RESEARCH', 'BACKTESTED', 'PAPER TESTING', 'PROVEN', 'READY FOR USER REVIEW']);
// the card face's short value (GlanceRows: a 1-3 word answer); the full sentence is the row's drawer
const SHORT = Object.freeze({RESEARCH: 'Research', BACKTESTED: 'Backtested', 'PAPER TESTING': 'Paper testing',
  PROVEN: 'Proven', 'READY FOR USER REVIEW': 'Ready for review', WATCH: 'Watch'});
const LEVEL = Object.freeze({RESEARCH: 'info', BACKTESTED: 'info', 'PAPER TESTING': 'info', PROVEN: 'watch',
  'READY FOR USER REVIEW': 'act', WATCH: 'watch'});

/** T-3963 (live 19 Nov 2026: 'Trial nifty orb60 (option buy)', 'Intraday 44ema pullback (option buy)' in Details): the
 *  served label is the family key in words with its segment in brackets; the family is named by the ONE display-name
 *  map (lib/plain-words familyName), the segment kept: 'NIFTY 60-min opening range (trial, option buy)'. */
export function stageLabel(label) {
  const m = /^(.*?)\s*\(([^()]*)\)$/.exec(String(label || ''));
  const named = familyName(m ? m[1] : label);
  if (!m) return named;
  return / \(trial\)$/.test(named) ? `${named.replace(/ \(trial\)$/, '')} (trial, ${m[2]})` : `${named} (${m[2]})`;
}

/** {state: 'loading' | 'na' | 'empty' | 'ok', rows, reason, rule}: one glance row per idea type, ladder order. */
export function stagesModel(body, isError = false) {
  if (isError) return {state: 'na', reason: 'Idea type stages did not answer', rows: []};
  if (!body) return {state: 'loading', rows: []};
  const types = Array.isArray(body.types) ? body.types : [];
  const rank = s => (s.state === 'WATCH' ? LADDER.length : s.state ? LADDER.indexOf(s.state) : -1);
  const rows = types.map(s => ({key: (s.type || []).join('|'), label: stageLabel(s.label || (s.type || []).join(' ')),
    value: s.state ? SHORT[s.state] || s.state : 'Unknown', level: s.state ? LEVEL[s.state] || 'info' : 'unknown',
    sentence: s.text, rank: rank(s)}))
    .sort((a, b) => b.rank - a.rank || String(a.label).localeCompare(String(b.label)));
  return {state: rows.length ? 'ok' : 'empty', rows, rule: body.rule || '', ladder: body.ladder || LADDER,
    reason: rows.length ? '' : 'No idea type has backtest evidence or a paper record yet'};
}

/** The Desk card evidence line of one row's idea type (the server's sentence, 'Paper testing: 23 of 30 ideas, ...'), or null.
 *  The type key is the paper ledger's (family, side BUY when absent, segment kind), as the server keys it. */
export function stageLineOf(item, stages) {
  if (!stages || typeof stages !== 'object' || !item) return null;
  const p = item.payload && typeof item.payload === 'object' ? item.payload : {};
  const idea = item.idea && typeof item.idea === 'object' ? item.idea : {};
  const family = idea.family || p.family || 'UNKNOWN';
  const side = String(idea.side || p.side || 'BUY').toUpperCase();
  const kind = String(idea.kind || p.kind || '').toUpperCase();
  const s = stages[`${family}|${side}|${kind}`];
  return s && typeof s.text === 'string' ? {text: s.text, state: s.state || null} : null;
}
