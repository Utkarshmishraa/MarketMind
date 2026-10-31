// T-2507 (design 3 and 8.1: "Data freshness covers prices and capture in one header chip"): the ONE data-freshness fact
// of the header, "Prices 2 s · capture OK". Prices: the age of the OLDEST index quote of the shell's one
// /api/market/indices poll against the one stale limit (a newest one would hide a stale one), or the Kite stream when it
// is down; closed market: "Prices closed". Capture: the collector and the market data cards of the
// operations board (the lean view, lib/shell-health.js): OK, slow, down, or resting (the night rest stopped it on purpose,
// information). Interim until T-2509: the board's header.data ({prices, capture, tone, title}) is used when served. The
// status read age is the tooltip, never the chip. Details: System › Services and jobs (Data collection). Pure.
import {durationText} from './ui-core/age.js';
import {ageSeconds, timestampAge} from './ist-format.js';
import {serviceLabel} from './service-labels.js';

const UP = v => String(v || '').toUpperCase();
const RANK = {ok: 0, info: 0, act: 1, crit: 2};
const worst = (...tones) => tones.reduce((a, b) => ((RANK[b] ?? 0) > (RANK[a] ?? 0) ? b : a), 'ok');
/** The oldest of a list of ISO stamps, or null. */
const oldest = stamps => {
  let best = null, bestT = Infinity;
  for (const s of Array.isArray(stamps) ? stamps : []) { const t = Date.parse(s); if (Number.isFinite(t) && t < bestT) { best = s; bestT = t; } }
  return best;
};

/** {word, tone, title} of the prices part. */
export function pricesPart({stamps, now, staleSeconds = null, closed = false, wsDown = false, indicesError = ''}) {
  if (wsDown) return {word: 'No feed', tone: 'crit', title: 'The Kite stream is down: prices stop updating'};
  if (closed) return {word: 'Prices closed', tone: 'info', title: 'Market closed: the last session’s prices'};
  const at = oldest(stamps);
  const age = at && Number.isFinite(now) ? ageSeconds(at, now) : null;
  if (age === null) return indicesError ? {word: 'Prices not read', tone: 'act', title: `Index prices not readable: ${indicesError}`}
    : {word: 'Prices …', tone: 'info', title: 'Reading the index prices'};
  const stale = Number.isFinite(staleSeconds) && staleSeconds > 0 && age > staleSeconds;
  const skew = timestampAge(at, now).title;   // T-806: a quote stamped ahead of this PC reads 0 s and says why
  return {word: `Prices ${durationText(age)}`, tone: stale ? 'act' : 'ok',
    title: `Oldest index quote ${durationText(age)} old${stale ? ` (old after ${staleSeconds} s)` : ''}${skew ? ` (${skew})` : ''}`};
}

/** {word, tone, title} of the capture part from the lean view's collector and market data cards. */
export function capturePart(capture, {failed = false, trading = false} = {}) {
  const cards = capture && typeof capture === 'object' ? Object.entries(capture).filter(([, c]) => c).map(([id, c]) => ({id, ...c})) : [];
  if (!cards.length) return failed ? {word: 'capture not known', tone: 'act', title: 'The system status could not be read'}
    : {word: 'capture …', tone: 'info', title: 'Reading the collector status'};
  const name = c => serviceLabel(c.id);
  const down = cards.filter(c => !c.resting && ['FAULT', 'UNAVAILABLE'].includes(UP(c.health)));
  if (down.length) return {word: 'capture down', tone: trading ? 'crit' : 'act', title: `Not answering: ${down.map(name).join(', ')}`};
  const late = cards.filter(c => c.freshness?.over_budget === true || UP(c.health) === 'WARN');
  if (late.length) return {word: 'capture slow', tone: 'act', title: `Needs a look: ${late.map(name).join(', ')}`};
  if (cards.some(c => c.resting)) return {word: 'capture resting', tone: 'info', title: 'The collector rests after the day’s work; the morning start starts it again'};
  return {word: 'capture OK', tone: 'ok', title: `Running: ${cards.map(name).join(', ')}`};
}

/**
 * The Data chip: {text, tone, title}. `status` = the shell's status (lib/use-shell-status.js: indices stamps and error,
 * the lean board view `operations`, its failure, the status read time `at`); `closed` = the market is closed (the
 * session chip's phase); `wsDown` = the Kite stream is down; `staleSeconds` = the one quote stale limit.
 */
export function dataFreshness({status, now, closed = false, wsDown = false, staleSeconds = null}) {
  const statusAge = Number.isFinite(status?.at) && Number.isFinite(now) ? Math.max(0, Math.round((now - status.at) / 1000)) : null;
  const readLine = statusAge === null ? 'status not read yet' : `status read ${durationText(statusAge)} ago`;
  const served = status?.operations?.header?.data;
  if (served && typeof served.prices === 'string' && typeof served.capture === 'string') {
    return {text: `${served.prices} · ${served.capture}`, tone: served.tone || 'info', title: [served.title, readLine].filter(Boolean).join(' · ')};
  }
  const prices = pricesPart({stamps: status?.stamps, now, staleSeconds, closed, wsDown, indicesError: status?.indicesError || ''});
  const capture = capturePart(status?.operations?.capture, {failed: Boolean(status?.operationsError) && !status?.operations, trading: !closed});
  return {text: `${prices.word} · ${capture.word}`, tone: worst(prices.tone, capture.tone), title: `${prices.title} · ${capture.title} · ${readLine}`};
}
