// Owner 8 Nov 2026 (Trades rebuild): today and week totals of your trades, as the KPI strip shows them. The trades
// service computes them once (core/trades/view_parts.py totals, in the Trades page's one view read); this one small
// module says them in words for every page that shows them, so no page works them out again. Formatting only: no sum,
// no rule. Decision support only: nothing here places, modifies or cancels an order.
import {kpiMoney} from '@/lib/ui-core/money.js';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const MONEY_RULES = [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}];

/** The (?) text of each tile: what it is, where it comes from, what red means (T-2567: one map, one text a tile). */
export const TRADES_KPI_HELP = Object.freeze({
  today: 'Your profit or loss today after charges, from your Kite fills: closed trades plus open positions. Red means a loss so far today.',
  open: 'What your open positions make now, from the price shown on each. Red means they are below your entry in total.',
  week: 'Your trades closed since Monday, after charges, from your Kite fills; open positions are apart. Red means a loss this week.',
});

/** "3 trades · 2 won · 1 lost" (the counts the service sent). */
export function tradesWords(t = {}) {
  if (!isNum(t.trades)) return '';
  return [count(t.trades, 'trade'), isNum(t.won) ? `${t.won} won` : '', isNum(t.lost) ? `${t.lost} lost` : '']
    .filter(Boolean).join(' · ');
}

/** The totals part as KPI items (components/ui/KpiStrip). `part` = view.parts.totals; null while it is read. */
export function totalsKpis(part, {loading = false, builtAt = null} = {}) {
  const tile = (id, label, value, extra = {}) => ({id, label, help: TRADES_KPI_HELP[id], value: isNum(value) ? kpiMoney(value, {sign: true}) : null,
    numeric: isNum(value) ? value : null, changeKind: 'money', rules: MONEY_RULES, asOf: builtAt, ...extra});
  if (!part || part.state === 'unreadable') {
    const reason = part?.reason || (loading ? undefined : 'Not read yet.');
    return [tile('today', 'Net today', null, {loading, reason}), tile('open', 'Open P&L', null, {loading, reason}),
      tile('week', 'Net this week', null, {loading, reason})];
  }
  // T-3419 (owner 12 Nov 2026): Both = each Kite account's own three tiles, side by side, named; never one mixed total
  if (Array.isArray(part.accounts)) return part.accounts.flatMap(block => accountTiles(tile, block, ` · ${block.account?.label || ''}`));
  return accountTiles(tile, part, '');
}

/** One account's three tiles (net today, open P&L, net this week); `scope` names the account under Both. */
function accountTiles(tile, block, scope) {
  const {today = {}, week = {}} = block;
  const closed = today.is_today === false;
  const id = k => (scope ? `${k}-${block.account?.letter || block.account?.id}` : k);
  return [
    tile(id('today'), (closed ? `Net · ${today.label}` : 'Net today') + scope, today.net, {help: TRADES_KPI_HELP.today,
      change: tradesWords(today), stale: today.word === 'stale', closed, reason: isNum(today.net) ? undefined : today.help || 'Not known yet.'}),
    tile(id('open'), `Open P&L${scope}`, today.open, {help: TRADES_KPI_HELP.open, closed,
      reason: isNum(today.open) ? undefined : 'A position has no price yet.'}),
    tile(id('week'), `Net this week${scope}`, week.net, {help: TRADES_KPI_HELP.week, change: tradesWords(week), closed,
      reason: isNum(week.net) ? undefined : week.help || 'Not known yet.'}),
  ];
}
