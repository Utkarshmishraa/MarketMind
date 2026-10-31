// T-2507: the before-you-trade checks (lib/readiness.js) as System › Health reads them on a calm trading day: every check
// passes. SIMULATED; each test changes the one check it is about.
export function calmChecks() {
  return {
    ban: {id: 'ban', title: 'F&O ban list', state: 'PASS', detail: 'source NSE · trade date 30-OCT-2026 · fetched 08:05 · 2 names: SAIL, KAYNES', lines: [],
      why: 'x', consequence: '', fix: '', action: null},
    cal: {id: 'cal', title: 'Calendar and expiries', state: 'PASS', detail: 'trading day verified (calendar 2026, verified 2026-10-20; schedule era NSE-CAS-2026-08)',
      lines: ['NIFTY weekly Tue 3 Nov · 3 trading days counting today and the expiry day'], why: 'x', consequence: '', fix: '', action: null},
    data: {id: 'data', title: 'Today’s data', state: 'PASS', detail: 'catalogue, calendar and candles are today’s', lines: ['✓ instrument catalogue read today'],
      why: 'x', consequence: '', fix: '', action: null},
    risk: {id: 'risk', title: 'Start-of-day cash read', state: 'PASS', detail: 'first margins read 09:00', lines: [], why: 'x', consequence: '', fix: '', action: null},
    services: {id: 'services', title: 'Services healthy', state: 'PASS', detail: 'Ideas and alerts healthy · Broker connection healthy', lines: [],
      why: 'x', consequence: '', fix: '', action: null},
    rec: {id: 'rec', title: 'Session recorder', state: 'PASS', detail: 'Running · last write 19:58:10', lines: [], why: 'x', consequence: '', fix: '', action: null},
  };
}
