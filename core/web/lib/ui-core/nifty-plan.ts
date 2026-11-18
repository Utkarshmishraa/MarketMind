// T-1528: NIFTY level and market-trend words, one home for the Dashboard and the Backtest. Pure: no DOM, no fetch.
// Display only: never a signal, an approval or an order. (The 09:30 NIFTY plan these once worded is retired.)
import {ageOf, coarseDuration} from './age.js';

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** "22,450.5" or null: a plan level in en-IN grouping. */
export const planLevel = (v: unknown): string | null => (num(v) === null ? null : (v as number).toLocaleString('en-IN', {maximumFractionDigits: 2}));

/** T-2522 (live 31 Oct: the Dashboard's "Market trend" showed the raw code "RANGE"): the regime owner's trend codes
 *  (core/ideas/regime_vocab.py CANONICAL_TRENDS; its UNAVAILABLE is "no reading", never a trend) in plain words. ONE map
 *  for the Dashboard KPI and the Backtest regime rows. */
export const TREND_WORDS: Readonly<Record<string, string>> = Object.freeze({TREND_UP: 'Trend up', TREND_DOWN: 'Trend down', RANGE: 'Sideways'});

/** A trend code in words: {text, known}. A code with no word reads "Not known" (the caller keeps the code for its
 *  drawer), never the raw code. */
export function trendWord(code: unknown): {text: string; known: boolean} {
  const text = TREND_WORDS[String(code ?? '')];
  return text ? {text, known: true} : {text: 'Not known', known: false};
}

/** "STALE · 3 min" (whole minutes, T-1445) only when the service marks the bias stale; '' otherwise. */
export function biasStale(bias: {stale?: unknown; as_of?: unknown} | null | undefined, now?: unknown): string {
  if (!bias || !bias.stale) return '';
  const age = bias.as_of ? ageOf({asOf: bias.as_of, now, staleAfterS: 1} as Parameters<typeof ageOf>[0]) : null;
  return age && age.state === 'stale' ? `STALE · ${coarseDuration(age.seconds)}` : 'STALE';
}
