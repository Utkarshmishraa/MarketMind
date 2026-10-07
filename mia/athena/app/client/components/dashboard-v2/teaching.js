// T-395 teaching layer, built for THIS page (review must-fix 7). Learn mode is never automatic: OFF until the user turns
// it on, and the choice is remembered per browser (a convenience only). "why?" is always available on every KPI.

export const WHY = {
  nifty: 'Last NIFTY 50 level from Kite with the age of its quote, and the change against the previous close.',
  vix: 'India VIX is the market\'s 30-day expected volatility, computed from NIFTY option quotes. Options have no pre-open, so before the F&O open it is yesterday\'s close. Context only: no decision uses it (D-005).',
  breadth: 'Advancing vs declining NIFTY 50 companies that have a quote, with how many were quoted. One breadth figure for the whole app.',
  sectors: 'Equal-weighted average move of the priced companies in each sector of the selected index.',
  day: 'From your Trade Tracker (Kite fills): realised net = closed legs after charges; open = gross, before the exit charges.',
  budget: 'Daily budget used = realised net loss + the loss if every stop fills, measured from your entry, charges included (T-400). It is ADVISORY (D-006): nothing is blocked. If any open position has no stop the figure is UNAVAILABLE.',
  needs: 'Counts from the desk: unacknowledged CRITICAL alerts on trades you hold, and entry ideas waiting for your decision. Decisions happen on the desk, not here.',
};

export const GLOSSARY = [
  ['India VIX', 'Expected NIFTY volatility over the next 30 days, from option prices. Context only (D-005); it has no value before the F&O open.'],
  ['Breadth', 'How many companies are up vs down. Always read it with its n ("49 quoted"): a count of 20 says less than a count of 50.'],
  ['Previous close', 'The official closing price of the last session. Every "change" on this page is measured from it unless it says "from open".'],
  ['Gap', 'Today\'s open vs the previous close. It exists only once pre-open prices are discovered; before that it is UNAVAILABLE, never a guess.'],
  ['From open', 'Last price vs today\'s open. On a gap day it shows where the market went after the open, which the change vs previous close hides.'],
  ['Day range', 'The bar spans today\'s low to high. Marks: previous close (grey), open (outline), last (solid).'],
  ['Frozen / auction', 'From the closing auction start every F&O stock\'s continuous price stops; the index stops with them. The official close comes after the auction. Options keep trading.'],
  ['A colour is a move, not a signal', 'Blue is up and orange is down, and the sign is always printed. A tile says how far a price moved, never whether to buy or sell.'],
  ['CHASE', 'The live premium is further above the idea\'s entry than the risk gate\'s limit (risk.yaml max_premium_chase_percent).'],
  ['Data age', 'Counted from the quote\'s own timestamp and it keeps counting between polls. Grey once it passes monitoring.quote_stale_seconds.'],
];

export const TOUR = [
  'The phase pill and the KPI line: the market in one line, each value with its age and a "why?".',
  'Indices on the left. Click one to load its companies in the heatmap band; the bar shows previous close, open and last.',
  'Movers and sectors rank moves; they are not signals. During the closing auction they freeze and say so.',
  'From the desk: your day, the daily budget and what needs you, with a link. Decisions happen on the desk, never here.',
];

export const LEARN_KEY = 'mia.dash.learn';
export function readLearn(storage) {
  try { return (storage ?? globalThis.localStorage)?.getItem(LEARN_KEY) === 'on'; } catch { return false; }
}
export function writeLearn(on, storage) {
  try { (storage ?? globalThis.localStorage)?.setItem(LEARN_KEY, on ? 'on' : 'off'); } catch { /* preference only */ }
}
