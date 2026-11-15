// T-2509 W: the operations board's two server-built header facts (core/ideas/header_facts.py readiness / data_freshness),
// SIMULATED, shaped exactly as the server serves them (core/ideas/tests/test_t2509_header_facts.py builds the same shapes).
// T-2514: nine items (market data, the start-of-day cash read and the session recorder restored); the kite item carries
// its `state` (the one Kite reading the header chip and the Kite tab word). T-2532: every item carries its `glance`.
// T-3202: a tenth item, the machine's memory (the host watchdog's Windows RAM and WSL VM read).
export const SERVED_IDS = Object.freeze(['kite', 'ban', 'cal', 'data', 'market', 'cash', 'services', 'jobs', 'rec', 'machine']);
const FIX = {kite: '/system?view=kite', ban: '/system#ban', cal: '/system#jobs-chain', data: '/system',
  market: '/system', cash: '/system?view=kite', services: '/system', jobs: '/system#jobs-chain', rec: '/system', machine: '/system'};
const TITLE = {kite: 'Kite login', ban: 'F&O ban list', cal: 'Session calendar', data: 'Today\'s data', market: 'Market data',
  cash: 'Start-of-day cash read', services: 'Services', jobs: 'Nightly jobs', rec: 'Session recorder', machine: 'Machine memory'};
const CALM = {kite: 'Kite OK until 06:00', ban: 'Ban list loaded (3 names)', cal: 'Calendar verified: a trading day', data: 'Data fresh',
  market: 'Live: last update 20 s ago', cash: 'First margins read 09:00', services: 'All services answering',
  jobs: 'Nightly jobs fine', rec: 'Last poll 30 s ago (one poll a minute)',
  machine: 'Machine memory fine: Windows 12.0 GB free (62% used), WSL VM 9000 MB free.'};
// T-2532: each calm item's short card-face state (header_facts.py `glance`)
const GLANCE = {kite: 'OK until 06:00', ban: '3 names', cal: 'Trading day', data: 'Fresh', market: 'Live · 20 s', cash: 'Read 09:00',
  services: 'All up', jobs: 'Fine', rec: 'Recording', machine: 'Fine'};

/** One served item; `over` = {level, words, glance, state, lines}. */
export const servedItem = (id, over = {}) => ({id, title: TITLE[id], level: 'info', words: CALM[id], glance: GLANCE[id], fix_href: FIX[id],
  ...(id === 'kite' ? {state: 'connected', machine: 'live', valid_until: '2026-10-30T06:00:00+05:30'} : {}), ...over});

/** header.readiness from the served items, the server's rule (FIX when any act item; worst = first act, else first watch). */
export function servedReadiness(overrides = {}) {
  const items = SERVED_IDS.map(id => servedItem(id, overrides[id] || {}));
  const fix = items.filter(i => i.level === 'act'), watch = items.filter(i => i.level === 'watch');
  const worst = (fix[0] || watch[0]) || null;
  return {state: fix.length ? 'FIX' : 'READY', count: fix.length, watch_count: watch.length,
    worst: worst ? {id: worst.id, words: worst.words, fix_href: worst.fix_href} : null, items};
}

/** header.data as served. */
export const servedData = (over = {}) => ({prices_age_seconds: 2, budget_seconds: 60, capture: 'OK', capture_reason: null,
  as_of: '2026-10-29T04:30:00+00:00', market_open: true, ...over});
