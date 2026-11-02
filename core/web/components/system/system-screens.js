// T-1403 P5 (T-1394 section 6.8): System › Services and jobs (T-2507: Jobs joined Services; T-2445: this was System ›
// Health) on the one-layout template. Pure (unit-tested in tests/t1403-page-screens.test.js). Inputs are the read bodies as
// they arrive: the operations board (GET /api/ideas/operations/board: header + one card per service). The jobs' KPIs and rows
// are components/system/jobs-model.js; Kite API use is System › Kite and accounts; incidents are Health's. Formatting and
// colour rules only: every state comes from the server.
import {mapSystemCard} from '@/components/ai/model';
import {plainText} from '@/lib/plain-words';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);

/** The stale limit of System figures: the board is polled every 15 s; over 2 minutes old is stale. */
export const SYSTEM_STALE_AFTER_S = 120;
const OVERALL = {OK: ['Running', 'ok'], DEGRADED: ['Slow', 'act'], FAULT: ['Fault', 'crit']};

/** T-1623: the ONE colour of a service health answer (OK / WARN / FAULT); the KPI tiles and the cards both use it. */
export const HEALTH_TONE = Object.freeze({OK: 'ok', WARN: 'act', FAULT: 'crit'});
export const healthTone = health => HEALTH_TONE[String(health || '').toUpperCase()] || 'act';
/** T-1809 / T-1895: the ONE plain word of a service health answer; every health chip on System prints it (the Nightly
 *  jobs card and the service cards agree, no raw WARN / FAULT code on screen). */
export const HEALTH_WORDS = Object.freeze({OK: 'OK', WARN: 'Warning', FAULT: 'Error', UNAVAILABLE: 'Unavailable'});
export const healthWord = health => HEALTH_WORDS[String(health || '').toUpperCase()] || 'Unknown';

/**
 * T-1623 (live: "Overall Slow · 1 part slow" named no part): the parts the Overall tile names. The slowing cards
 * (header.degrading, as card labels) first; when the board is not OK but no card is slowing, the cards whose health is
 * not OK (the AI card is System › AI). The drawer lists them all.
 */
export function overallParts(board) {
  const cards = list(board?.cards);
  const labels = Object.fromEntries(cards.map(c => [c?.id, c?.label || c?.id]));
  // T-1623 (live 24 Oct: "Overall Fault · Market data" while the Market data card said OK; the FAULT came from the
  // expired Kite login, which no card shows): a FAULT names the parts that FAULT, from the server's header.causes
  // (system-status sources and faulting cards); a slowing card never explains a FAULT.
  if (String(rec(board?.header).overall || '').toUpperCase() === 'FAULT') {
    const causes = list(rec(board?.header).causes).filter(c => String(c?.status || '').toUpperCase() === 'FAULT');
    const faulting = cards.filter(c => c?.id !== 'ai' && String(c?.health || '').toUpperCase() === 'FAULT').map(c => c.label || c.id);
    const names = [...new Set([...causes.map(c => c.label || c.id), ...faulting])];
    if (names.length) return {names, word: 'fault', heading: 'Fault', reasons: causes.filter(c => c.reason).map(c => `${c.label || c.id}: ${c.reason}`), none: 'no part named'};
  }
  // T-2232: what the tile and the drawer say when nothing is named (one text for both)
  const none = String(rec(board?.header).overall || '').toUpperCase() === 'OK' ? 'all parts OK' : 'no part named';
  const slow = list(rec(board?.header).degrading).map(id => labels[id] || String(id));
  if (slow.length) return {names: slow, word: 'slow', heading: 'Slow', reasons: [], none};
  const failing = cards.filter(c => c?.id !== 'ai' && ['WARN', 'FAULT'].includes(String(c?.health || '').toUpperCase()));
  if (failing.length) return {names: failing.map(c => c.label || c.id), word: 'to check', heading: 'To check', reasons: [], none};
  // T-2232 (live 29 Oct: tile "Slow · no part named", drawer "No part is slow"): a board that is not OK while every card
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
 * are the jobs' (jobs-model.js jobsKpis). `board` is the body (undefined while not read, null when the read failed).
 * T-2507: Nightly jobs (the jobs' tiles say it), Incidents today (Health's), Kite API use (Kite and accounts) and Data
 * (the Data collection card) are gone from here.
 */
export function overallKpi({board, failed = false}) {
  const header = rec(board?.header);
  const source = 'operations/board header.overall';
  const help = 'Is every part of MarketMind running: the worst of the service cards below.';
  if (!board) return failed ? {id: 'overall', label: 'Overall', value: null, reason: 'the operations board did not answer', help, source}
    : {id: 'overall', label: 'Overall', value: null, loading: true, help, source};
  const overall = OVERALL[header.overall];
  return {id: 'overall', label: 'Overall', value: overall ? overall[0] : 'Unknown', state: overall ? overall[1] : 'act',
    change: overall ? overallChange(board) : 'not reported', asOf: board.computed_at || null, staleAfterS: SYSTEM_STALE_AFTER_S, help, source};
}

/** One card per platform service (the AI card is System › AI): the answer first (Running / Check), then how slow its
 *  replies are (T-2507 8.3: "Slow replies", the p95 figure; the term itself only in the drawer) and the data age. */
export function serviceCards(board) {
  return list(board?.cards).filter(c => c?.id !== 'ai').map(c => {
    const v = mapSystemCard(c);
    const word = v.health === 'OK' ? 'Running' : v.health === 'WARN' ? 'Check' : v.health === 'FAULT' ? 'Fault' : 'Unavailable';
    const p95 = v.stats.find(s => s.key === 'p95')?.value;
    // T-2532: the foot keeps the window ("last hour"); the baseline note is a sentence for the drawer
    const [window, ...notes] = String(v.footer || '').split(' · ');
    return {
      id: `svc-${v.id}`, title: v.title, health: v.health, word, degrading: v.degrading, reasons: v.reasons, message: v.message,
      // T-1473 (live 24 Oct: 'SIGNAL_ENGINE', 'BATCH_SCHEDULER' on the cards): a card with no latency names its service in words
      line: [p95 ? `Slow replies ${p95}` : null, v.freshness?.detail || null].filter(Boolean).join(' · ') || plainText(v.service || ''),
      p95: p95 || null, age: v.freshness?.age || null, late: String(v.freshness?.state || '').toUpperCase() === 'STALE',
      stats: v.stats, sparkline: v.sparkline, sparklineLabel: v.sparklineLabel, footer: window || undefined, notes, freshness: v.freshness, service: v.service,
    };
  });
}

// T-2163 (System Health CLS 0.06-0.25 live: the service cards jumped places about 1 s after load): the cards are ordered
// by urgency (lib/urgency orderedSections) and are as tall as their content (T-2115), so a read that lands after the grid
// is placed re-ranks the cards (the nightly jobs and data collection set their cards' urgency) or grows a card in place,
// and every card after it moves. The grid is placed once each read that decides a card's place or size has answered or
// failed. isFetched stays true once a read has answered or failed (a failed read that a card retries never unplaces the
// grid). The restart rules are not waited for: they only fill a drawer (T-1519).
const settledRead = q => Boolean(q && (q.isFetched || q.status !== 'pending'));
export function healthPlaced({board, batch, collection}) {
  // no collection: a page that does not read it (Health reads no data collection)
  return settledRead(board) && settledRead(batch) && (!collection || settledRead(collection));
}
