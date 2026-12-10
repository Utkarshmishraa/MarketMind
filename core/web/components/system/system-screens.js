// System › Services and jobs (Jobs joined Services; this was System ›
// Health) on the one-layout template. Pure (unit-tested in tests/t1403-page-screens.test.js). Inputs are the read bodies as
// they arrive: the operations board (GET /api/ideas/operations/board: header + one card per service). The jobs' KPIs and rows
// are components/system/jobs-model.js; Kite API use is System › Kite and accounts; incidents are Health's. Formatting and
// colour rules only: every state comes from the server.
import {mapSystemCard} from '@/components/ai/model';
import {plainText} from '@/lib/plain-words';
import {isoDaysInWords} from '@/lib/ist-format';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
/** T-3960: a served sentence in plain words: codes said as words ('mood_history' -> 'mood history'), days as 'Mon 16 Nov'. */
const said = text => (typeof text === 'string' ? isoDaysInWords(plainText(text)) : text);

/** The stale limit of System figures: the board is polled every 15 s; over 2 minutes old is stale. */
export const SYSTEM_STALE_AFTER_S = 120;
const OVERALL = {OK: ['Running', 'ok'], DEGRADED: ['Slow', 'act'], FAULT: ['Fault', 'crit']};

/** the ONE colour of a service health answer (OK / WARN / FAULT); the KPI tiles and the cards both use it. */
// owner 10 Nov 2026: RESTING = a service the rest cycle stopped on purpose (the board's card.resting): information, no restart
export const HEALTH_TONE = Object.freeze({OK: 'ok', WARN: 'act', FAULT: 'crit', RESTING: 'ok'});
export const healthTone = health => HEALTH_TONE[String(health || '').toUpperCase()] || 'act';
/** the ONE plain word of a service health answer; every health chip on System prints it (the Nightly
 *  jobs card and the service cards agree, no raw WARN / FAULT code on screen). */
export const HEALTH_WORDS = Object.freeze({OK: 'OK', WARN: 'Warning', FAULT: 'Error', UNAVAILABLE: 'Unavailable', RESTING: 'Resting'});
export const healthWord = health => HEALTH_WORDS[String(health || '').toUpperCase()] || 'Unknown';

/**
 * the parts the Overall tile names. The slowing cards
 * (header.degrading, as card labels) first; when the board is not OK but no card is slowing, the cards whose health is
 * not OK (the AI is its own page, /ai). The drawer lists them all.
 */
export function overallParts(board) {
  const cards = list(board?.cards);
  const labels = Object.fromEntries(cards.map(c => [c?.id, c?.label || c?.id]));
  // (live 24 Oct: "Overall Fault · Market data" while the Market data card said OK; the FAULT came from the
  // expired Kite login, which no card shows): a FAULT names the parts that FAULT, from the server's header.causes
  // (system-status sources and faulting cards); a slowing card never explains a FAULT.
  if (String(rec(board?.header).overall || '').toUpperCase() === 'FAULT') {
    const causes = list(rec(board?.header).causes).filter(c => String(c?.status || '').toUpperCase() === 'FAULT');
    const faulting = cards.filter(c => c?.id !== 'ai' && String(c?.health || '').toUpperCase() === 'FAULT').map(c => c.label || c.id);
    const names = [...new Set([...causes.map(c => c.label || c.id), ...faulting])];
    if (names.length) return {names, word: 'fault', heading: 'Fault', reasons: causes.filter(c => c.reason).map(c => `${c.label || c.id}: ${c.reason}`), none: 'no part named'};
  }
  // what the tile and the drawer say when nothing is named (one text for both)
  const none = String(rec(board?.header).overall || '').toUpperCase() === 'OK' ? 'all parts OK' : 'no part named';
  const slow = list(rec(board?.header).degrading).map(id => labels[id] || String(id));
  // T-3809 (live 19 Nov: 'Overall Slow' with no word on why): each slowing card's own reasons, in words
  const slowIds = new Set(list(rec(board?.header).degrading).map(String));
  const slowReasons = cards.filter(c => slowIds.has(String(c?.id))).flatMap(c => list(c?.degrading_reasons).map(r => `${c.label || c.id}: ${said(r)}`));
  if (slow.length) return {names: slow, word: 'slow', heading: 'Slow', reasons: slowReasons, none};
  const failing = cards.filter(c => c?.id !== 'ai' && ['WARN', 'FAULT'].includes(String(c?.health || '').toUpperCase()));
  if (failing.length) return {names: failing.map(c => c.label || c.id), word: 'to check', heading: 'To check', reasons: [], none};
  // a board that is not OK while every card
  // is OK names the server's own causes (header.causes: server errors, slow pages and APIs) with their reasons
  const causes = list(rec(board?.header).causes).filter(c => ['WARN', 'FAULT'].includes(String(c?.status || '').toUpperCase()));
  return {names: [...new Set(causes.map(c => c.label || c.id))], word: 'to check', heading: 'To check',
    reasons: causes.filter(c => c.reason).map(c => `${c.label || c.id}: ${c.reason}`), none};
}

