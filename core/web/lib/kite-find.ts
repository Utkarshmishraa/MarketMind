// T-3826 (owner 17 Nov 2026: "bse nov 4000 ce no able to find on kite app"): how a contract on a card is found in the
// Kite app in one step. Pure; nothing here talks to Kite, and nothing here places, modifies or cancels an order.
//
// Primary source (D-004): Zerodha Support, "How to add instruments to the marketwatch?",
//   https://support.zerodha.com/category/trading-and-markets/general-kite/kite-mw/articles/how-do-i-add-nifty-and-banknifty-options-to-my-market-watch
//   (retrieved 2026-11-17; the page carries no date). It says: search "the trading symbol followed by a space and then
//   the strike price followed by CE or PE" (its example: "Nifty 17000 CE"), the weekly and monthly contracts of that
//   strike are then listed, and the monthly contract shows only the month name and the strike ("BSE NOV 4000 CE").
// So the text copied for Kite's search is "<UNDERLYING> <STRIKE> <CE|PE>" and the trader picks the expiry the card
// names from that list. NOT VERIFIED from a Zerodha source: whether Kite's search takes the full trading code
// ("BSE26NOV4000CE"), and how Kite names a weekly contract ("17th w NOV" is this app's own rule, lib/personal-trades.js).
// A link that opens one contract in the Kite web app is not documented there either: "Open Kite" opens Kite and the
// search text is already on the clipboard.
import {istDateWeekday} from './ist-format.js';
import {formatStrike, kiteDisplayName, kiteSymbol, parseTradingsymbol} from './personal-trades.js';

export const KITE_SEARCH_SOURCE = Object.freeze({
  url: 'https://support.zerodha.com/category/trading-and-markets/general-kite/kite-mw/articles/how-do-i-add-nifty-and-banknifty-options-to-my-market-watch',
  title: 'How to add instruments to the marketwatch?', retrieved: '2026-11-17'});
export const KITE_URL = 'https://kite.zerodha.com/';

/**
 * -> {search, code, name, segment, expiry} for one contract, or null without a trading code.
 *   search   the text Kite's search finds (verified form above): "BSE 4000 CE"; a future or a stock: its code
 *   code     the exact trading code ("BSE26NOV4000CE"); Kite's search of it is not verified
 *   name     the card's display name ("BSE NOV 4000 CE")
 *   segment  the exchange segment as served ("NFO", "BFO", "NSE"), '' when not served
 *   expiry   "Expiry Mon 23 Nov" from the served expiry date, '' when not served
 * `c` = {tradingsymbol, exchange, expiry (ISO date), strike, optionType, underlying} (the idea's served chart block).
 */
export type KiteFindInput = {tradingsymbol?: string; contract?: string; exchange?: string; expiry?: string | null;
  strike?: number | string | null; optionType?: string; underlying?: string};
export type KiteFind = {search: string; code: string; name: string; segment: string; expiry: string};
export function kiteFind(c: KiteFindInput = {}): KiteFind | null {
  const code = kiteSymbol(c.tradingsymbol || c.contract);
  if (!code) return null;
  const parsed = parseTradingsymbol(code, c.underlying);
  const side = String(c.optionType || parsed?.option_type || '').toUpperCase();
  const strike = Number.isFinite(Number(c.strike)) && c.strike !== null && c.strike !== '' ? Number(c.strike) : parsed?.strike;
  const under = String(c.underlying || parsed?.underlying || '').trim().toUpperCase();
  const option = (side === 'CE' || side === 'PE') && under && Number.isFinite(strike);
  const day = c.expiry ? istDateWeekday(`${String(c.expiry).slice(0, 10)}T12:00:00+05:30`) : '';
  return {search: option ? `${under} ${formatStrike(strike)} ${side}` : code, code,
    name: kiteDisplayName({tradingsymbol: code, underlying: under || undefined, expiry: c.expiry || undefined}),
    segment: String(c.exchange || '').toUpperCase(), expiry: day ? `Expiry ${day}` : ''};
}
