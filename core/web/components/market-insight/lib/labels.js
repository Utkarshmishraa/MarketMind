import {ageLabel, clampAge, istClock, istStamp, timestampAge} from '@/lib/ist-format';
import {CODES, plainText} from '@/lib/plain-words';
import {CHAIN_INDEX_LIST} from '@/lib/indices';
import {readMark} from './read-marks';
// T-387 / T-372: honest labels for the native Market Insight page.
// - No certainty or conviction percentage: the service's `market_certainty_pct` / `conviction_score` are aliases of an
//   uncalibrated AGREEMENT INDEX (signals_api.py) and are shown only under that name.
// - Build-up classes are shown exactly as the service gives them; a missing class is "Unclassified", never guessed
//   from the sign of a change on this side.
// - Every PCR carries its strike window.
// - Everything here is Kite-derived (Insight data :8004) and never counts as independent confirmation of Kite.

export const PROVIDER_NOTE = 'From Kite via market data: not an independent check of Kite.';
export const AGREEMENT_LABEL = 'Agreement index';
export const AGREEMENT_NOTE = 'How one-sided the rule readings are, 0-100, untested: not a probability.';
export const SCORE_NOTE = 'Score untested: not a probability.';
export const RULE_MATCH = 'Rule match (unvalidated)';
export const DECISION_SUPPORT = 'Decision support only: MarketMind never places, modifies or cancels an order.';
export const STALE_AFTER_SECONDS = 120;

// T-3799 (owner 17 Nov 2026: "many places new indices are still missing"): the index pickers of this page offer every
// index with a recorded option chain from the one index list (lib/indices.js CHAIN_INDEX_LIST), never a second
// hard-coded four. An index market-data does not track answers with its own reason, which the tab shows.
export const SYMBOLS = Object.freeze(CHAIN_INDEX_LIST.map(i => i.symbol));
export const PAIRS = {
  NIFTY_BANKNIFTY: { symbols: ['NIFTY', 'BANKNIFTY'] },   // T-2507 L: the pair only groups the two-index drawers (Build-up by strike, the chain)
  FINNIFTY_MIDCPNIFTY: { symbols: ['FINNIFTY', 'MIDCPNIFTY'] },
};
/** The pair an index belongs to; T-3813 (17 Nov 2026: SENSEX, BANKEX and FPI 150 showed the NIFTY & BANKNIFTY pair): an
 *  index in no pair is its own group, so its drawers show that index alone. */
export const pairOf = symbol => Object.keys(PAIRS).find(k => PAIRS[k].symbols.includes(symbol)) || String(symbol || 'NIFTY');
export const pairSymbols = symbol => PAIRS[pairOf(symbol)]?.symbols || [String(symbol || 'NIFTY')];

const BUILDUP = {
  LONG_BUILDUP: { short: 'LB', name: 'Long buildup' },
  SHORT_BUILDUP: { short: 'SB', name: 'Short buildup' },
  SHORT_COVERING: { short: 'SC', name: 'Short covering', tone: 'cover' },
  LONG_UNWINDING: { short: 'LU', name: 'Long unwinding', tone: 'unwind' },
};
// T-898 (audit M20): ONE meaning per colour. A fresh build-up's colour is the service's reading for the INDEX on that leg
// (insight_data/signals.py READING): CE long build-up and PE short build-up (consistent with put writing) are bullish, CE
// short build-up and PE long build-up bearish; closing positions (covering / unwinding) are non-directional. Before, "Short
// buildup" was red on the PE leg while the service read it as bullish. Without a leg the colour is neutral, never guessed.
export const BUILDUP_READING = {
  CE: { LONG_BUILDUP: 'bull', SHORT_BUILDUP: 'bear', SHORT_COVERING: 'cover', LONG_UNWINDING: 'unwind' },
  PE: { LONG_BUILDUP: 'bear', SHORT_BUILDUP: 'bull', SHORT_COVERING: 'cover', LONG_UNWINDING: 'unwind' },
};

/** Build-up as the backend classed it, coloured by the service's reading on that leg (`side` CE / PE). null/unknown ->
 * Unclassified (zero change or below the materiality threshold). */