/** The Overall tile's change line: the part's name ("Market data"; more: "Market data +2"), fitting its 12 characters. */
export function overallChange(board) {
  const {names, none} = overallParts(board);
  if (!names.length) return none;
  return `${names[0]}${names.length > 1 ? ` +${names.length - 1}` : ''}`;
}

/**
 * The System › Services and jobs KPI that is the services' own: Overall (the worst of the service cards). The other tiles
 * were the Jobs tab's (T-3409: their facts are the jobs' cards on Health). `board` is the body (undefined while not read, null when the read failed).
 * Nightly jobs (the jobs' tiles say it), Incidents today (Health's), Kite API use (Kite and accounts) and Data
 * (the Data collection card) are gone from here.
 */
export function overallKpi({board, failed = false}) {
  const header = rec(board?.header);
  const source = 'operations/board header.overall';
  const help = 'Is every part of MarketMind running: the worst of the service cards below.';
  if (!board) return failed ? {id: 'overall', label: 'Overall', value: null, reason: 'the operations board did not answer', help, source}
    : {id: 'overall', label: 'Overall', value: null, loading: true, help, source};
  const overall = OVERALL[header.overall];
  // T-3637 (owner 15 Nov 2026: a Fault tile off-market did not say what the fault is): beside the part's name, the
  // server's own words for it, on the tile's title and in its drawer (the change line stays a few characters)
  const parts = overall && header.overall !== 'OK' ? overallParts(board) : null;
  const why = parts?.reasons?.length ? plainText(parts.reasons.join('; ')) : '';
  return {id: 'overall', label: 'Overall', value: overall ? overall[0] : 'Unknown', state: overall ? overall[1] : 'act',
    change: overall ? overallChange(board) : 'not reported', ...(why ? {reason: why} : {}),
    asOf: board.computed_at || null, staleAfterS: SYSTEM_STALE_AFTER_S, help, source};
}

/** One card per platform service (the AI is its own page, /ai): the answer first (Running / Check), then how slow its
 *  replies are and the data age. */
/** T-4304 (live review 20 Nov 2026: Ideas 15, Market data 17, Broker 16 restarts in 24 h, every state 'OK'): a service that
 *  restarts more than this many times in 24 h, on its own or with the whole app, is not simply OK. A reading threshold
 *  for the page (no market or trading value), taken from the review's expected behaviour. */
export const RESTARTS_OFTEN = 2;
export const restartCount = value => { const n = Number(String(value ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };
export const restartsOften = svc => svc.health !== 'RESTING'
  && ['restarts', 'stack_restarts'].some(key => restartCount(svc.stats.find(s => s.key === key)?.value) > RESTARTS_OFTEN);
/** T-4227 (live 10 Dec 2026: tile '7 of 7 · 1 to check' beside the card's '1 of 7 fine'): ONE rule of "fine", read by the
 *  Services card, its rows and the Services tile. */
export const serviceFine = svc => (svc.health === 'OK' || svc.health === 'RESTING') && !svc.degrading && !restartsOften(svc);

export function serviceCards(board) {
  return list(board?.cards).filter(c => c?.id !== 'ai').map(c => {
    const v = mapSystemCard(c, board?.computed_at || null);
    const word = v.health === 'OK' ? 'Running' : v.health === 'WARN' ? 'Check' : v.health === 'FAULT' ? 'Fault' : 'Unavailable';
    const p95 = v.stats.find(s => s.key === 'p95')?.value;
    // the foot keeps the window ("last hour"); the baseline note is a sentence for the drawer
    const [window, ...notes] = String(v.footer || '').split(' · ');
    return {
      id: `svc-${v.id}`, title: v.title, health: c?.resting === true ? 'RESTING' : v.health, word: c?.resting === true ? 'Resting' : word, degrading: v.degrading, reasons: v.reasons.map(said), message: said(v.message),
      // a card with no latency names its service in words
      line: [p95 ? `Slow replies ${p95}` : null, v.freshness?.detail || null].filter(Boolean).join(' · ') || plainText(v.service || ''),
      p95: p95 || null, age: v.freshness?.age || null, late: String(v.freshness?.state || '').toUpperCase() === 'STALE',
      stats: v.stats, sparkline: v.sparkline, sparklineLabel: v.sparklineLabel, footer: window || undefined, notes: notes.map(said), freshness: v.freshness, service: v.service, startingSince: c?.starting === true ? c.starting_since || null : null,
    };
  });
}
