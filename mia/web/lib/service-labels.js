// One user-facing name for each service role, shared by System status and the Session checks.
export const SERVICE_LABELS = Object.freeze({
  platform: 'MarketMind platform', web: 'MarketMind web', server: 'MarketMind server',
  orchestrator: 'Decisions', decisions: 'Decisions', tracker: 'Trades', trades: 'Trades',
  insight: 'Insight data', 'market-data': 'Market data', 'live-signals': 'Live signals', jobs: 'Jobs',
  ai: 'AI', zerodha: 'Kite session',
});

export function serviceLabel(value) {
  const text = String(value ?? '').trim();
  return SERVICE_LABELS[text.toLowerCase()] || text;
}
