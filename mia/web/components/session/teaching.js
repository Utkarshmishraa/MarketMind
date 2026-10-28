import {createLearnPreference} from '../ui/learn-preference';

// T-396 teaching layer, written for THIS page (checklist terms, review should-fix): why each check exists and what
// breaks without it. Learn mode is OFF until the user turns it on (remembered per browser, a convenience only). The
// tour never starts by itself: it is offered as a button.

export const LEARN = {
  kite: 'A stored token can be dead; only a call proves it. From 06:00 the first job of the day is to log in on the live PC.',
  ban: 'Indices are exempt from the ban. A stock enters the F&O ban when its delta-adjusted (FutEq) open interest reaches 95% of MWPL; it leaves below 80%. No fresh F&O position is taken while banned, so an unknown list fails closed.',
  cal: 'A holiday Tuesday moves that weekly expiry to the previous trading day. On an expiry day no fresh entry is taken on the expiring contract.',
  data: 'UNKNOWN before the open is not a failure: quotes and the option chain only exist once the market is open.',
  risk: 'These are facts from Kite and your open positions, each with its read time. MIA sets no personal risk percent or budget.',
  services: 'Up is not the same as fresh. A service can answer while serving yesterday\'s data.',
  mode: 'These are read-only on purpose. They change on the machine only, never from a browser or a phone.',
  rec: 'The recorder reads the inbox only; if it stops, only the evening review loses timing evidence.',
};

export const GLOSSARY = [
  ['Ban period / MWPL', 'A stock enters the F&O ban when its open interest crosses 95% of the market-wide position limit; no fresh F&O positions until it falls below 80%.', 'Banned stocks fail the no-new-position check (cannot be overridden); indices are exempt; the morning list is based on the current file.', 'SEBI framework; risk settings; market events'],
  ['Kite token expiry', 'The Kite access token expires at 06:00 the next day.', 'From 06:00 the Kite check FAILs until you log in on the live PC.', 'kite.trade/docs/connect/v3/user/'],
  ['Profile call', 'A real API call to Kite that proves the token works.', 'The Kite check uses a live call made by the MarketMind server, not just the stored token.', 'MarketMind server status check'],
  ['Start-of-day cash', 'The Kite opening balance read at or after the pre-open.', 'The capital base = it, less collateral while the relation is not verified yet; a fact from Kite, frozen for the day.', 'Kite account risk read · section 4.1'],
  ['Data freshness', 'Whether today\'s instruments, calendar and candles are loaded.', 'Services can be up with yesterday\'s data; Data health checks the data itself.', 'MarketMind service checks'],
  ['Read-only on purpose', 'A setting that changes only on the machine, never from a browser.', 'Safe defaults: watch-only mode, signal engine watches only.', 'MarketMind safety defaults'],
  ['Expiry holiday shift', 'An expiry that falls on a holiday moves to the previous trading day.', 'The calendar check names the holiday and the next session after it.', 'NSE expiry notice; exchange calendar'],
  ['Trading days to expiry', 'Counted from the exchange calendar, including today and the expiry day.', 'The settings count calendar days, so the two numbers can differ.', 'MarketMind expiry check'],
];

export const TOUR = [
  ['Machine and phase', 'Which machine this is (from the environment) and where the morning routine stands; checks go live at 06:00 on a trading day.'],
  ['Checks', 'Eight checks read from the system, each with its time. FAIL says what stops today and how to fix it; UNKNOWN before the open is not a failure.'],
  ['Ban list', 'Fetched from NSE automatically by the timer; paste is a fallback that refuses a list for any other date.'],
  ['Account facts and controls', 'Today\'s Kite base and cash with their read times and the open risk at the stops, then every control row with who can change it. The engine mode never changes from a browser; MarketMind never places orders.'],
];

export const LEARN_KEY = 'mia.session.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
