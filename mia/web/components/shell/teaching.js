import {createLearnPreference} from '../ui/learn-preference';

// T-394 teaching for the shell (review must-fix 8): a "why?" for each strip pill. Every market fact is printed from
// mia/config (session_schedule.yaml with its NSE circulars, market_calendar.json, risk.yaml, ideas.yaml,
// broker_rules.yaml) or from the source named next to it; nothing here is a new rule.
// Sources: docs/audit/2026-10/RULES-VERIFICATION.md (R-20, R-24, R-38, R-39); NSE/CMTR/74466, NSE/FAOP/74467,
// NSE/CMTR/73362 section 6.5 (closing auction, index frozen); NSE/FAOP/71777 (2026 holidays);
// kite.trade/docs/connect/v3/user/ (token expiry 06:00, read 8 Oct 2026).
import {hmText} from '../dashboard/schedule';
import {KITE_TOKEN} from '@/lib/kite-token';

const at = (v) => (v === null || v === undefined ? '?' : hmText(v));

/** "why?" for the phase pill, with the boundaries of today's schedule era. */
export function phaseWhy(phase, config) {
  const t = phase?.times || {};
  const base = 'The phase comes from the Orchestrator\'s exchange calendar (mia/config/session_schedule.yaml, NSE circulars '
    + 'CMTR/74466 and FAOP/74467; holidays from market_calendar.json, NSE/FAOP/71777). The browser clock is used only for the '
    + 'countdown. If the calendar cannot be read the strip says NO CALENDAR: no new alerts, never "open".';
  switch (phase?.id) {
    case 'EARLY':
      return `${base} Before the pre-open (${at(t.preopen?.[0])}): yesterday's Kite token ended at ${KITE_TOKEN.expiresAt}; log in on the live PC so the start-of-day cash can be read.`;
    case 'PREOPEN':
      return `${base} Pre-open ${at(t.preopen?.[0])}–${at(t.open)} for stocks; the F&O pre-open runs ${at(t.foPreopen?.[0])}–${at(t.foPreopen?.[1])}. Continuous trading starts at ${at(t.open)}.`;
    case 'OPENING':
      return `${base} For the first ${t.openingMinutes ?? '?'} minutes after the open no new entries are taken (risk.yaml session_rules.opening_session_no_trade_minutes) and new idea alerts are collected quietly (alerts.yaml opening_quiet). CRITICAL alerts on held trades are unaffected.`;
    case 'SESSION':
    case 'LASTHOUR':
      return `${base} Entries to ${at(t.lastEntry)}, when the index and the stocks with derivatives stop continuous trading and the spot the levels use freezes (NSE/CMTR/73362). Stocks with derivatives stop continuous trading at ${at(t.auction?.[0])} for the closing auction; F&O trades to ${at(t.foCont?.[1])}.`;
    case 'AUCTION':
    case 'POSTAUCTION':
      return auctionWhy(phase, config);
    case 'HOLIDAY':
      return `${base} Today is an exchange holiday (market_calendar.json). The next session is the next day the calendar lists as open.`;
    case 'CLOSED':
      return `${base} The market is closed. F&O closed at ${at(t.foCont?.[1])}; the official index close is known at ${at(t.indexCloseKnown)}.`;
    default:
      return `${base} Reason: ${phase?.reason || 'unknown'}.`;
  }
}

export function auctionWhy(phase, config) {
  const t = phase?.times || {};
  const mis = config?.facts?.misFo;
  return `Closing auction ${at(t.auction?.[0])}–${at(t.auction?.[1])}: stocks with derivatives stop continuous trading, so their `
    + `last price stops, and the published index (computed from those prices) is frozen until the official close is known at `
    + `${at(t.indexCloseKnown)} (NSE/CMTR/73362 section 6.5; RULES-VERIFICATION R-39). Spot-derived values after ${at(t.auction?.[0])} `
    + `are stale by design. Options keep trading to ${at(t.foCont?.[1])}.`
    + (mis ? ` Zerodha squares off F&O MIS positions at about ${mis} (broker_rules.yaml, R-38).` : '');
}

export function quoteWhy(staleSeconds) {
  return 'Counted from the oldest index quote\'s own timestamp (Kite data via the Insight data service), and it keeps counting '
    + 'between polls: a newest quote would hide a stale one. '
    + (Number.isFinite(staleSeconds) ? `STALE once it passes ${staleSeconds} s (ideas.yaml monitoring.quote_stale_seconds). ` : 'The stale limit could not be read. ')
    + 'During the closing auction a frozen quote is expected and reads "frozen (auction)", not STALE.';
}

export const WHY = {
  kite: `The Kite access token expires at ${KITE_TOKEN.expiresAt} the next day (${KITE_TOKEN.source}). Kite allows one session per `
    + 'API key, so log in on the live PC only: the dev PC never logs in, because a login there would log the live PC out.',
  mode: 'SHADOW: signals are recorded and analysed; nothing is traded. MarketMind never places, '
    + 'modifies or cancels an order. It cannot be changed from a page.',
  readOnly: 'MarketMind provides decision support only. Approval and settings changes follow their server-side validation rules; '
    + 'the private Tailscale connection gives the same app access as the local PC.',
  data: 'Market data comes from Kite through the market-data service of MIA (the one source). The age is when this page last heard from the server; a stopped Kite stream reads "No feed".',
};

export const TOUR = [
  ['Header', 'The eight pages, the tabs of this page, the IST clock (hover: when the data was last refreshed), Refresh and this ? menu.'],
  ['Market & status panel', 'Top right, on every page: the session and time left, SHADOW, Kite, the data age, your open risk at the stops (never P&L) and the index prices with their ages.'],
  ['Kite', `Whether Kite is logged in. The token ends at ${KITE_TOKEN.expiresAt} every day; log in on the live PC.`],
  ['Alert box', 'Under the panel: what needs you, newest first, a stop on your money pinned on top. Seen moves an alert to Seen today.'],
  ['Mode', 'SHADOW, no orders: read-only on purpose. It never changes from a browser.'],
];

export const LEARN_KEY = 'mia.shell.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
