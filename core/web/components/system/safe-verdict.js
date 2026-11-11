// Owner 12 Nov 2026 ("make sure the user wins money"): System › Health's one answer at the top, "Safe to trade?", with
// its reasons. The answer is the server's readiness verdict (header.readiness through lib/readiness.js readinessWords,
// the header chip's own words); the reasons are the Health items that are not fine (./health-summary.js), act-now first,
// then the trading-readiness items to watch. Nothing is re-judged here. Advisory: it never blocks a trade. Pure.
import {readinessWords} from '@/lib/readiness';
import {HEALTH_AREAS} from './health-summary';

const TRADING = new Set(HEALTH_AREAS.find(a => a.id === 'trading')?.items || []);
const REASONS_MAX = 4;

/** -> {word, tone, reasons: [{id, text, todo}], more} from the healthSummary() result. */
export function safeVerdict(summary) {
  const items = Array.isArray(summary?.items) ? summary.items : [];
  const v = readinessWords(summary?.board?.header?.readiness);
  const act = items.filter(x => x.urgency === 'act');
  const watch = items.filter(x => x.urgency === 'watch' && TRADING.has(x.id));
  const reason = x => ({id: x.id, text: `${x.title}: ${x.state}`, todo: x.todo || null});
  let word, tone, list;
  if (v.state === 'unknown') { word = 'Not known: check before you trade'; tone = 'act'; list = [...act, ...watch]; }
  else if (v.state === 'fix' || act.some(x => TRADING.has(x.id))) { word = 'No: fix first'; tone = 'crit'; list = [...act, ...watch]; }
  else if (act.length || watch.length) { word = 'Yes, with care'; tone = 'act'; list = [...act, ...watch]; }
  else { word = 'Yes'; tone = 'ok'; list = []; }
  const reasons = list.slice(0, REASONS_MAX).map(reason);
  return {word, tone, reasons, more: Math.max(0, list.length - REASONS_MAX),
    note: list.length ? '' : 'Kite login, ban list, calendar and today’s data are all fine.'};
}
