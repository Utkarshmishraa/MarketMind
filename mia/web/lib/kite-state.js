// T-2507 wave 1 (audit M1): the ONE Kite login state of the web app: the state, the login time, when the login ends and
// one plain word. The header chip (shell/market-panel.js) and the Kite tab
// (settings kiteTabView, System › Kite and accounts) read it and only choose their own sentence (T-2509 W: System › Health
// shows the server's kite item, mia/ideas/header_facts.py kite_item).
// Kite Connect: "The access token ... expires at 6 AM on the next day" (https://kite.trade/docs/connect/v3/user/, read
// 8 Oct 2026). A broker fact, not an exchange timing, so it is not in session_schedule.yaml. Pure; no imports beyond the
// calendar, so the shell reads it without shipping any page model. Decision support only: nothing here logs in.
import {hm, istNow} from './market-calendar.js';

export const KITE_TOKEN = Object.freeze({
  expiresAt: '06:00',
  url: 'https://kite.trade/docs/connect/v3/user/',
  read: '8 Oct 2026',
  source: 'kite.trade/docs/connect/v3/user/',
});

/** "06:00 tomorrow", or "06:00 today" before 06:00 IST (a login from yesterday still runs until 06:00 today). */
export function kiteValidUntil(now) {
  const clock = istNow(now);
  const end = hm(KITE_TOKEN.expiresAt);
  if (!clock || end === null) return `${KITE_TOKEN.expiresAt} the next day`;
  return clock.minutes < end ? `${KITE_TOKEN.expiresAt} today` : `${KITE_TOKEN.expiresAt} tomorrow`;
}

const WORD = Object.freeze({dev: 'Dev PC: no login', checking: 'Checking…', unreadable: 'Could not check', 'no-key': 'No key saved',
  connected: 'Logged in', unverified: 'Not verified', expired: 'Expired', 'logged-out': 'Logged out'});

/**
 * The Kite state from the server's Kite status body (GET /broker/kite/status: connected / tokenValid, hasApiKey,
 * tokenExpired, tokenUnverified, connectedSince). `kite` undefined = still reading, null = the read failed; `machine` =
 * 'live' | 'dev' | null (a dev PC never logs in: one session per API key would log the live PC out).
 * -> {state, word, since, expiresAt, validUntil}
 *   state: dev | checking | unreadable | no-key | connected | unverified | expired | logged-out
 */
export function kiteState({kite, machine = null, now = Date.now(), loading = false, error = ''} = {}) {
  const out = (state, extra = {}) => ({state, word: WORD[state], since: null, expiresAt: KITE_TOKEN.expiresAt, validUntil: null, ...extra});
  if (machine === 'dev') return out('dev');
  if (kite === undefined || (kite === null && loading && !error)) return out('checking');
  if (!kite) return out('unreadable');
  if (kite.hasApiKey === false) return out('no-key');
  const connected = kite.connected === true || (kite.connected === undefined && kite.tokenValid === true);
  if (connected && !kite.tokenExpired) return out('connected', {since: kite.connectedSince || null, validUntil: kiteValidUntil(now)});
  if (kite.tokenUnverified) return out('unverified');
  if (kite.tokenExpired) return out('expired');
  return out('logged-out');
}
