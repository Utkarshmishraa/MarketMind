// T-387: the read paths of MIA's Insight data service (:8004) that the native Market Insight page may use, i.e. the
// GETs the original Insight UI made (mia/insight-reference/source/api.js) plus nothing else. Write paths
// (/api/sources POST, /api/tracker/toggle, /api/tracker/squareoff) are deliberately absent.

const SYMBOL = '[A-Za-z]{2,20}';
const ALLOWED = [
  /^market\/session$/,
  /^market\/indices$/,
  /^snapshots\/status$/,
  new RegExp(`^market/option-chain/${SYMBOL}$`),
  new RegExp(`^oi/analytics/${SYMBOL}$`),
  new RegExp(`^signals/decision/${SYMBOL}$`),
  /^signals\/atm-signals$/,
  new RegExp(`^signals/smart-money/${SYMBOL}$`),
  new RegExp(`^confluence/${SYMBOL}$`),
  new RegExp(`^option-chart/candles/${SYMBOL}$`),
  new RegExp(`^option-chart/active-strikes/${SYMBOL}$`),
  new RegExp(`^smart-oi/(trend|dates)/${SYMBOL}$`),
  new RegExp(`^buildup-lab/(strikes|timeline|dates)/${SYMBOL}$`),
  new RegExp(`^price-vs-oi/(data|dates)/${SYMBOL}$`),
  /^fyers\/status$/,
  /^provider\/status$/,
  /^tracker\/(dashboard|history)$/,
];

// Query strings are rebuilt from known keys with simple values only (no free text reaches the service).
const QUERY_KEYS = new Set(['range', 'interval', 'date', 'range_mode', 'time_str', 'trade_date', 'strike', 'option_type',
  'mode', 'limit', 'expiry']);
const QUERY_VALUE = /^[A-Za-z0-9_.:-]{1,24}$/;

/** '/api/<path>?<query>' for an allowed Insight read path, or null. `segments` are the catch-all route segments. */
export function insightRelayPath(segments, search = '') {
  if (!Array.isArray(segments) || !segments.length || segments.some(s => typeof s !== 'string' || !s || s.includes('..'))) return null;
  const path = segments.join('/');
  if (!ALLOWED.some(re => re.test(path))) return null;
  const params = new URLSearchParams(search || '');
  const kept = new URLSearchParams();
  for (const [key, value] of params) {
    if (QUERY_KEYS.has(key) && QUERY_VALUE.test(value)) kept.append(key, value);
  }
  const qs = kept.toString();
  return `/api/${path}${qs ? `?${qs}` : ''}`;
}
