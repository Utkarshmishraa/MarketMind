// T-1399: SIMULATED backends for the one shell (header, Market & status panel, Alert box). Every read the shell makes is
// answered here; anything else gets the safety net's 503 (support/test.ts). Fixed values shaped like the real payloads.
import {expect, type Page, type Request} from '@playwright/test';
import {BASE_URL} from './env';
import {CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH, rememberShellConfig} from './config-context';
import {SHELL_HEALTH_PATH, shellHealth} from '../../../lib/shell-health';

export const SHELL_NOW = new Date('2026-10-23T12:03:00+05:30');
const json = (body: unknown, headers: Record<string, string> = {}) => ({status: 200, contentType: 'application/json', headers, body: JSON.stringify(body)});
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();

export const indicesBody = ({ageMs = 7000, missing = false} = {}) => missing ? {status: 'UNAVAILABLE', detail: 'Kite session expired', indices: []} : ({
  status: 'OK', source: 'KITE_LIVE (SIMULATED)', orchestrator: {status: 'VALID', observed_at: iso(ageMs)},
  indices: [
    {symbol: 'NIFTY', last: 22687.65, change: -123.7, percent_change: -0.54, open: 22800, high: 22785, low: 22554.85, previous_close: 22811.35, timestamp: iso(ageMs)},
    {symbol: 'BANKNIFTY', last: 54925.7, change: -49.4, percent_change: -0.09, open: 55000, high: 55134.45, low: 54459.3, previous_close: 54975.1, timestamp: iso(ageMs)},
    {symbol: 'FINNIFTY', last: 24657.7, change: -34.5, percent_change: -0.14, timestamp: iso(ageMs)},
    {symbol: 'MIDCPNIFTY', last: 13315.2, change: -51.9, percent_change: -0.39, timestamp: iso(ageMs)},
  ],
  vix: {current: 15.76, change: 0.08, percent_change: 0.51}, breadth: {advances: 14, declines: 36, constituents_quoted: 50}});

/** T-2514: the server's kite item (core/ideas/header_facts.py kite_item) for the mocked Kite status: its one reading
 *  (`state`), level and words, as the server builds them. SIMULATED. */
function kiteReadinessItem(kite: Record<string, unknown> | null) {
  const state = !kite ? 'unknown' : kite.connected ? 'connected' : kite.hasCredentials === false ? 'unconfigured'
    : kite.tokenExpired ? 'expired' : kite.tokenUnverified ? 'unverified' : 'unknown';
  const [level, words] = {connected: ['info', 'Kite OK until 06:00'], expired: ['act', 'Kite login needed: the token has expired'],
    unconfigured: ['act', 'Kite not set up on this machine'], unverified: ['watch', 'Kite login not checked yet today'],
    unknown: ['watch', 'Kite state not known (no answer)']}[state] as [string, string];
  return {id: 'kite', title: 'Kite login', level, words, fix_href: '/system?view=kite', state,
    ...(state === 'connected' ? {valid_until: '2026-10-24T06:00:00+05:30'} : {})};
}

/** T-2509: the board with the server's two header facts (core/ideas/header_facts.py); all fine but the Kite item, which
 *  follows the mocked Kite status (T-2514). SIMULATED. */
const SHELL_BOARD = (kite: Record<string, unknown> | null) => {
  const item = kiteReadinessItem(kite);
  const fix = item.level === 'act';
  return {schema: 'mm.operations_board.v1', computed_at: iso(5000), header: {overall: 'OK', incidents_today: {count: 0},
    readiness: {state: fix ? 'FIX' : 'READY', count: fix ? 1 : 0, watch_count: item.level === 'watch' ? 1 : 0,
      worst: fix || item.level === 'watch' ? {id: 'kite', words: item.words, fix_href: item.fix_href} : null, items: [item]},
    data: {prices_age_seconds: 7, budget_seconds: 60, capture: 'OK', capture_reason: null, as_of: iso(5000), market_open: true}}};
};

