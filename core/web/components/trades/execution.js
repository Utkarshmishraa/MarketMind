// T-977 (restored 11 Nov 2026 from the old Trades page, components/personal/execution.js before the 8 Nov rebuild): the
// execution facts of a closed leg, as the trades service serves them (`execution` on GET /api/trades/personal/closed/{id},
// from your own Kite order history and the recorded quote at placement), and the range's exit-wait pattern line
// (`execution_summary` of the range read). Pure view model: plain facts and the service's lesson line, never advice;
// nothing here places, modifies or cancels an order.
import {formatNumber} from '@/lib/ui-core/intl-cache.js';
import {istClock} from '@/lib/ist-format';

const DASH = '—';
const num = v => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));
const rs = v => (num(v) ? `₹${formatNumber(v, 'en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : DASH);

export function istHMS(iso) {
  if (!iso) return DASH;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? DASH : istClock(d, true);
}

export function fmtWait(seconds) {
  if (!num(seconds)) return DASH;
  const s = Math.round(Number(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60), r = s % 60;
  if (m < 60) return r ? `${m} min ${r} s` : `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

const BAND = {THIN: 'thin', LIQUID: 'liquid', UNKNOWN: 'volume not recorded'};

function row(role, f) {
  const book = f.book_at_placement;
  const touch = f.vs_touch;
  const liq = f.liquidity || {};
  return {
    key: `${role}-${f.placed_at}`, role, order: `${f.side || DASH} ${f.order_type || ''}`.trim(),
    placed: istHMS(f.placed_at), filled: istHMS(f.filled_at), wait: fmtWait(f.wait_s),
    limit: rs(f.limit_price) + (num(f.final_price) && num(f.limit_price) && Number(f.final_price) !== Number(f.limit_price) ? ` → ${rs(f.final_price)}` : ''),
    book: book ? `bid ${rs(book.bid)} / ask ${rs(book.ask)} · recorded ${istHMS(book.recorded_at)}` : `not recorded${f.book_reason ? ` (${f.book_reason})` : ''}`,
    touch: touch ? `${rs(touch.gap)} ${touch.words}` : DASH,
    changes: String(f.modifications ?? 0),
    cancelled: (f.cancelled_attempts || []).length
      ? f.cancelled_attempts.map(a => `${String(a.status || '').toLowerCase()} ${rs(a.price)} placed ${istHMS(a.placed_at)}`).join('; ') : 'none',
    liquidity: num(liq.day_lots) ? `${formatNumber(liq.day_lots, 'en-IN', {maximumFractionDigits: 1})} lots ${liq.final ? 'all day' : `by ${istHMS(liq.as_of)}`} · ${BAND[liq.band] || DASH}` : BAND.UNKNOWN,
  };
}

/** {available, reason, lesson, entryLesson, volume, rows, basis} for the trade file's Execution block. `volume` is the
 *  contract's day volume said once (owner 21 Nov 2026: the entry and the exit line each repeated it). */
export function executionOf(p) {
  const ex = p?.execution;
  if (!ex) return {available: false, reason: 'your trade record has no execution facts for this trade', rows: []};
  if (ex.status !== 'AVAILABLE') return {available: false, reason: ex.reason || 'not available', rows: []};
  return {available: true, lesson: ex.lesson || null, entryLesson: ex.entry_lesson || null, volume: ex.volume || null, basis: ex.basis || '',
    rows: [...(ex.entries || []).map(f => row('Entry', f)), ...(ex.exits || []).map(f => row('Exit', f))]};
}

/** The range's exit-wait pattern line, or null when the body has none. */
// UI spec TH5 (16 Nov: "Range · Exits that waited more than 30 s: 19 of 261 (thin contracts 4 of 8, median 35 s; liquid
// con…"): the pattern as fact tiles from the summary's own fields (cut_s, exits, waited_over_cut, bands[]); the served
// sentence stays the tooltip. {text, title, tiles}.
const BAND_WORDS = {THIN: 'Thin contracts', LIQUID: 'Liquid contracts', UNKNOWN: 'No recorded volume'};
export function executionPattern(summary) {
  if (!summary || typeof summary.text !== 'string') return null;
  const n = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const tiles = n(summary.exits) ? [
    {key: 'slow', label: `Slow exits (over ${n(summary.cut_s) ?? '—'} s)`, value: `${n(summary.waited_over_cut) ?? 0} of ${summary.exits}`},
    ...(Array.isArray(summary.bands) ? summary.bands : []).map(b => ({key: `band-${b.band}`, label: BAND_WORDS[b.band] || 'Other contracts',
      value: `${n(b.waited_over_cut) ?? 0} of ${n(b.exits) ?? 0} slow`, foot: n(b.median_wait_s) !== null ? `median wait ${b.median_wait_s} s` : undefined}))] : [];
  return {text: summary.text, title: tiles.length ? [summary.text, summary.cut_basis].filter(Boolean).join(' · ') : summary.cut_basis || '', tiles};
}
