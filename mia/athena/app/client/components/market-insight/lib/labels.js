import {clampAge, timestampAge} from '@/lib/ist-format';
// T-387 / T-372: honest labels for the native Market Insight page.
// - No certainty or conviction percentage: the service's `market_certainty_pct` / `conviction_score` are aliases of an
//   uncalibrated AGREEMENT INDEX (signals_api.py) and are shown only under that name.
// - Build-up classes are shown exactly as the service gives them; a missing class is "Unclassified", never guessed
//   from the sign of a change on this side.
// - Every PCR carries its strike window.
// - Everything here is Kite-derived (Insight data :8004) and never counts as independent confirmation of Kite.

export const PROVIDER_NOTE = 'Kite via MIA Insight data (:8004). Kite-derived: not independent confirmation of Kite.';
export const AGREEMENT_LABEL = 'Agreement index';
export const AGREEMENT_NOTE = 'Uncalibrated 0-100 measure of how one-sided the rule readings are; not a probability, certainty or conviction.';
export const SCORE_NOTE = 'Score (uncalibrated): not a probability or conviction.';
export const RULE_MATCH = 'Rule match (unvalidated)';
export const DECISION_SUPPORT = 'Decision support only: MarketMind never places, modifies or cancels an order.';
export const STALE_AFTER_SECONDS = 120;

export const SYMBOLS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'];
export const PAIRS = {
  NIFTY_BANKNIFTY: { label: 'NIFTY & BANKNIFTY', symbols: ['NIFTY', 'BANKNIFTY'] },
  FINNIFTY_MIDCPNIFTY: { label: 'FINNIFTY & MIDCAP', symbols: ['FINNIFTY', 'MIDCPNIFTY'] },
};
export const pairOf = symbol => (symbol === 'FINNIFTY' || symbol === 'MIDCPNIFTY' ? 'FINNIFTY_MIDCPNIFTY' : 'NIFTY_BANKNIFTY');

const BUILDUP = {
  LONG_BUILDUP: { short: 'LB', name: 'Long buildup', tone: 'bull' },
  SHORT_BUILDUP: { short: 'SB', name: 'Short buildup', tone: 'bear' },
  SHORT_COVERING: { short: 'SC', name: 'Short covering', tone: 'cover' },
  LONG_UNWINDING: { short: 'LU', name: 'Long unwinding', tone: 'unwind' },
};

/** Build-up as the backend classed it. null/unknown -> Unclassified (zero change or below the materiality threshold). */
export function buildupLabel(value) {
  return BUILDUP[value] || { short: '—', name: 'Unclassified', tone: 'neutral' };
}
export const BUILDUP_KEYS = Object.keys(BUILDUP);

/** Header provider/session label, same rules as the original header (T-161 providerSessionLabel). */
export function providerSessionLabel(status, {error = ''} = {}) {
  if (!status) return [error ? 'KITE STATUS UNAVAILABLE' : 'KITE STATUS LOADING', false];
  const s = status || {};
  const provider = String(s.provider || 'KITE').toUpperCase();
  if (s.has_token == null) return ['KITE STATUS UNKNOWN', false];
  if (!s.has_token) return [s.is_configured === false ? `${provider} NOT CONFIGURED` : `${provider} LOGGED OUT`, false];
  if (s.token_valid === false) return [`${provider} SESSION EXPIRED`, false];
  if (s.last_error) return [`${provider} ERROR`, false];
  if (s.token_valid === true) return [`${provider} ACTIVE`, true];
  return [`${provider} CONNECTED`, true];
}

/** Human label for a PCR window key the service uses (pcr_by_window keys, corridor windows). */
export function pcrWindowLabel(key) {
  if (!key) return 'window not reported';
  if (key === 'ALL_RECORDED') return 'recorded ATM ±20 window';   // T-392 must-fix 7: never "all" (options.py:237)
  const m = /^ATM\+-(\d+)/.exec(key);
  return m ? `ATM ±${m[1]} strikes` : String(key);
}

// Windows of the PCR fields that carry no window key of their own (insight_data/options.py analytics()).
export const OI_ANALYTICS_PCR_WINDOW = 'recorded ATM ±20 window';
export const OI_ANALYTICS_PCR5_WINDOW = 'ATM ±5 strikes';
export const TIMELINE_PCR_WINDOW = 'recorded ATM ±20 window, per snapshot';

function ageSeconds(iso, now) {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : clampAge(Math.round((now - t) / 1000));
}

/**
 * One data-state verdict for a panel: what the user must know before reading its numbers.
 * kind: LOADING | UNAVAILABLE | INSUFFICIENT | NOT_APPLICABLE | STALE | CLOSED | UNCHECKED | LIVE
 */
export function dataState({ data, error, loading, session, now = Date.now(), staleAfter = STALE_AFTER_SECONDS } = {}) {
  const open = Boolean(session?.is_market_open);
  if (error && !data) return { kind: 'UNAVAILABLE', tone: 'danger', label: 'Unavailable', detail: String(error) };
  if (!data) return loading === false
    ? { kind: 'UNAVAILABLE', tone: 'danger', label: 'No data', detail: 'The Insight data service returned nothing' }
    : { kind: 'LOADING', tone: 'neutral', label: 'Loading', detail: 'Waiting for the Insight data service' };
  const status = String(data.status || '').toUpperCase();
  if (status === 'NOT_APPLICABLE') return { kind: 'NOT_APPLICABLE', tone: 'neutral', label: 'Not applicable', detail: data.reason || '' };
  if (status === 'INSUFFICIENT_DATA') return { kind: 'INSUFFICIENT', tone: 'watch', label: 'Insufficient data', detail: data.reason || 'Not enough recorded snapshots' };
  const stamp = data.snapshot_last || data.timestamp || null;
  const age = ageSeconds(stamp, now);
  const reading = timestampAge(stamp, now);
  const skew = reading.title ? {title: reading.title} : {};
  if (!open) return { kind: 'CLOSED', tone: 'neutral', label: 'closed · last 15:30', detail: stamp ? `Last recorded ${stamp}` : 'Last recorded values', age, ...skew };
  if (error) return { kind: 'STALE', tone: 'watch', label: 'Stale (refresh failed)', detail: `Showing the last values. ${error}`, age, ...skew };
  if (data.source === 'KITE_CLOSED') return { kind: 'STALE', tone: 'watch', label: 'Not live', detail: `Market is open but this panel is built from recorded snapshots${stamp ? ` (last ${stamp})` : ''}`, age, ...skew };
  // T-392: staleAfter null = the shared limit could not be read from config: never call the data LIVE without it.
  if (staleAfter === null) return { kind: 'UNCHECKED', tone: 'watch', label: age === null ? 'Freshness unknown' : `Age ${age} s (stale limit not loaded)`, detail: stamp ? `Data stamp ${stamp}` : '', age, ...skew };
  if (age !== null && age > staleAfter) return { kind: 'STALE', tone: 'watch', label: `Stale (${Math.round(age / 60)} min old)`, detail: `Data stamp ${stamp}`, age, ...skew };
  return { kind: 'LIVE', tone: 'live', label: 'Live', detail: stamp ? `Data stamp ${stamp}` : '', age, ...skew };
}
