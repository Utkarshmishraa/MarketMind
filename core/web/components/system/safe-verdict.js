// Owner 12 Nov 2026 ("make sure the user wins money"): System › Health's one answer at the top, "Safe to trade?", with
// its reasons. T-3509: a readiness stage that needs fixing now (the staged view) answers No first. The answer is the server's readiness verdict (header.readiness through lib/readiness.ts readinessWords,
// the header chip's own words); the reasons are the Health items that are not fine (./health-summary.js), act-now first,
// then the trading-readiness items to watch. Nothing is re-judged here. Advisory: it never blocks a trade. Pure.
import {readinessWords} from '@/lib/readiness';
import {HEALTH_AREAS} from './health-summary';

const TRADING = new Set(HEALTH_AREAS.find(a => a.id === 'trading')?.items || []);
const REASONS_MAX = 4;

/** The staged readiness's stop (T-3509, the server's `readiness` part body): a reason when a stage is not ready. */
function stageReason(stages) {
  const o = stages?.overall;
  if (!o || o.ready || !o.blocked_by) return null;
  const s = (stages.stages || []).find(x => x.id === o.blocked_by);
  return s ? {id: 'stages', text: `${s.title}: ${s.glance}`, todo: s.words || null, act: s.level === 'act'} : null;
}

/** -> {word, tone, reasons: [{id, text, todo}], more} from the healthSummary() result and (T-3509) the staged
 * readiness body: a stage that needs fixing now makes the answer "No: fix first", with that stage as the first reason. */
export function safeVerdict(summary, stages = null) {
  const items = Array.isArray(summary?.items) ? summary.items : [];
  const v = readinessWords(summary?.board?.header?.readiness);
  const act = items.filter(x => x.urgency === 'act');
  const watch = items.filter(x => x.urgency === 'watch' && TRADING.has(x.id));
  const reason = x => (x.id === 'stages' ? {id: x.id, text: x.text, todo: x.todo}
    : {id: x.id, text: `${x.title}: ${x.state}`, todo: x.todo || null});
  const stop = stageReason(stages);
  const extra = stop ? [stop] : [];
  let word, tone, list;
  if (stop?.act) { word = 'No: fix first'; tone = 'crit'; list = [stop, ...act, ...watch]; }
  else if (v.state === 'unknown') { word = 'Not known: check before you trade'; tone = 'act'; list = [...extra, ...act, ...watch]; }
  else if (v.state === 'fix' || act.some(x => TRADING.has(x.id))) { word = 'No: fix first'; tone = 'crit'; list = [...extra, ...act, ...watch]; }
  else if (act.length || watch.length) { word = 'Yes, with care'; tone = 'act'; list = [...extra, ...act, ...watch]; }
  else if (stop) { word = 'Yes, with care'; tone = 'act'; list = [stop]; }
  else { word = 'Yes'; tone = 'ok'; list = []; }
  const reasons = list.slice(0, REASONS_MAX).map(reason);
  return {word, tone, reasons, more: Math.max(0, list.length - REASONS_MAX),
    note: list.length ? '' : 'Kite login, ban list, calendar and today’s data are all fine.'};
}
