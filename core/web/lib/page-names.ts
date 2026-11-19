// T-1011: route metadata and the hydrated shell share the names used by the page tabs.
// T-3633 (owner 15 Nov 2026): the pages are named for what they hold: Home, Ideas, Trades, Option chain, Charts, News,
// Research, AI and System (were Dashboard, Desk, Options and Backtest); the old routes are deleted.
export const PAGE_NAMES = Object.freeze({
  '/home': 'Home',
  '/ideas': 'Ideas',
  '/trades': 'Trades',
  '/option-chain': 'Option chain',
  '/charts': 'Charts',
  '/news': 'News',   // T-1403: News is a page again (/ai/news redirects here)
  '/research': 'Research',
  '/ai': 'AI',   // T-3409 (owner 12 Nov 2026): the AI is its own page again (was System › AI)
  '/system': 'System',
  '/development': 'Development board',
  '/trades?tab=day': 'Day review',   // owner 19 Nov 2026: Trades > Day review
  '/trades?tab=holdings': 'Holdings',   // T-1399: Trades > Holdings
  '/research?tab=paper': 'Paper',   // T-1399: Research > Paper
});
