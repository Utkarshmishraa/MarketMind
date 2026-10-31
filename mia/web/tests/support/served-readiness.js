// T-2509 W: the operations board's two server-built header facts (mia/ideas/header_facts.py readiness / data_freshness),
// SIMULATED, shaped exactly as the server serves them (mia/ideas/tests/test_t2509_header_facts.py builds the same shapes).
const FIX = {kite: '/system?view=kite', ban: '/system?view=services', cal: '/system?view=services', data: '/system?view=services',
  services: '/system?view=services', jobs: '/system?view=services'};
const TITLE = {kite: 'Kite login', ban: 'F&O ban list', cal: 'Session calendar', data: 'Today\'s data', services: 'Services', jobs: 'Nightly jobs'};
const CALM = {kite: 'Kite OK until 06:00', ban: 'Ban list loaded (3 names)', cal: 'Calendar verified: a trading day', data: 'Data fresh',
  services: 'All services answering', jobs: 'Nightly jobs fine'};

/** One served item; `over` = {level, words}. */
export const servedItem = (id, over = {}) => ({id, title: TITLE[id], level: 'info', words: CALM[id], fix_href: FIX[id],
  ...(id === 'kite' ? {valid_until: '2026-10-30T06:00:00+05:30'} : {}), ...over});

/** header.readiness from the six items, the server's rule (FIX when any act item; worst = first act, else first watch). */
export function servedReadiness(overrides = {}) {
  const items = ['kite', 'ban', 'cal', 'data', 'services', 'jobs'].map(id => servedItem(id, overrides[id] || {}));
  const fix = items.filter(i => i.level === 'act'), watch = items.filter(i => i.level === 'watch');
  const worst = (fix[0] || watch[0]) || null;
  return {state: fix.length ? 'FIX' : 'READY', count: fix.length, watch_count: watch.length,
    worst: worst ? {id: worst.id, words: worst.words, fix_href: worst.fix_href} : null, items};
}

/** header.data as served. */
export const servedData = (over = {}) => ({prices_age_seconds: 2, budget_seconds: 60, capture: 'OK', capture_reason: null,
  as_of: '2026-10-29T04:30:00+00:00', market_open: true, ...over});