/**
 * UI WP-2 (one design, owner 16 Nov 2026): the page's tone words on the ONE chip (components/ui ui-chip: ok / act / crit
 * / dec): live and a rise read ok, a fall or a danger crit, watch / unwind act, cover / another provider dec; neutral and
 * unknown have no tone. The page's own Pill and Tag are retired.
 */
const CHIP_TONES = Object.freeze({ live: 'ok', bull: 'ok', ok: 'ok', bear: 'crit', danger: 'crit', crit: 'crit', watch: 'act', unwind: 'act',
  act: 'act', demo: 'act', cover: 'dec', remote: 'dec', dec: 'dec' });
export const chipTone = tone => CHIP_TONES[tone] || undefined;

export function buildupLabel(value, side) {
  const b = BUILDUP[value];
  if (!b) return { short: '—', name: 'Unclassified', tone: 'neutral' };
  const leg = String(side || '').toUpperCase();
  return { ...b, tone: BUILDUP_READING[leg]?.[value] || b.tone || 'neutral' };
}
export const BUILDUP_KEYS = Object.keys(BUILDUP);

// T-898 (audit M4): the ONE PCR band of the page, the same numbers as the service's votes (insight_data/signals.py PCR_BAND,
// config/insight_signals.yaml votes; pinned by tests/t898-insight-truth.test.jsx and insight_data/tests/test_t898_*).
// No primary source publishes PCR cut-offs: UNCALIBRATED, and the word is shown wherever the band is.
export const PCR_BAND = { bullishAbove: 1.2, bearishBelow: 0.8, status: 'UNCALIBRATED' };
// T-1473: shown in words (lib/plain-words); PCR_BAND.status above keeps the register value
export const UNCALIBRATED = CODES.UNCALIBRATED;
/** PCR words from the one band: put / call OI heavier or balanced, with the cut-offs and UNCALIBRATED. */
export function pcrBand(pcr) {
  if (typeof pcr !== 'number' || !Number.isFinite(pcr)) return { tone: undefined, text: 'PCR not reported' };
  const cut = `cut-offs ≥ ${PCR_BAND.bullishAbove.toFixed(2)} / ≤ ${PCR_BAND.bearishBelow.toFixed(2)}, ${UNCALIBRATED}`;
  if (pcr >= PCR_BAND.bullishAbove) return { tone: undefined, text: `Put OI heavier (${cut})` };
  if (pcr <= PCR_BAND.bearishBelow) return { tone: undefined, text: `Call OI heavier (${cut})` };
  return { tone: undefined, text: `Balanced range (${cut})` };
}

// T-898 (audit M18): ATM build-up classes and their ΔOI are measured since the FIRST recorded snapshot of the same day,
// never vs the previous session (only the live chain's ΔOI is). The service names the window (`change_window`, e.g.
// "since 09:15 today"); without it the first-snapshot time is formatted here.
export function changeWindowText(entry) {
  if (entry?.change_window) return String(entry.change_window);
  const first = entry?.window_start || entry?.snapshot_first;
  const t = Date.parse(first || '');
  if (Number.isNaN(t)) return 'since the first snapshot of the session (time not reported)';
  const ist = new Date(t + 5.5 * 3600 * 1000).toISOString();
  return `since ${ist.slice(11, 16)} (first snapshot of ${ist.slice(0, 10)})`;
}

// T-898 (audit M31): the page's IV is a model value, solved from the option price on spot with no dividend yield.
// T-3785 (live 19 Nov 2026: the matrix said 'model IV (spot, no dividend)' while the served basis is the expiry's forward,
// put-call parity at the strikes nearest the index): the label and the note follow the basis the chain serves.
export const MODEL_IV_LABEL = 'model IV (spot, no dividend)';
export const PARITY_MODEL = 'BLACK_SCHOLES_PARITY_SPOT';
export const PARITY_IV_LABEL = 'model IV (expiry forward)';
export const ivLabel = basis => (basis?.model === PARITY_MODEL ? PARITY_IV_LABEL : MODEL_IV_LABEL);
/** One visible line saying where the option price in the model comes from (T-3785). */
export const ivBasisLine = basis => (basis?.model === PARITY_MODEL
  ? "Priced from the expiry's forward (put-call parity), not the index spot."
  : 'Priced from the index spot with no dividend.');
