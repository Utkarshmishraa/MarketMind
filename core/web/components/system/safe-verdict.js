// Owner 12 Nov 2026 ("make sure the user wins money"): System › Health's one answer at the top, "Safe to trade?", with
// its reasons. T-3961: the answer is the page's one verdict (./health-summary.js healthVerdict: the server's readiness
// verdict, the staged readiness's stop and the Health items that are not fine), which the Ready to trade tile and the
// Session stages card word too; here it is only put in this card's words, with its reasons, the stage first, then
// act-now, then the trading-readiness items to watch. Nothing is re-judged here. Advisory: it never blocks a trade. Pure.
import {healthVerdict} from './health-summary';

const REASONS_MAX = 4;
const WORDS = Object.freeze({
  no: {word: 'No: fix first', tone: 'crit'},
  unknown: {word: 'Not known: check before you trade', tone: 'act'},
  care: {word: 'Yes, with care', tone: 'act'},
  yes: {word: 'Yes', tone: 'ok'},
});

/** -> {word, tone, reasons: [{id, text, todo}], more} from the healthSummary() result and (T-3509) the staged
 * readiness body: a stage that needs fixing now makes the answer "No: fix first", with that stage as the first reason. */
export function safeVerdict(summary, stages = null) {
  const v = healthVerdict(summary, stages);
  const reason = x => (String(x.id).startsWith('stage') ? {id: x.id, text: x.text, todo: x.todo}
    : {id: x.id, text: `${x.title}: ${x.state}`, todo: x.todo || null});
  const reasons = v.list.slice(0, REASONS_MAX).map(reason);
  return {...WORDS[v.state], reasons, more: Math.max(0, v.list.length - REASONS_MAX),
    note: v.list.length ? '' : 'Kite login, ban list, calendar and today’s data are all fine.'};
}
