// One user-facing name for each service, shared by System › Health and Jobs. T-2508: the card ids are the
// compose service names (broker, ideas, trades, market-data, collector, jobs, ai, web). The server's own health check
// (GET /session/today "Services", from the ideas service's /health) still names its parts by their health keys
// (platform, orchestrator, server, insight, tracker, zerodha): those keys map to the same words.
export const SERVICE_LABELS: Readonly<Record<string, string>> = Object.freeze({
  broker: 'Broker connection', ideas: 'Ideas and alerts', trades: 'Trades', 'market-data': 'Market data',
  collector: 'Data collector', jobs: 'Night jobs', ai: 'AI', web: 'Web app',
  platform: 'MarketMind platform', orchestrator: 'Ideas and alerts', server: 'Broker connection', insight: 'Market data',
  tracker: 'Trades', zerodha: 'Kite session',
});

export function serviceLabel(value: unknown): string {
  const text = String(value ?? '').trim();
  return SERVICE_LABELS[text.toLowerCase()] || text;
}
