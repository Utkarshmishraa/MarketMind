// T-1011: route metadata and the hydrated shell share the names used by the page tabs.
export const PAGE_NAMES = Object.freeze({
  '/dashboard': 'Dashboard',
  '/orchestrator': 'Desk',
  '/personal-trades': 'Trades',
  '/market-insight': 'Insight',
  '/chart': 'Charts',
  '/ai': 'AI',
  '/ai/news': 'News',   // T-1223: News moved under AI (/news redirects here)
  '/backtesting': 'Backtest',
  '/system': 'System',
  '/development': 'Development board',
});

export const pageMetadata = pathname => ({title: `${PAGE_NAMES[pathname]} · MarketMind`});
