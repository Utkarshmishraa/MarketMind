// Charts rebuild (owner 8 Nov 2026): the left menu of the Charts page, pure. My trades first (your open legs, then the
// legs closed today, straight from the Tracker's positions read), then your manual watch list; tonight's list and the
// research rules fired today follow (./evening-lists). The Desk's own lanes stay on the Desk. No fetch, no clock.
import {contractLabel, isOptionTrade} from './model';
import {manualWatchKey} from './manual-watch';
import {withEveningLists} from './evening-lists';
import {INDICES} from './quick-contract';
import {istDateKey} from '@/lib/ist-format';
import {ownTradesFirst} from '@/lib/urgency';   // T-2196: My trades first, the one rule

export const MY_TRADES_ID = 'my-trades';
export const MANUAL_WATCH_ID = 'manual-watch';

const time = v => (Number.isFinite(Date.parse(v)) ? Date.parse(v) : 0);

/** One Tracker leg -> its menu row: the contract, then side, quantity and open / closed. */
export function tradeRow(leg) {
  const open = leg.status === 'OPEN';
  const qty = Math.abs(Number(leg.quantity) || 0);
  return {key: `trade:${leg.id}`, kind: 'trade', id: leg.id, symbol: leg.tradingsymbol, exchange: leg.exchange || null, label: contractLabel(leg),
    sub: [leg.side, qty ? `${qty.toLocaleString('en-IN')} qty` : '', open ? 'open' : 'closed'].filter(Boolean).join(' · '),
    option: isOptionTrade(leg)};
}

/** My trades: open legs newest first, then the legs closed today (the positions read lists today's closed legs). */
export function myTradesSection(positions, {loading = false, error = '', today = null} = {}) {
  const legs = Array.isArray(positions) ? positions : [];
  const open = legs.filter(p => p.status === 'OPEN').sort((a, b) => time(b.opened_at) - time(a.opened_at));
  const shut = legs.filter(p => p.status === 'CLOSED' && (!today || istDateKey(new Date(time(p.closed_at))) === today))
    .sort((a, b) => time(b.closed_at) - time(a.closed_at));
  const empty = error ? `Your trades could not be read (${error})` : loading ? 'Reading your trades…' : 'No trade today';
  return {id: MY_TRADES_ID, title: 'My trades', open: true, items: [...open, ...shut].map(tradeRow), empty, error: Boolean(error), loading};
}

export function watchSection(items) {
  return {id: MANUAL_WATCH_ID, title: 'Manual watch', open: true, empty: 'Nothing saved yet',
    items: (items || []).map(item => ({...item, kind: 'watch', selection: item, key: manualWatchKey(item)}))};
}

/** The whole menu: My trades, Manual watch, Tonight's list, Research rules fired today. */
export function railSections({positions, positionsLoading = false, positionsError = '', today = null, watch = [], plan, planError = false, loop, loopError = false}) {
  return ownTradesFirst('chart', withEveningLists([myTradesSection(positions, {loading: positionsLoading, error: positionsError, today}), watchSection(watch)],
    {plan, planError, loop, loopError}));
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
  return INDICES.map(i => ({key: `index:${i.symbol}`, kind: 'index', symbol: i.symbol, label: i.label}));
}

/** The key of the chosen chart (a menu row's key, a trade's, else its index). */
export function selectionKey(selection) {
  if (!selection) return '';
  return selection.key || (selection.kind === 'trade' ? `trade:${selection.id}` : `${selection.kind === 'index' ? 'index' : 'stock'}:${selection.symbol}`);
}
