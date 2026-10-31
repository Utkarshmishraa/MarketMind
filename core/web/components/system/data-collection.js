// T-2124 (owner 28 Oct 2026): System › Health "Data collection" card model. Pure: it turns GET
// /api/operations/data-collection (core/orchestrator/data_collection.py, which decides every verdict, gap and word) into
// the card's chip, lines and rows. The service's tones (act / check / ok) map onto the card tones (crit / act / ok), so
// a stale dataset is act now and a gap is watch. Nothing here decides a state or prints a raw code.
import {istDateWeekday} from '@/lib/ist-format';

const TONE = Object.freeze({act: 'crit', check: 'act', ok: 'ok'});
const LEVEL_WORD = Object.freeze({act: 'Act now', check: 'Check', ok: 'Healthy'});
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
  return {id: row.id, name: row.label, tone: TONE[row.tone] || 'act', word: row.word,
    text: newest && row.word !== 'Unavailable' ? `${row.word} · to ${newest}` : row.word,
    detail: `${held}.${row.text ? ` ${row.text[0].toUpperCase()}${row.text.slice(1)}.` : ''}`,
    attention: row.tone !== 'ok'};
}

/** Today's (or, off-market, the last day's) ticks accepted / rejected with the top reasons, in one line. */
export function ticksLine(ticks) {
  if (!ticks) return null;
  if (ticks.state === 'unavailable') return {tone: 'act', text: `Ticks: ${ticks.text}`};
  const why = (ticks.reasons || []).map(r => `${r.text} ${count(r.count)}`).join(', ');
  return {tone: ticks.rejected ? 'act' : 'ok',
    text: `Ticks ${ticks.label}: ${count(ticks.accepted)} accepted, ${count(ticks.rejected)} rejected${why ? ` (${why})` : ''}`};
}

/** The card: chip word and tone, the phase line, the headline, the rows (service order) and the ticks line. */
export function dataCollectionCard(view, {failed = false, loading = false} = {}) {
  if (failed && !view) return {state: 'na', tone: 'act', word: 'Unavailable', lines: ['The data collection read did not answer.'], rows: [], ticks: null};
  if (!view) return {state: loading ? 'loading' : 'na', tone: 'info', word: null, lines: [loading ? 'Reading what each dataset holds…' : 'No data collection read yet.'], rows: [], ticks: null};
  const rows = (view.datasets || []).map(datasetRow);
  const window = view.window?.from ? `Gaps are checked over the last ${view.window.sessions} trading sessions, ${dayText(view.window.from, view.window.to)} to ${dayText(view.window.to)}.` : null;
  return {state: 'ok', tone: TONE[view.level] || 'act', word: LEVEL_WORD[view.level] || 'Check',
    lines: [view.phase_text, view.headline, window].filter(Boolean), rows, ticks: ticksLine(view.ticks),
    asOf: view.computed_at || null};
}
