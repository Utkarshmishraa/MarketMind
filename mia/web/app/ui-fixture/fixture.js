// T-1398: FIXTURE data for the one-layout component check (web /ui-fixture and the Desk parity page render the same
// KPIs and cards from this one plain ES module). Not market data: every label says FIXTURE. Ages are seconds before
// the page clock (the tests fix it), so the page reads the same at any time of day.
export const FIXTURE_KPIS = [
  {id: 'open', label: 'Open trades', value: '3', change: '1 at its stop', ageS: 13, staleAfterS: 60, state: 'crit', help: 'Your open trades (FIXTURE)', source: 'fixture positions items'},
  {id: 'decide', label: 'Decide now', value: '3', unit: 'ideas', change: 'newest 12:02', ageS: 4, staleAfterS: 60, state: 'dec', help: 'Ideas at their entry (FIXTURE)', source: 'fixture monitor lanes'},
  {id: 'net', label: 'Net today', value: '−₹42,264', change: '20 trades', changeValue: -42264, changeKind: 'money', ageS: 11, staleAfterS: 60, numeric: -42264, rules: [{op: '<', value: 0, state: 'crit'}], help: 'After charges (FIXTURE)', source: 'fixture personal/day closed_net'},
  {id: 'gap', label: 'Gap at the open', value: '−0.54', unit: '%', change: 'gap down', changeValue: -0.54, ageS: 200, staleAfterS: 60, help: 'Open vs previous close (FIXTURE)', source: 'fixture indices open'},
  {id: 'charges', label: 'Charges today', value: null, reason: 'Tracker not read since 12:01', lastGood: '12:01', help: 'Brokerage and taxes (FIXTURE)', source: 'fixture day.costs'},
  {id: 'done', label: 'Done today', value: '14', change: '9 exits · 5 ended', ageS: 60, staleAfterS: 300, help: 'Closed today (FIXTURE)', source: 'fixture closed legs'},
];

const card = (id, title, body, extra = {}) => ({id, title, body, ...extra});
export const FIXTURE_CARDS = [
  card('chart', 'Premium today (FIXTURE)', 'Entry, stop and Target 1 drawn on the premium.', {w: 2, h: 2, ageS: 4, staleAfterS: 60}),
  card('money', 'Money · 1 lot', 'Stop 57.20: −Rs 2,161 · Target 1 71.90: +Rs 4,821', {full: 'Target 2 82.05: +Rs 9,643', ageS: 4, staleAfterS: 60}),
  card('past', 'Past results', '+Rs 140 per trade after costs; Target 1 hit 64 % (needs 58 %).', {chipWord: 'MADE MONEY', chipTone: 'ok'}),
  card('ai', 'AI note (FIXTURE)', 'Broke yesterday\'s high on rising volume. Fails below 1,872.', {footer: 'not advice · AI · fixture model'}),
  card('idea', 'Idea', 'BUY CE · entry above 61.75 · expiry 25 Nov', {}),
  card('mkt', 'Market', 'NIFTY falling, next support 22,558. No clear side since 10:35.', {ageS: 400, staleAfterS: 120}),
  card('events', 'Events', '11:58 idea found · 12:02 entry reached', {h: 2}),
  card('tracker', 'Tracker', '', {state: 'na', reason: 'Tracker not read since 12:01', lastGood: '12:01'}),
  card('journal', 'Journal', 'Entered on the 11:20 breakdown; plan: book half at Target 1.', {}),
  card('basis', 'How the money is counted', 'Fills from Kite, first in first out; charges from the contract note rates.', {}),
  card('levels', 'Levels to watch', 'Previous high 22,880 · previous low 22,710', {}),
  card('news', 'Market news', '3 stories about your stocks', {}),
];