// the rate's source in words: a config file name is not shown (T-3268)
const rateSource = src => String(src || '').replace(/[\w/.-]+\.(?:ya?ml|json)\b,?\s*/g, '').replace(/^\((.*)\)$/, '$1').trim() || 'RBI 91-day T-bill';
export function modelIvNote(basis) {
  const r = typeof basis?.risk_free_rate === 'number' ? `${(basis.risk_free_rate * 100).toFixed(2)} %` : 'the dated rate';
  if (basis?.model === PARITY_MODEL) {
    const spot = typeof basis.iv_spot === 'number' ? ` (${basis.iv_spot.toLocaleString('en-IN', { maximumFractionDigits: 2 })} today)` : '';
    return `Black-Scholes on the options' own price${spot}: the expiry's forward from put-call parity. `
      + `It carries dividends and the futures basis. r = ${r} (${rateSource(basis?.rate_source)}). `
      + "NSE's chain IV uses another rate.";
  }
  return `Black-Scholes on spot, no dividend, r = ${r} (${rateSource(basis?.rate_source)}). `
    + "NSE's chain IV uses another rate.";
}

// T-898 (audit M25b): a rule outcome is a pattern reading, never "BUY CE 25000" / "SELL PE 24900".
const PATTERN = { BUY_CE: ['call', 'CE', 'long build-up'], BUY_PE: ['put', 'PE', 'long build-up'],
  SELL_PE: ['put', 'PE', 'short build-up'], SELL_CE: ['call', 'CE', 'short build-up'] };
export function patternText(sig, strike) {
  const p = PATTERN[sig?.action];
  if (!p) return 'No rule met';
  if (sig.pattern_label) return plainText(sig.pattern_label);   // T-1473: the service's label in words
  const score = typeof sig.tqs_score === 'number' ? ` ${sig.tqs_score}` : '';
  return `pattern: ${p[0]}-side confluence${score} (${UNCALIBRATED})${strike != null ? ` · ${strike} ${p[1]} ${p[2]}` : ''}`;
}
/** Short pattern name for a pill (no score, no verb). */
export const patternName = action => (PATTERN[action] ? `${PATTERN[action][1]} ${PATTERN[action][2]} pattern` : 'No rule match');

/** Human label for a PCR window key the service uses (pcr_by_window keys, corridor windows). */
export function pcrWindowLabel(key) {
  if (!key) return 'window not reported';
  if (key === 'ALL_RECORDED') return 'recorded ATM ±20 window';   // T-392 must-fix 7: never "all" (options.py:237)
  const m = /^ATM\+-(\d+)/.exec(key);
  return m ? `ATM ±${m[1]} strikes` : String(key);
}

// Windows of the PCR fields that carry no window key of their own (insight_data/options.py analytics()).
export const OI_ANALYTICS_PCR_WINDOW = 'recorded ATM ±20 window';
/** T-2857: a puts-vs-calls window in plain words for the KPI drawer ('ATM+-2' -> 'the nearest strike and 2 strikes on
 *  each side'); the full screens keep pcrWindowLabel. null key -> 'window not reported'. */
export function windowWords(key) {
  if (!key) return 'window not reported';
  if (key === 'ALL_RECORDED') return 'the nearest strike and the 20 strikes on each side that are recorded';
  const m = /^ATM\+-(\d+)/.exec(key);
  return m ? `the nearest strike and ${m[1]} strikes on each side` : 'window not reported';
}
export const OI_ANALYTICS_PCR5_WINDOW = 'ATM ±5 strikes';
export const TIMELINE_PCR_WINDOW = 'recorded ATM ±20 window, per snapshot';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
function ageSeconds(iso, now) {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : clampAge(Math.round((now - t) / 1000));
}

/**
 * T-3999 (live 17 Nov 2026, NIFTY FPI 150: 'STALE · 4 min' while the served read said its oldest quote near the price
 * was 1,353 s old): why the service judged an option chain not live, from the read's own `freshness` block
 * (market-data label_chain: the oldest quote within band_steps strikes of the price, its limit, when it was judged).
 * {age, detail}: the age to show is that quote's (plus the time since it was judged), never the build stamp's; the
 * detail is the reason in plain words. null when the read carries no such block.
 */
