// T-2733 (owner 2 Nov 2026: "the system backtests, tunes and reports by itself; the owner only approves"): the words of
// Backtest > Research loop from GET /api/ideas/research-loop (core/ideas/research_loop.py). Pure: no fetch, no clock.
// RESEARCH / SIMULATED: a candidate is a proposal on modelled trades; nothing applies until the owner approves, and
// nothing here places, modifies or cancels an order.
import {familyName} from '@/lib/plain-words';

export const RESEARCH_LOOP_PATH = '/api/ideas/research-loop';
/** T-4147: the slim read of the same answer's `research_rules` block (the signals fired last session only), for the Charts rail. */
export const RESEARCH_FIRED_PATH = `${RESEARCH_LOOP_PATH}?only=fired`;

const PARAM_WORDS = {
  t1_r: v => (v ? `first target at ${v} R` : 'first target as the plan sets it'),
  stop_mult: v => `stop ${v}x as far`,
  runner_mult: v => `runner target ${v}x the first target`,
  partial_at_t1: v => (v === 1 ? 'book all at the first target' : v === 0 ? 'book nothing at the first target' : `book ${Math.round(v * 100)}% at the first target`),
  time_exit_min: v => (v ? `exit after ${v} minutes` : 'exit at the plan time'),
  earliest_min: v => `no entry in the first ${v} minutes`,
  latest_min: v => `no entry after ${v} minutes from the open`,
  chase_max_r: v => `skip if the price ran more than ${v} R past the entry`,
  own_trend: v => (v === 2 ? 'only with the stock\'s own trend' : v === 1 ? 'not against the stock\'s own trend' : 'any own trend'),
  market: v => ['any market', 'skip range-bound markets', 'skip counter-trend markets', 'only with the market trend'][v] || `market rule ${v}`,
  cost_r_max: v => `skip if costs exceed ${v} R`,
};

/** T-3963 (live 19 Nov 2026: 'Trial banknifty st30 CE · 0 tried' in Details): an idea type and its side, the family by
 *  the ONE display-name map (lib/plain-words familyName; 'Staged breakout CE' stays). One helper for the research loop
 *  and the tuning card (each had its own copy that only lower-cased the key). */
export const typeName = (family, side) => `${familyName(family)} ${side || ''}`.trim();
const name = typeName;
const r = v => (typeof v === 'number' && Number.isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)} R` : 'unknown');

/** "first target at 1.5 R; no entry in the first 15 minutes" from a candidate's changed parameters. */
export function changeWords(changed) {
  if (!changed || typeof changed !== 'object') return 'the rule in force';
  const parts = Object.entries(changed).map(([k, v]) => (PARAM_WORDS[k] ? PARAM_WORDS[k](v) : `${k} ${v}`));
  return parts.length ? parts.join('; ') : 'the rule in force';
}

const STATUS_WORDS = {CANDIDATE: 'Waiting for you', APPROVED: 'Approved (in force for the research loop)',
  REJECTED: 'Rejected', ROLLED_BACK: 'Rolled back', REPLACED: 'Replaced by a later approval', SUPERSEDED: 'Replaced by a newer night'};

/** One candidate row: what changes, the expected benefit with its uncertainty, the reasons to reject, the actions. */
export function candidateRow(c) {
  const e = c.expected || {}, u = c.uncertainty || {};
  const years = u.fold_r ? Object.values(u.fold_r).filter(v => typeof v === 'number').map(v => r(v)).join(', ') : '';
  return {
    id: c.candidate_id, title: name(c.family, c.side), change: changeWords(c.changed), status: c.status,
    statusWords: STATUS_WORDS[c.status] || c.status,
    benefit: `Expected ${r(e.benefit_r)} per trade against the rule in force (${r(e.objective_r)} vs ${r(e.baseline_r)}, net after costs, modelled)`,
    uncertainty: `Test years: ${years || 'unknown'}; positive in ${u.positive_share == null ? '?' : Math.round(u.positive_share * 100)}% of them; ${u.n_test ?? '?'} test trades; deflated Sharpe ${u.dsr == null ? 'unknown' : u.dsr.toFixed(2)}; ${u.attempts_total ?? '?'} variants tried in all`,
    reasons: Array.isArray(c.reasons_to_reject) ? c.reasons_to_reject : [],
    canDecide: c.status === 'CANDIDATE',
  };
}

/** A version in force: what it applies, who approved it when, what the live paper record says since. */
export function configRow(c) {
  const a = c.applies || {}, m = c.measured_live || {};
  const live = m.mean_net_r == null ? `live since: ${m.sample || 'not measured yet'}` : `live since: ${r(m.mean_net_r)} per idea over ${m.closed} ideas`;
  return {
    id: `${c.family}-${c.side}`, family: c.family, side: c.side, title: `${name(c.family, c.side)} · version ${c.version}`,
    applies: a.candidate_id ? changeWords(a.changed) : 'the rule in force (the config files)',
    who: `${c.action === 'ROLLED_BACK' ? 'Rolled back' : 'Approved'} ${String(c.set_at || '').slice(0, 16).replace('T', ' ')} by ${c.by || 'the owner'}`,
    measured: a.candidate_id ? `Expected ${r(c.expected_r)}; ${live}` : live,
    canRollBack: Boolean(c.can_roll_back),
  };
}

/** The card: state, the night line, the report lines, the drift flags, candidates and versions in force. */
export function researchLoopModel(body, isError = false) {
  if (isError) return {state: 'na', reason: 'Research loop unreadable'};
  if (!body) return {state: 'loading'};
  const candidates = (body.candidates || []).map(candidateRow);
  const configs = (body.configs || []).map(configRow);
  if (body.status !== 'OK') return {state: 'empty', reason: body.reason || 'The research loop has not run yet', candidates, configs};
  const steps = (body.steps || []).map(s => `${s.name} ${String(s.state || '').toLowerCase()}`).join(' · ');
  const drift = (body.drift?.rows || []).filter(x => x.significant).map(x => x.sentence);
  return {
    state: 'ok', night: `Night of ${body.session}: ${steps || 'no step recorded'}`,
    failed: (body.steps || []).some(s => s.state === 'FAILED'),
    lines: body.report?.lines || [], drift, driftHeadline: body.drift?.headline || null,
    candidates, configs, waiting: candidates.filter(c => c.canDecide).length,
    liveCards: body.live_cards, ownerOnly: body.owner_only,
  };
}

/** POST paths of the owner's actions (owner only: the web proxy refuses a viewer, decisions refuse an unmarked write). */
export const approvePath = id => `${RESEARCH_LOOP_PATH}/candidates/${encodeURIComponent(id)}/approve`;
export const rejectPath = id => `${RESEARCH_LOOP_PATH}/candidates/${encodeURIComponent(id)}/reject`;
export const rollbackPath = (family, side) => `${RESEARCH_LOOP_PATH}/configs/${encodeURIComponent(family)}/${encodeURIComponent(side)}/rollback`;
