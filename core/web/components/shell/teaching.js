// T-394 teaching for the shell (review must-fix 8): a "why?" for each strip pill. Every market fact is printed from
// core/config (session_schedule.yaml with its NSE circulars, market_calendar.json, risk.yaml, ideas.yaml,
// broker_rules.yaml) or from the source named next to it; nothing here is a new rule.
// Sources: the October audit's rules matrix (R-20, R-24, R-38, R-39); NSE/CMTR/74466, NSE/FAOP/74467,
// NSE/CMTR/73362 section 6.5 (closing auction, index frozen); NSE/FAOP/71777 (2026 holidays);
// kite.trade/docs/connect/v3/user/ (token expiry 06:00, read 8 Oct 2026).
// T-3268 (owner 8 Nov): each text is one short line (label + numbers); the circulars stay named, file names do not.
import {hmText} from '@/lib/market-calendar';
import {KITE_TOKEN} from '@/lib/kite-state';

const at = (v) => (v === null || v === undefined ? '?' : hmText(v));

/** Where the phase comes from (one line; the browser clock only counts down). */
export const PHASE_SOURCE = 'Exchange calendar (NSE CMTR/74466, FAOP/74467, FAOP/71777) · no calendar = no new alerts.';

/** "why?" for the phase pill, with the boundaries of today's schedule era. */
export function phaseWhy(phase, config) {
  const t = phase?.times || {};
  switch (phase?.id) {
    case 'EARLY':
      return `Before pre-open ${at(t.preopen?.[0])} · Kite token ended ${KITE_TOKEN.expiresAt} · log in on the live PC. ${PHASE_SOURCE}`;
    case 'PREOPEN':
      return `Pre-open ${at(t.preopen?.[0])}–${at(t.open)} · F&O pre-open ${at(t.foPreopen?.[0])}–${at(t.foPreopen?.[1])} · trading from ${at(t.open)}. ${PHASE_SOURCE}`;
    case 'SESSION':
    case 'LASTHOUR':
      return `Entries to ${at(t.lastEntry)} · closing auction ${at(t.auction?.[0])} (spot freezes) · F&O to ${at(t.foCont?.[1])}. ${PHASE_SOURCE}`;
    case 'AUCTION':
    case 'POSTAUCTION':
      return auctionWhy(phase, config);
    case 'HOLIDAY':
      return `Exchange holiday · next session: the next open day. ${PHASE_SOURCE}`;
    case 'CLOSED':
      return `Closed · F&O closed ${at(t.foCont?.[1])} · index close known ${at(t.indexCloseKnown)}. ${PHASE_SOURCE}`;
    default:
      return `Phase unknown: ${phase?.reason || 'unknown'}. ${PHASE_SOURCE}`;
  }
}

export function auctionWhy(phase, config) {
  const t = phase?.times || {};
  // T-2180: on a special session only that day's cited time (server facts.misToday); none = the sentence is left out
  const day = config?.facts?.misToday;
  const mis = day?.special ? (day.evidence?.length ? day.fo : null) : config?.facts?.misFo;
  return `Closing auction ${at(t.auction?.[0])}–${at(t.auction?.[1])} · index frozen to ${at(t.indexCloseKnown)} `
    + `(NSE/CMTR/73362 section 6.5) · options trade to ${at(t.foCont?.[1])}.`
    + (mis ? ` Zerodha squares off F&O MIS at about ${mis}.` : '');
}

export function quoteWhy(staleSeconds) {
  return 'Age of the oldest index quote · '
    + (Number.isFinite(staleSeconds) ? `stale after ${staleSeconds} s` : 'stale limit could not be read')
    + ' · frozen in the closing auction.';
}

export const WHY = {
  kite: `Token ends ${KITE_TOKEN.expiresAt} next day (Kite docs, read ${KITE_TOKEN.read}) · one session per key: log in on the live PC only.`,
  data: 'From Kite via market data · prices: oldest index quote age · capture: the session recorder.',
};

export const TOUR = [
  ['Header', 'Pages, this page’s tabs, IST clock (hover: last refresh), Refresh and this ? menu.'],
  ['Market & status strip', 'Every page: session, Kite, prices, capture, Ready, open risk at stops, alerts, index prices.'],
  ['Kite', `Logged in or not · token ends ${KITE_TOKEN.expiresAt} daily · log in on the live PC.`],
  ['Alert box', 'What needs you, newest first; a stop on your money on top. Seen moves it to Seen today.'],
  ['Ready', 'Data and tools ready, or the first fix · opens System › Health · MarketMind places no orders.'],
];
