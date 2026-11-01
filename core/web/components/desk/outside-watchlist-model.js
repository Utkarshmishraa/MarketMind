// T-2435 (owner 30 Oct 2026): the Desk's "Your watchlist (outside calls)" card in plain words. Pure: every number and
// word comes from GET outside-calls/watchlist (deskApi) (orchestrator/outside_watchlist.py); no maths here except
// formatting. OUTSIDE CALL: never a MarketMind idea, never Ready to take, never an order.
import {exactMoney, fixed, signedNumber} from '../../lib/ui-core/money.js';   // T-2507: the shared number formats
import {istStamp} from '../../lib/ist-format.js';
import {verdictView} from '../paper-ledger/outside-calls.js';

export const WATCHLIST_LABEL = 'OUTSIDE CALL — not a MarketMind idea, never an order';
export const STATE_WORDS = {WATCHING: 'Watching', BOUGHT: 'Bought', CLOSED: 'Closed', WITHDRAWN: 'Withdrawn'};
// T-2425: a call pasted by mistake is withdrawn: one append-only mark (server outside_calls.mark), never a delete
export const WITHDRAW_CONFIRM = 'Withdraw this call? Use this for a call pasted by mistake: it leaves your watchlist, is '
  + 'no longer followed on paper and is left out of every score. It stays in the history, marked withdrawn.';
const WITHDRAW = {mark: 'WITHDRAWN', label: 'Withdraw', confirm: WITHDRAW_CONFIRM};
/** Whether a card action may be sent: an action with a `confirm` question is sent only when `ask(question)` says yes. */
export const actionConfirmed = (action, ask) => !action?.confirm || Boolean(typeof ask === 'function' && ask(action.confirm));
const LEVEL_WORDS = {ENTRY: 'entry', STOP: 'stop'};
const levelWord = key => LEVEL_WORDS[key] || (/^T(\d)$/.test(key) ? `target ${key.slice(1)}` : String(key).toLowerCase());

/** "219 (2.0 away, +0.9%)" — how far a level is from the price now; "219" when there is no price. */
export function distanceText(d) {
  if (!d) return '';
  if (d.points === null || d.points === undefined) return fixed(d.level);
  if (d.points === 0) return `${fixed(d.level)} (at the price)`;
  const pct = d.pct === null || d.pct === undefined ? '' : `, ${signedNumber(d.pct, 1, '%')}`;
  return `${fixed(d.level)} (${fixed(Math.abs(d.points))} ${d.points > 0 ? 'above' : 'below'} the price${pct})`;
}

/** One watchlist card: {id, title, state, source, price, lines: [[label, text]], verdict, alerted, label, actions}. */
export function watchCardView(card) {
  const lines = [];
  const price = card.price === null || card.price === undefined ? null : fixed(card.price);
  const priceText = price === null ? `No price: ${card.price_note || card.not_watched || 'not read yet'}`
    : `${price} at ${istStamp(card.price_at) || 'time unknown'}${card.fresh ? '' : ` (${card.price_note || 'not a fresh live price'})`}`;
  lines.push(['Price', priceText]);
  if (card.entry) lines.push([card.entry_kind === 'BELOW' ? 'Entry below' : card.entry_kind === 'RANGE' ? 'Entry range top' : 'Entry above', distanceText(card.entry)]);
  if (card.stop) lines.push(['Stop', distanceText(card.stop)]);
  (card.targets || []).forEach((t, i) => lines.push([`Target ${i + 1}`, distanceText(t)]));
  if (!card.entry && !card.stop && !(card.targets || []).length) lines.push(['Levels', 'none given: price only, no level alerts']);
  if (card.alerted?.length) lines.push(['Alerted', card.alerted.map(levelWord).join(', ') + ' reached']);
  if (card.state === 'BOUGHT') {
    const p = card.position;
    lines.push(['Your Kite position', p ? `${p.status === 'OPEN' ? 'open' : String(p.status || '').toLowerCase()} ${p.quantity ?? ''} at ${fixed(p.avg_price)}, P&L ${exactMoney(p.pnl, {sign: true})}`.replace('  ', ' ')
      : (card.position_note || 'not found')]);
  }
  if (card.not_watched && price !== null) lines.push(['Live price', card.not_watched]);
  if (card.paper) lines.push(['Paper', 'not scored on paper (no entry, stop and target given)']);
  const open = card.state === 'WATCHING' || card.state === 'BOUGHT';
  return {id: card.call_id, title: card.contract, summary: card.summary, state: STATE_WORDS[card.state] || card.state,
    source: card.source, called: istStamp(card.called_at) || '', lines, verdict: verdictView(card.verdict),
    label: card.label || WATCHLIST_LABEL, tone: card.alerted?.includes('STOP') ? 'bad' : card.alerted?.length ? 'good' : undefined,
    actions: open ? [card.state === 'WATCHING' ? {mark: 'BOUGHT', label: 'I bought it'} : {mark: 'CLOSED', label: 'Closed'}, WITHDRAW] : []};
}

/** The card list plus the cap note (plain words). */
export function watchlistView(data) {
  if (!data) return null;
  return {cards: (data.cards || []).map(watchCardView), label: data.label || WATCHLIST_LABEL,
    capNote: data.capped ? `${data.capped} older ${data.capped === 1 ? 'call is' : 'calls are'} listed without a live price (${data.cap_reason || `only the newest ${data.cap} are followed live`})` : '',
    session: data.in_session ? 'Live in session: level alerts on' : 'Market closed: last prices with their time; no level alerts'};
}

/** The contract list of a search answer for the picker: [{value, label}]. */
export const contractOptions = items => (items || []).map(i => ({value: String(i.instrument_token), label: `${i.label} · lot ${i.lot_size ?? '?'}`, item: i}));
