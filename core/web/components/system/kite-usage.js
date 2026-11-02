// T-1143 (owner 20 Oct: "keep check if we are not hitting limit on kite api"): the System card's rows from the shared
// limiter's counts (GET /api/ideas/operations/summary -> market_data_requests). Pure. Every service's Kite REST call is counted;
// each family is shown against Kite's documented limit (quote 1/s, historical 3/s, other 10/s).
export const KITE_FAMILIES = [['quote', 'Quotes'], ['historical', 'Candle history'], ['other', 'Other calls']];
const TONE = {OK: 'ok', NEAR_LIMIT: 'action', AT_LIMIT: 'critical'};

export function kiteUsageRows(usage) {
  const fams = usage?.families || null;
  return KITE_FAMILIES.map(([id, name]) => {
    const f = fams?.[id];
    if (!f) return {id, name, loading: !usage, text: usage ? 'not reported' : '…', tone: usage ? 'action' : 'info', title: ''};
    const last = f.last_minute || {}, peak = f.busiest_minute_last_hour || {};
    const wait = last.longest_wait_s > 0 ? ` · waited up to ${last.longest_wait_s} s` : '';
    return {
      id, name, tone: TONE[f.status] || 'action', status: f.status,
      text: `${last.percent_of_limit ?? 0}% now · peak ${peak.percent_of_limit ?? 0}%`,
      title: `${name}: last minute ${last.requests ?? 0} requests (${last.per_second ?? 0}/s of ${f.limit_per_second}/s)${wait}; `
        + `busiest minute in the last hour ${peak.requests ?? 0} (${peak.per_second ?? 0}/s); MarketMind spaces calls to ${f.target_per_second}/s.`,
    };
  });
}

/** The card's verdict: `short` is its glance answer (T-2532), `text` the sentence in the drawer. */
export function kiteUsageSummary(usage, error = '') {
  if (error) return {text: `Kite API use unavailable · ${error}`, short: 'Not read', tone: 'action'};
  if (!usage) return {text: 'Reading Kite API use…', short: 'Reading…', tone: 'info'};
  if (usage.status === 'AT_LIMIT') return {text: 'Kite API at its limit: a 429 is one burst away', short: 'At the limit', tone: 'critical'};
  if (usage.status === 'NEAR_LIMIT') return {text: 'Kite API near its limit (80% or more)', short: 'Near the limit', tone: 'action'};
  if (usage.status === 'OK') return {text: 'Kite API use is under 80% of every limit', short: 'Under 80%', tone: 'ok'};
  return {text: `Kite API use unreadable${usage.reason ? ` · ${usage.reason}` : ''}`, short: 'Not readable', tone: 'action'};
}
