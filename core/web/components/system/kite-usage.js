// the System card's rows from the shared
// limiter's counts (GET /api/ideas/operations/summary -> market_data_requests). Pure. Every service's Kite REST call is counted;
// each family is shown against Kite's documented limit (quote 1/s, historical 3/s, other 10/s).
export const KITE_FAMILIES = [['quote', 'Quotes'], ['historical', 'Candle history'], ['other', 'Other calls']];
const TONE = {OK: 'ok', NEAR_LIMIT: 'action', AT_LIMIT: 'critical'};

const SHORT = {quote: 'Quotes', historical: 'History', other: 'Other'};

/**
 * T-3408 (two Kite keys): one row per account key, its own budget: requests in the last minute per class against Kite's
 * limit per minute (quotes 60, history 180, other 600), the reads moved away to the other key and the 429 answers.
 */
export function kiteKeyRows(keys) {
  return keys.map(k => {
    const fams = k.families || {};
    const use = Object.keys(SHORT).filter(f => fams[f]).map(f => `${SHORT[f]} ${fams[f].requests_last_minute ?? 0}/${fams[f].limit_per_minute}`);
    const moved = Number(k.moved_away_last_hour) || 0;
    const refused = Number(k.http_429_last_hour) || 0;
    const placed = Number(k.spread_reads) || 0;      // T-3857: reads the free-budget choice put on this key since start
    const took = Number(k.took_over_429) || 0;       // T-3857: reads it took over after the other key answered 429
    const out = k.logged_in === false;
    const tone = out ? 'action' : refused > 0 ? 'action' : TONE[k.status] || 'action';
    const busiest = Object.entries(fams).reduce((a, [f, r]) => (Number(r.busiest_percent_last_hour) > (a?.p ?? -1) ? {f, p: Number(r.busiest_percent_last_hour)} : a), null);
    return {
      id: `key-${k.account}`, name: k.label || k.account, tone, status: k.status,
      text: out ? 'not logged in' : `${use.join(' · ')} a min${moved ? ` · ${moved} moved` : ''}${refused ? ` · ${refused} refused (429)` : ''}${took ? ` · took ${took} over after a 429` : ''}`,
      title: `${k.label || k.account} (${k.role === 'book' ? 'main book' : 'tracked'}): last minute ${use.join(', ') || 'no calls'} requests against Kite's limit per minute`
        + `${busiest ? `; busiest minute in the last hour ${busiest.p}% of the ${SHORT[busiest.f] || busiest.f} limit` : ''}`
        + `; in the last hour ${moved} read${moved === 1 ? '' : 's'} moved to the other key (its session ended), ${refused} answered 429 (too many requests).`
        + (placed || took ? ` Since the service started: ${placed} quote and candle read${placed === 1 ? '' : 's'} placed here because this key had the most free budget, ${took} taken over after the other key answered 429.` : '')
        + (out ? ' Not logged in: its share of the request budget is missing and every read runs on the other key.' : ''),
    };
  });
}

export function kiteUsageRows(usage) {
  if (Array.isArray(usage?.keys) && usage.keys.length > 1) return kiteKeyRows(usage.keys);   // T-3408: per key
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

/** The card's verdict: `short` is its glance answer, `text` the sentence in the drawer. */
export function kiteUsageSummary(usage, error = '') {
  if (error) return {text: `Kite API use unavailable · ${error}`, short: 'Not read', tone: 'action'};
  if (!usage) return {text: 'Reading Kite API use…', short: 'Reading…', tone: 'info'};
  if (usage.status === 'AT_LIMIT') return {text: 'Kite API at its limit: a 429 is one burst away', short: 'At the limit', tone: 'critical'};
  if (usage.status === 'NEAR_LIMIT') return {text: 'Kite API near its limit (80% or more)', short: 'Near the limit', tone: 'action'};
  if (usage.status === 'OK') return {text: 'Kite API use is under 80% of every limit', short: 'Under 80%', tone: 'ok'};
  return {text: `Kite API use unreadable${usage.reason ? ` · ${usage.reason}` : ''}`, short: 'Not readable', tone: 'action'};
}
