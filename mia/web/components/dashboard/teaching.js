// Page explanations remain available through why? and Help. Learn and Tour belong to the shell.

export const WHY = {
  trend: 'The market trend reading of the morning plan (MIA\'s regime check on NIFTY): trending up, trending down or sideways. Context, not a signal.',
  breadth: 'Advancing vs declining NIFTY 50 companies that have a quote, with how many were quoted. One breadth figure for the whole app.',
  sectors: 'Equal-weighted average move of the priced companies in each sector of the selected index.',
  events: 'The next market event in the exchange and RBI calendar the plan reads: today\'s while the market is open, the next session\'s after the close.',
  news: 'Stories in the news feed that name a stock of your open trades or of an idea waiting on the Desk. The stories are on the News page.',
};

export const GLOSSARY = [
  ['Breadth', 'How many companies are up vs down. Always read it with its n ("49 quoted"): a count of 20 says less than a count of 50.'],
  ['Previous close', 'The official closing price of the last session. Every "change" on this page is measured from it unless it says "from open".'],
  ['Opening gap', 'Today\'s open vs the previous close, in points. It exists only once pre-open prices are discovered; before that it is not available, never a guess.'],
  ['From open', 'Last price vs today\'s open. On a gap day it shows where the market went after the open, which the change vs previous close hides.'],
  ['Day range', 'The bar spans today\'s and yesterday\'s range. Marks: yesterday\'s high and low (grey), today\'s open (outline), now (solid); the band is today\'s low to high.'],
  ['Frozen / auction', 'From the closing auction start every F&O stock\'s continuous price stops; the index stops with them. The official close comes after the auction. Options keep trading.'],
  ['A colour is a move, not a signal', 'Blue is up and orange is down, and the sign is always printed. A tile says how far a price moved, never whether to buy or sell.'],
  ['Data age', 'Counted from the quote\'s own timestamp and it keeps counting between polls. Grey once it passes monitoring.quote_stale_seconds.'],
];