export const RISK_DAY = {open_risk: 16394, realised_net: -42264, used: 58658, legs: [{name: 'A'}, {name: 'B'}, {name: 'C'}], unavailable: {}};

export const ALERTS_VIEW = {mode: 'live', as_of: iso(2000), view: 'alerts',
  alerts: [
    {event_id: 'i-bharti', alert_key: 'k-bharti', event_type: 'IDEA', tier: 'action', category: 'OPTION_IDEA', event_at: iso(20_000), idea_id: 'i-b', tradingsymbol: 'BHARTIARTL25NOV1880CE', symbol: 'BHARTIARTL', verification: {ready: false, text: 'Not verified: live checks have not finished yet'}},
    {event_id: 'e-stop', alert_key: 'k-stop', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', event_at: iso(40_000), position_id: 'p1', name: 'AXISBANK NOV 1200 PE (SIMULATED)', tradingsymbol: 'AXISBANK25NOV1200PE'},
    {event_id: 'e-t1', alert_key: 'k-t1', event_type: 'TARGET_HIT', tier: 'action', category: 'PERSONAL_TRADE', event_at: iso(240_000), position_id: 'p2', name: 'KALYANKJIL OCT 530 PE (SIMULATED)', tradingsymbol: 'KALYANKJIL25OCT530PE'},
  ],
  alerts_derived: [], active: [{position_id: 'p1', name: 'AXISBANK NOV 1200 PE (SIMULATED)', tradingsymbol: 'AXISBANK25NOV1200PE', current_stop: 23.2, ltp: 23.1},
    {position_id: 'p2', name: 'KALYANKJIL OCT 530 PE (SIMULATED)', tradingsymbol: 'KALYANKJIL25OCT530PE', current_stop: 4.05, ltp: 8.8}],
  queue: {items: [{event_id: 'i-bharti', status: 'PENDING', category: 'FNO', tradingsymbol: 'BHARTIARTL25NOV1880CE', symbol: 'BHARTIARTL', desk_action: 'TAKE'}]},
  alerts_policy: {}, alert_stats: {flood: false}};

export interface ShellMockOptions {
  session?: Record<string, unknown> | null;
  kite?: Record<string, unknown> | null;
  indices?: unknown;
  riskDay?: unknown;
  alerts?: unknown;
  context?: Record<string, unknown>;
  onRequest?: (request: Request) => void;
  machine?: Record<string, unknown>;   // T-1917: the server's /api/shell/machine answer (e.g. access: 'tester')
}

/** Mocks every backend read of the shell. `onRequest` sees every backend request (to count the indices reads). */
export async function mockShell(page: Page, o: ShellMockOptions = {}) {
  const appOrigin = new URL(BASE_URL).origin;
  const session = o.session === undefined ? {mode: 'LIVE', session: 'ACTIVE', trading_day: true, closes_in_seconds: 11940, label: 'In session'} : o.session;
  const kite = o.kite === undefined ? {connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false, connectedSince: '2026-10-23T03:35:00Z'} : o.kite;
  const config = {staleSeconds: 60, ...(o.context || {})};
  rememberShellConfig(page, config);
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.origin === appOrigin && !url.pathname.startsWith('/api/')) return route.fallback();
    o.onRequest?.(request);
    if (request.method() === 'POST' && url.pathname.endsWith('/api/ideas/alerts/ack')) return route.fulfill(json({ok: true}));
    if (request.method() !== 'GET') return route.abort();
    const p = url.pathname;
    // T-1208: MIA's config is the Orchestrator's config/context read (here only the stale limit); the machine role is this
    // web server's own route
    if (p.endsWith(CONFIG_CONTEXT_PATH)) return route.fulfill(json(config));
    if (p === SHELL_MACHINE_PATH) return route.fulfill(json({role: 'live', source: 'e2e fixture', access: 'owner', readOnly: false, ...(o.machine || {})}));
    if (p.endsWith('/api/shell/stream')) return route.fulfill(json({state: 'connected', connected: true, subscribed: 212, lastTickAgeS: 1}));
    if (p.endsWith('/api/ideas/session/mode')) return session ? route.fulfill(json(session)) : route.fulfill({status: 503, body: '{}'});
    if (p.endsWith('/kite/status')) return kite ? route.fulfill(json(kite)) : route.fulfill({status: 503, body: '{}'});
    if (p.endsWith('/session/today')) return route.fulfill(json({checks: [{name: 'Session recorder', status: 'PASS', detail: 'SIMULATED: recording'}]}));
    // T-2681 (2 Nov): ideas' index read is /api/ideas/market/indices (the old /api/market/indices match missed it: 4 nights red)
    if (p.endsWith('/api/ideas/market/indices')) return route.fulfill(json(o.indices === undefined ? indicesBody() : o.indices));
    if (p.endsWith('/api/ideas/settings-overview')) return route.fulfill(json({settings: [{id: 'engine.mode', value: 'observe'}]}));
    if (p.endsWith('/api/ideas/operations/board')) return route.fulfill(json(SHELL_BOARD(kite)));
    // T-1697 / T-2509: the Ready and Data chips read the web server's lean view of that board (its header facts)
    if (p === SHELL_HEALTH_PATH) return route.fulfill(json(shellHealth(SHELL_BOARD(kite))));
    if (p.endsWith('/api/ideas/risk-day')) return route.fulfill(json(o.riskDay === undefined ? RISK_DAY : o.riskDay));
    if (p.endsWith('/api/ideas/monitor') && url.searchParams.get('view') === 'alerts') return route.fulfill(json(o.alerts === undefined ? ALERTS_VIEW : o.alerts, {ETag: '"fixture-1"'}));
    // T-2592: on the Desk the tab's one /monitor read is view=desk (a superset of view=alerts): the same alerts, no ideas
    if (p.endsWith('/api/ideas/monitor') && url.searchParams.get('view') === 'desk') {
      const body = (o.alerts === undefined ? ALERTS_VIEW : o.alerts) as {queue?: Record<string, unknown>} | null;
      return route.fulfill(json(body && {...body, view: 'desk', queue: {items: [], blocked: [], held: [], watch: [], notices: [], hard_to_exit: [], ...(body.queue || {})}}, {ETag: '"fixture-desk-1"'}));
    }
    if (p.endsWith('/api/ideas/alerts/acks')) return route.fulfill(json({acks: []}));
    if (p.endsWith('/api/ideas/desk/day-policy')) return route.fulfill(json({}));
    return route.fulfill({status: 503, contentType: 'application/json', body: JSON.stringify({detail: 'shell fixture: not mocked'})});
  });
}

/** T-2116: the alerts rail is closed on every load; open it from the header's alert icon (the one way in). The click is
 * dispatched (not a real pointer gesture), so it does not unlock audio: sound specs keep their "before any gesture" state. */
export async function openAlerts(page: Page) {
  const button = page.getByTestId('alerts-button'), rail = page.getByTestId('shell-rail');
  let goes = false;
  // until the page is hydrated the dispatched click does nothing: try again until the rail shows
  await expect(async () => {
    if (await button.getAttribute('aria-expanded') !== 'true') {
      goes = Boolean(await button.getAttribute('data-focus')) && new URL(page.url()).pathname !== '/orchestrator';
      await button.dispatchEvent('click');
    }
    await expect(rail).toBeVisible({timeout: 1000});
  }).toPass({timeout: 30_000});
  // T-1261: with an alert on a Desk card the icon also goes to that card. Wait for that page change: under load it landed
  // after the spec's next step (a later close or reload), and it closed the rail again or aborted the reload (gate 6 Nov).
  if (goes) await page.waitForURL(u => u.pathname === '/orchestrator', {timeout: 30_000});
}
