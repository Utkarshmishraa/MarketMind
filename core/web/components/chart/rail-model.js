// Charts rebuild (owner 8 Nov 2026): the left menu of the Charts page, pure. My trades first (your open legs, straight
// from the Tracker's positions read), then your manual watch list; the next session's lists and the research rules fired today
// follow (lib/chart-evening-lists), and the legs closed today last, folded. The Desk's own lanes stay in Ideas. No fetch, no clock.
import {contractLabel, isOptionTrade} from './model';
import {manualWatchKey} from '@/lib/chart-manual-watch';
import {withEveningLists} from '@/lib/chart-evening-lists';
import {ALL_INDICES} from './quick-contract';
import {istDateKey} from '@/lib/ist-format';
import {ownTradesFirst} from '@/lib/urgency';   // T-2196: My trades first, the one rule

export const MY_TRADES_ID = 'my-trades';
export const MANUAL_WATCH_ID = 'manual-watch';
export const CLOSED_TODAY_ID = 'closed-today';

const time = v => (Number.isFinite(Date.parse(v)) ? Date.parse(v) : 0);

/** One Tracker leg -> its menu row: the contract, then side, quantity and open / closed. */
export function tradeRow(leg) {
  const open = leg.status === 'OPEN';
  const qty = Math.abs(Number(leg.quantity) || 0);
  return {key: `trade:${leg.id}`, kind: 'trade', id: leg.id, symbol: leg.tradingsymbol, exchange: leg.exchange || null, label: contractLabel(leg),
    sub: [leg.side, qty ? `${qty.toLocaleString('en-IN')} qty` : '', open ? 'open' : 'closed'].filter(Boolean).join(' · '),
    option: isOptionTrade(leg)};
}

/** My trades: your open legs, newest first. */
export function myTradesSection(positions, {loading = false, error = ''} = {}) {
  const legs = Array.isArray(positions) ? positions : [];
  const open = legs.filter(p => p.status === 'OPEN').sort((a, b) => time(b.opened_at) - time(a.opened_at));
  const empty = error ? `Your trades could not be read (${error})` : loading ? 'Reading your trades…' : 'No open trade';
  return {id: MY_TRADES_ID, title: 'My trades', open: true, items: open.map(tradeRow), empty, error: Boolean(error), loading};
}

const leadLetters = v => String(v || '').toUpperCase().match(/^[A-Z&-]+/)?.[0] || '';

/** The underlying a chart is about: a stock or index chart its symbol; a contract chart (an F&O exchange) the letters its
 *  trading symbol starts with (NIFTY26N1125600CE -> NIFTY). */
export function chartUnderlying(view) {
  const sym = String(view?.underlying || view?.chartSymbol || '').toUpperCase();
  return view?.exchange && view.exchange !== 'NSE' && view.exchange !== 'BSE' ? leadLetters(sym) || sym : sym;
}

/** A chart with no position linked to it: your open legs on the same underlying, as menu rows (a click opens that
 *  contract's chart, the same as a My trades row). */
export function positionsOnUnderlying(view, positions) {
  const under = chartUnderlying(view);
  if (!under) return [];
  const legOf = p => String(p.underlying || '').toUpperCase() || (p.kind === 'EQUITY' ? String(p.tradingsymbol || '').toUpperCase() : leadLetters(p.tradingsymbol));
  return (Array.isArray(positions) ? positions : []).filter(p => p.status === 'OPEN' && legOf(p) === under)
    .sort((a, b) => time(b.opened_at) - time(a.opened_at)).map(tradeRow);
}

/** The legs closed today (the positions read lists them), folded at the end of the menu so their arrival moves nothing. */
export function closedTodaySection(positions, {today = null} = {}) {
  const legs = Array.isArray(positions) ? positions : [];
  const shut = legs.filter(p => p.status === 'CLOSED' && (!today || istDateKey(new Date(time(p.closed_at))) === today))
    .sort((a, b) => time(b.closed_at) - time(a.closed_at));
  return {id: CLOSED_TODAY_ID, title: 'Closed today', open: false, items: shut.map(tradeRow), empty: 'No trade closed today'};
}

export function watchSection(items) {
  return {id: MANUAL_WATCH_ID, title: 'Manual watch', open: true, empty: 'Nothing saved yet',
    items: (items || []).map(item => ({...item, kind: 'watch', selection: item, key: manualWatchKey(item)}))};
}

/** The whole menu: My trades, Manual watch, the provisional and evening lists, Next up, Research signals (the last session's research rules that fired),
 *  then Closed today (folded). */
export function railSections({positions, positionsLoading = false, positionsError = '', today = null, watch = [], plan, planError = false, loop, loopError = false,
  live = null, sectorOf = null, nextUp = null, nextUpError = false}) {
  return ownTradesFirst('chart', [...withEveningLists([myTradesSection(positions, {loading: positionsLoading, error: positionsError}), watchSection(watch)],
    {plan, planError, loop, loopError, live, sectorOf, nextUp, nextUpError, today}), closedTodaySection(positions, {today})]);
}

/** The chart a menu row or an index button opens (a trade its leg; a saved or listed row its chart; an index itself). */
export function railSelection(it) {
  if (!it) return null;
  // a trade keeps its contract, so the chart opens at once (its leg's lines join when the positions answer)
  if (it.kind === 'trade') return {kind: 'trade', id: it.id, key: it.key, symbol: it.symbol, label: it.label, ...(it.exchange ? {exchange: it.exchange} : {})};
  if (it.kind === 'watch' || it.kind === 'list') return {...it.selection, key: it.key};
  return {kind: 'index', symbol: it.symbol, key: it.key};
}

/** The index buttons above the chart (same keys as a menu row, so the chosen one is marked). */
export function indexPicks() {
  return ALL_INDICES.map(i => ({key: `index:${i.symbol}`, kind: 'index', symbol: i.symbol, label: i.label}));
}

/** The key of the chosen chart (a menu row's key, a trade's, else its index). */
export function selectionKey(selection) {
  if (!selection) return '';
  return selection.key || (selection.kind === 'trade' ? `trade:${selection.id}` : `${selection.kind === 'index' ? 'index' : 'stock'}:${selection.symbol}`);
}
