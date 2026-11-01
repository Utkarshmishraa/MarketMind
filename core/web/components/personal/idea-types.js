// T-2512: Trades › History "Results by idea type". The Tracker records which idea each of your trades came from
// (trades/idea_match.py) and sends the net per idea type with the analytics read (`by_idea_type`, the same net basis as
// the Performance figures). This only names and formats the rows: no maths of its own, unknown stays unknown.
import {familyName} from '../backtesting/model.js';
import {percentOf, sentenceMoney} from '@/lib/ui-core/money.js';

export const OWN_CALL = 'Own call';
const OWN_CALL_NOTE = 'no idea on that contract and side shortly before you bought or sold';

/** The card's rows and lines from the analytics body's `by_idea_type` (null while it is not read yet). */
export function ideaTypeRows(byIdeaType) {
  if (!byIdeaType || !Array.isArray(byIdeaType.rows)) return null;
  const rows = byIdeaType.rows.map(r => {
    const own = r.kind === 'OWN_CALL';
    const name = own ? OWN_CALL : r.idea_type ? familyName(r.idea_type) : 'Idea, type not recorded';
    const net = r.net_pnl == null ? 'unknown' : sentenceMoney(r.net_pnl, {sign: true});
    return {key: own ? 'own-call' : `idea-${r.idea_type || 'unknown'}`, name, own, note: own ? OWN_CALL_NOTE : '',
      trades: r.trades, won: `${r.wins} of ${r.trades}`, net,
      tone: r.net_pnl == null || r.net_pnl === 0 ? undefined : r.net_pnl > 0 ? 'up' : 'down',
      unpriced: r.n_unpriced ? `${r.n_unpriced} without a known result` : ''};
  });
  const pending = Number(byIdeaType.not_checked) || 0;
  // T-993 part 5: the scoreboard pair, the server's sums of the same groups (`scoreboard`; win rate and per-trade net
  // over the trades with a known result). Formatting only.
  const scoreboard = (Array.isArray(byIdeaType.scoreboard) ? byIdeaType.scoreboard : []).map(s => {
    const own = s.kind === 'OWN_CALL';
    return {key: own ? 'score-own' : 'score-ideas', name: own ? 'Your own calls' : 'From MarketMind ideas', own,
      trades: s.trades, winRate: percentOf(s.win_rate_pct == null ? null : s.win_rate_pct / 100),
      net: s.net_pnl == null ? 'unknown' : sentenceMoney(s.net_pnl, {sign: true}),
      perTrade: s.avg_net == null ? 'unknown' : sentenceMoney(s.avg_net, {sign: true}),
      tone: s.net_pnl == null || s.net_pnl === 0 ? undefined : s.net_pnl > 0 ? 'up' : 'down'};
  });
  return {rows, scoreboard, empty: !rows.length,
    pendingLine: pending ? `${pending} trade${pending === 1 ? '' : 's'} not matched to the ideas yet` : ''};
}
