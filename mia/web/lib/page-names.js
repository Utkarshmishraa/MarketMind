// T-1011: route metadata and the hydrated shell share the names used by the page tabs.
export const PAGE_NAMES = Object.freeze({
  '/dashboard': 'Dashboard',
  '/orchestrator': 'Desk',
  '/personal-trades': 'Trades',
  '/market-insight': 'Insight',
  '/chart': 'Charts',
  '/news': 'News',
  '/backtesting': 'Backtest',
  '/system': 'System',
  '/development': 'Development board',
});

export const pageMetadata = pathname => ({title: `${PAGE_NAMES[pathname]} · MarketMind`});
