// T-1011: route metadata and the hydrated shell share the names used by the page tabs.
export const PAGE_NAMES = Object.freeze({
  '/dashboard': 'Dashboard',
  '/orchestrator': 'Desk',
  '/personal-trades': 'Trades',
  '/market-insight': 'Options',   // T-1399 (T-1394 section 2): Insight is named Options
  '/chart': 'Charts',
  '/news': 'News',   // T-1403: News is a page again (/ai/news redirects here)
  '/backtesting': 'Backtest',
  '/system': 'System',
  '/development': 'Development board',
  '/portfolio': 'Holdings',   // T-1399: Trades > Holdings
  '/paper-ledger': 'Paper',   // T-1399: Backtest > Paper
});

// T-1399: route metadata is components/shell/nav routeMetadata (the same name the header shows, its tab included)
