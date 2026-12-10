// System › Health "Data collection" card model. Pure: it turns GET
// /api/ideas/operations/data-collection (core/orchestrator/data_collection.py, which decides every verdict, gap and word) into
// the card's chip, lines and rows. The service's tones (act / check / ok) map onto the card tones (crit / act / ok), so
// a stale dataset is act now and a gap is watch. Nothing here decides a state or prints a raw code.
import {istDateWeekday} from '@/lib/ist-format';

const TONE = Object.freeze({act: 'crit', check: 'act', ok: 'ok'});
const LEVEL_WORD = Object.freeze({act: 'Act now', check: 'Check', ok: 'Healthy'});
const LEVEL = Object.freeze({act: 'act', check: 'watch', ok: 'info'});
const count = n => (Number.isFinite(n) ? Math.round(n).toLocaleString('en-IN') : '—');

/** 'Wed 28 Oct' of a session date (ISO), with the year when it differs from `refIso`'s. */
export function dayText(iso, refIso = null) {
  const text = iso ? istDateWeekday(`${iso}T12:00:00+05:30`) : '';
  if (!text) return null;
  return refIso && iso.slice(0, 4) !== refIso.slice(0, 4) ? `${text} ${iso.slice(0, 4)}` : text;
}

/** One dataset row: name, the verdict with its newest session, and the detail line (sessions held, the gaps). */
export function datasetRow(row) {
  const newest = dayText(row.newest_session);
  const first = dayText(row.first_session, row.newest_session);
  const held = row.sessions == null ? 'no sessions held'
    : `${count(row.sessions)} sessions${row.count_basis === 'span' ? ' in the span' : ''}${first ? `, ${first} to ${newest}` : ''}`;
  const text = newest && row.word !== 'Unavailable' ? `${row.word} · to ${newest}` : row.word;
  const detail = `${held}.${row.text ? ` ${row.text[0].toUpperCase()}${row.text.slice(1)}.` : ''}`;
  // the glance row shows the verdict word with its level; the sentence (text and detail) opens in the drawer
  return {id: row.id, name: row.label, level: LEVEL[row.tone] || 'watch', word: row.word, text, detail,
    sentence: `${row.label}: ${text}. ${detail}`, attention: row.tone !== 'ok'};
}

/** Today's (or, off-market, the last day's) ticks accepted / rejected with the top reasons: the line (the drawer's) and the
 *  glance row's label and value ("8,12,345 accepted · 7 rejected"). */
export function ticksLine(ticks) {
  if (!ticks) return null;
  // off-market the night rest stops the collector on purpose: resting is information, never "Not read"
  if (ticks.state === 'resting') return {level: 'info', label: 'Ticks', value: 'Resting', text: `Ticks: ${ticks.text}.`};
  if (ticks.state === 'unavailable') return {level: 'watch', label: 'Ticks', value: 'Not read', text: `Ticks: ${ticks.text}`};
  const why = (ticks.reasons || []).map(r => `${r.text} ${count(r.count)}`).join(', ');
  return {level: ticks.rejected ? 'watch' : 'info', label: `Ticks ${ticks.label}`,
    value: `${count(ticks.accepted)} accepted · ${count(ticks.rejected)} rejected`,
    text: `Ticks ${ticks.label}: ${count(ticks.accepted)} accepted, ${count(ticks.rejected)} rejected${why ? ` (${why})` : ''}`};
}

/** The last session's Kite minute backfill, in the service's words: a row of its own that never changes the card's level. */
export function backfillLine(backfill) {
  if (!backfill || !backfill.text) return null;
  return {level: LEVEL[backfill.tone] || 'watch', label: backfill.label, value: `${backfill.word} · ${dayText(backfill.session) || ''}`.trim(), text: backfill.text};
}

/** T-3737: the last session's data-quality measurement, one sentence per index in the service's words. */
export function qualityLine(quality) {
  if (!quality?.lines?.length) return null;
  return {level: LEVEL[quality.tone] || 'watch', label: quality.label, value: `${quality.word} · ${dayText(quality.session) || ''}`.trim(),
    text: `${quality.label}. ${quality.lines.join('. ')}.`, lines: quality.lines};
}

/** MVP-008: the collector's raw capture verdict (a data failure is act now, never a quiet market), in the service's words. */
export function captureLine(raw) {
  if (!raw || !raw.word) return null;
  return {level: LEVEL[raw.tone] || 'watch', label: raw.label || 'Raw market capture', value: raw.word, text: `${raw.label || 'Raw market capture'}: ${raw.text || raw.word}`};
}

/** T-4075: today's breaks of the live feed and their refill, in the service's words. */
export function breaksLine(breaks) {
  if (!breaks?.text) return null;
  return {level: LEVEL[breaks.tone] || 'watch', label: breaks.label, value: breaks.word, text: breaks.text};
}

const ROW_LEVELS = new Set(['act', 'watch', 'info']);

/** T-3515: captured vs not captured per exchange and strike band, in the service's words (never a 'complete' claim). */
export function coverageLines(raw) {
  return (raw?.coverage_rows || []).filter(r => r && r.text).map(r => ({key: r.key, label: r.label, value: r.value,
    level: ROW_LEVELS.has(r.level) ? r.level : 'watch', text: r.text}));
}

/** T-3856: one row per Kite connection of the collector (the live stream, then each capture connection) with the account
 *  whose key it runs on, in the service's words (never worked out here). */
export const connectionLines = raw => (raw?.connection_rows || []).filter(r => r && r.text).map(r => ({key: r.key, label: r.label, value: r.value,
  level: ROW_LEVELS.has(r.level) ? r.level : 'watch', text: r.text}));

/** T-3660: one row per recorded index (the service's words: its ticks held, or "Not recorded"; never a 0). */
export const indexLines = raw => (raw?.index_rows || []).filter(r => r && r.text).map(r => ({key: r.key, label: r.label, value: r.value,
  level: ROW_LEVELS.has(r.level) ? r.level : 'watch', text: r.text}));

/** The card: chip word and tone, the phase line, the headline, the rows (service order) and the ticks line. */
export function dataCollectionCard(view, {failed = false, loading = false} = {}) {
  if (failed && !view) return {state: 'na', tone: 'act', word: 'Unavailable', lines: ['The data collection read did not answer.'], rows: [], ticks: null};
  if (!view) return {state: loading ? 'loading' : 'na', tone: 'info', word: null, lines: [loading ? 'Reading what each dataset holds…' : 'No data collection read yet.'], rows: [], ticks: null};
  const rows = (view.datasets || []).map(datasetRow);
  const window = view.window?.from ? `Gaps are checked over the last ${view.window.sessions} trading sessions, ${dayText(view.window.from, view.window.to)} to ${dayText(view.window.to)}.` : null;
  return {state: 'ok', tone: TONE[view.level] || 'act', word: LEVEL_WORD[view.level] || 'Check',
    lines: [view.phase_text, view.headline, window].filter(Boolean), rows, ticks: ticksLine(view.ticks), backfill: backfillLine(view.backfill), quality: qualityLine(view.quality), capture: captureLine(view.raw_capture), breaks: breaksLine(view.feed_breaks), coverage: coverageLines(view.raw_capture), connections: connectionLines(view.raw_capture), indices: indexLines(view),
    asOf: view.computed_at || null};
}
