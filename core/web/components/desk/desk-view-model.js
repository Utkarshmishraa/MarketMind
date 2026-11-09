// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk page's own small view model over the ONE prepared read
// GET /api/ideas/desk/view (core/ideas/desk_view.py builds every row: label, numbers, one status word, the band). This
// file only groups the served rows into the three sections, says when a part could not be read, and works out ages.
// It never imports the shared desk brain (lib/desk-logic). Pure: no DOM, fetch, storage or clock of its own.
import {coarseDuration} from '@/lib/ui-core/age.js';

export const DESK_VIEW_PATH = '/api/ideas/desk/view';
export const DESK_VIEW_KEY = Object.freeze(['desk-view']);
/** the safety poll while the event stream is down (the stream's desk_view_changed re-reads it at once when it is up) */
export const DESK_VIEW_POLL_MS = 15_000;

// the three bands, ranked; info starts folded (owner 8 Nov: act-now / watch / info)
export const BANDS = Object.freeze([
  {id: 'act', title: 'Act now', open: true},
  {id: 'watch', title: 'Watch', open: true},
  {id: 'info', title: 'Info', open: false},
]);
const PART_WORDS = Object.freeze({ideas: 'Ideas', positions: 'Your positions', alerts: 'Alerts', index: 'Index prices',
  watch: 'Watch list'});

/** The KPI line as served (numbers only): "Ready 2 · Alerts today 51 · ...". A viewer's stripped read has no owner figures. */
export function kpiLine(body) {
  return (Array.isArray(body?.kpis) ? body.kpis : []).filter(k => k && k.label).map(k => ({key: k.key, text: `${k.label} ${k.value}`}));
}

/** The index line as served: one entry per index ("NIFTY 50 24,986.40 · -43.95 (-0.18%) · down · close 8 Nov 15:53"). */
export function indexLine(body) {
  return (Array.isArray(body?.index) ? body.index : []).filter(i => i && i.label).map(i => ({key: i.key, text: `${i.label} ${i.value}`, direction: i.direction || null}));
}
// the tone of a status word (presentation only; the word itself comes from the server)
const TONES = Object.freeze({'Ready': 'act', 'At stop': 'crit', 'New': 'act', 'Stale': 'warn', 'Thin': 'warn', 'Blocked': 'warn'});

export const toneOf = status => TONES[status] || 'info';

/** The served rows in their three bands (server order kept). A body without rows gives three empty bands. */
export function deskSections(body) {
  const rows = Array.isArray(body?.rows) ? body.rows : [];
  return BANDS.map(b => ({...b, rows: rows.filter(r => r && r.band === b.id)}));
}

/** One line per part the server could not build: "Your positions could not be read: <reason>". A part a viewer may not
 * see (stripped to null) says nothing. */
export function partLines(body) {
  const parts = body?.parts && typeof body.parts === 'object' ? body.parts : {};
  return Object.entries(parts).filter(([, p]) => p && p.state === 'error')
    .map(([name, p]) => ({key: name, text: `${PART_WORDS[name] || 'Part'} could not be read: ${p.reason || 'no reason given'}`}));
}

/** "1 min", "4 min", "2 h", "3 d" since `at` (ISO), the app's one coarse age (lib/ui-core/age.js); null when unknown. */
export function ageText(at, now) {
  const t = Date.parse(at || '');
  return Number.isFinite(t) && Number.isFinite(now) ? coarseDuration((now - t) / 1000) : null;
}

/** The row's numbers as one line ("Entry 120.50 · Stop 101.25 · T1 140.00"), its age last. */
export function numbersLine(row, now) {
  const parts = (Array.isArray(row?.numbers) ? row.numbers : []).map(n => `${n.name} ${n.value}`);
  const age = ageText(row?.at, now);
  return [...parts, ...(age ? [age] : [])].join(' · ');
}

/** The row a ?focus= request (the shell's alert button) opens: a row whose key names it, else the first act-now row. */
export function focusRow(body, focus) {
  if (!focus) return null;
  const rows = Array.isArray(body?.rows) ? body.rows : [];
  const id = String(focus);
  return rows.find(r => String(r.key).endsWith(`:${id}`)) || (id === 'latest' ? rows.find(r => r.band === 'act') || null : null);
}

/** Every string the page draws from one body (the screen-words test: no ticket numbers or internal codes). */
export function screenStrings(body, now) {
  const out = [...partLines(body).map(p => p.text), ...BANDS.map(b => b.title), ...kpiLine(body).map(k => k.text),
    ...indexLine(body).map(i => i.text)];
  for (const r of Array.isArray(body?.rows) ? body.rows : []) out.push(r.label, r.status, r.why || '', numbersLine(r, now));
  if (body?.day?.text) out.push(body.day.text);
  return out.filter(Boolean);
}