export function staleQuotes(freshness, now = Date.now()) {
  if (!freshness || typeof freshness !== 'object') return null;
  const band = freshness.band_age_seconds, limit = freshness.max_age_seconds, steps = freshness.band_steps;
  const near = isNum(steps) ? `within ${steps} strikes of the price` : 'near the price';
  const since = ageSeconds(freshness.judged_at, now);
  const age = isNum(band) ? Math.round(band + (isNum(since) ? since : 0)) : null;
  const reason = String(freshness.reason || '');
  const failed = /^served while its rebuild failed:\s*(.*)$/i.exec(reason);
  if (failed) return { age, detail: `Not live: its last refresh failed (${failed[1] || 'no reason given'})` };
  if (age !== null && (!isNum(limit) || age > limit)) {
    return { age, detail: `Not live: the oldest quote ${near} is ${ageLabel(age, now)} old${isNum(limit) ? ` (limit ${ageLabel(limit, now)})` : ''}` };
  }
  if (/no Kite quote timestamp/i.test(reason)) return { age: null, detail: `Not live: a quote ${near} has no time from Kite` };
  return null;
}

/** T-4278 (live 20 Nov: 'options as of 16:59' over cards that said 15:39): the time one answer's numbers are as of is
 *  its last stored snapshot, else its own stamp. Every 'as of' on the Option chain page reads it here, none its own. */
export const snapshotStamp = (data) => data?.snapshot_last || data?.timestamp || null;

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
  const stamp = snapshotStamp(data);
  const age = ageSeconds(stamp, now);
  const reading = timestampAge(stamp, now);
  const skew = reading.title ? {title: reading.title} : {};
  // T-913: the payload's own stamp ("closed · as of 10:04"), as the chip (T-895); never a constant close time (it
  // said "last 15:30" although F&O trades to 15:40 and the closing auction runs to 15:35 since 3 Aug 2026)
  if (!open) {
    const clock = istClock(stamp);
    return { kind: 'CLOSED', tone: 'neutral', label: clock ? `closed · as of ${clock}` : 'closed · last session’s values', detail: stamp ? `Last recorded ${istStamp(stamp)}` : 'Last recorded values', age, ...skew };
  }
  if (error) return { kind: 'STALE', tone: 'watch', label: 'Stale (refresh failed)', detail: `Showing the last values. ${error}`, age, ...skew };
  if (data.source === 'KITE_CLOSED') return { kind: 'STALE', tone: 'watch', label: 'Not live', detail: `Market is open but this panel is built from recorded snapshots${stamp ? ` (last ${istStamp(stamp)})` : ''}`, age, ...skew };
  if (data.source === 'KITE_STALE') {
    // T-3999: the age and the reason are the service's own (the oldest quote near the price), not the build stamp's
    const quotes = staleQuotes(data.freshness, now);
    return { kind: 'STALE', tone: 'watch', label: 'Not live', detail: quotes?.detail || 'Not live: last quote is old', age: quotes?.age ?? age, ...skew };
  }
  // T-3980 / T-3981: a chain that did not trade near the price (or one the service marks not live though its source says
  // otherwise) is never 'Live': the service's own words, one freshness truth on the card
  const mark = readMark(data);
  if (mark) return { kind: 'STALE', tone: 'watch', label: mark.label, detail: mark.reason || '', age, ...skew };
  // T-392: staleAfter null = the shared limit could not be read from config: never call the data LIVE without it.
  if (staleAfter === null) return { kind: 'UNCHECKED', tone: 'watch', label: age === null ? 'Freshness unknown' : `Age ${age} s (stale limit not loaded)`, detail: stamp ? `Data stamp ${istStamp(stamp)}` : '', age, ...skew };
  if (age !== null && age > staleAfter) return { kind: 'STALE', tone: 'watch', label: `Stale (${Math.round(age / 60)} min old)`, detail: `Data stamp ${istStamp(stamp)}`, age, ...skew };
  return { kind: 'LIVE', tone: 'live', label: 'Live', detail: stamp ? `Data stamp ${istStamp(stamp)}` : '', age, ...skew };
}
