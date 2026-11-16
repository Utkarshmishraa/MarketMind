// T-3418 (owner 12 Nov 2026 22:40): the Kite API list card on System › Kite and accounts, owner only. Pure helpers
// over the one read GET /api/ideas/system/kite-api (core/ideas/system_view/kite_api.py, from
// core/config/kite_api_catalogue.yaml): the status filter with its counts, each area's rows, and what a row offers
// (an on / off switch and a Test for the switchable read-only readers; a future row only its locked line).
// UI refinement K1 (review of 16 Nov 2026: ticket numbers and source paths on screen, 96 elements past the right edge):
// every served sentence of a row in words (lib/plain-words.js withoutCodes: no ticket id, a path said as its service);
// the card wraps every value (SystemScreens.module.css .group).
import {withoutCodes} from '@/lib/plain-words';
import {isoDaysInWords} from '@/lib/ist-format';

export const KITE_API_PATH = '/api/ideas/system/kite-api';
export const SWITCHES_WRITE_PATH = '/api/ideas/ui-prefs/switches';

export const STATUS_FILTERS = Object.freeze([
  ['all', 'All'], ['used', 'Used'], ['helpful', 'Helpful'], ['future', 'Future'], ['never', 'Never'],
]);
const STATUS_TONE = {used: 'ok', helpful: 'info', future: 'act', never: 'dec'};

/** The filter buttons: [{id, label, count}] (All = every row). */
export function filterButtons(body) {
  const counts = body?.counts || {};
  return STATUS_FILTERS.map(([id, label]) => ({id, label, count: id === 'all' ? Number(body?.total || 0) : Number(counts[id] || 0)}));
}

/** The documentation of a row as labelled lines (empty ones left out) and its official page. */
export function docLines(doc) {
  if (!doc) return {lines: [], url: '', retrieved: ''};
  const lines = [['What it does', doc.does], ['Inputs', doc.inputs], ['Returns', doc.fields],
    ['Rate limit', doc.rate_limit], ['How MarketMind uses it', doc.use]].filter(([, v]) => v && v !== '-')
    .map(([label, value]) => [label, withoutCodes(String(value))]);
  return {lines, url: doc.url || '', retrieved: isoDaysInWords(String(doc.retrieved || ''))};
}

/** One row as the card shows it. */
export function rowView(row) {
  const future = row.status === 'future';
  const sw = future || row.always_on ? null : row.switch;
  return {
    id: row.id,
    title: row.path ? `${row.method} ${row.path}` : row.returns,
    returns: withoutCodes(row.returns || ''),
    status: row.status, statusWord: row.status_word, tone: STATUS_TONE[row.status] || 'info',
    note: withoutCodes(row.note || ''),
    where: [...new Set((row.where || []).map((w) => withoutCodes(String(w))))].join(', '),
    rate: row.rate && row.rate !== '-' ? row.rate : '',
    switchName: sw?.own ? sw.name : null,                 // the row that owns the switch shows the control
    switchOn: sw ? sw.on : null,
    switchedWith: sw && !sw.own ? sw.name : null,         // e.g. an alert's history goes with the alerts read
    switchChanged: sw?.set_at ? `changed ${isoDaysInWords(String(sw.set_at).slice(0, 10))} ${String(sw.set_at).slice(11, 16)} by ${sw.set_by || 'the owner'}` : '',
    canTest: !future && Boolean(row.test),
    // owner 12 Nov 23:20: an API the app needs shows this line and never a switch
    alwaysOn: Boolean(row.always_on), alwaysOnLine: row.always_on ? withoutCodes(row.always_on_line || '') : '',
    // owner 23:15: the row's documentation (Kite Connect v3 docs), opened beside its switch and Test
    doc: docLines(row.doc),
  };
}

/** The areas with only the rows of ``status`` ('all' = every row); an area left empty is dropped. */
export function filteredGroups(body, status = 'all') {
  return (body?.groups || []).map(g => ({
    id: g.id, name: g.name, source: g.source,
    rows: (g.rows || []).filter(r => status === 'all' || r.status === status).map(rowView),
  })).filter(g => g.rows.length);
}

/** A test answer in one line: status, time taken, summary. */
export function testLine(answer) {
  if (!answer) return '';
  const ms = Number.isFinite(answer.ms) ? ` · ${answer.ms} ms` : '';
  const word = answer.status === 'ok' ? 'OK' : answer.status === 'switched_off' ? 'Switched off' : `Failed (${answer.status})`;
  return `${word}${ms} · ${answer.summary || ''}`;
}

/** True when the read was refused as owner only (a tester or viewer: the card is not shown). */
export const ownerOnlyRefusal = error => Number(error?.status) === 403;
