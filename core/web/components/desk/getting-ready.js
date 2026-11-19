// T-3973 (the 17 Nov channel study: a heads-up about 6 minutes before each idea): the scanner's nearest names as a quiet
// "Getting ready" part of Ideas: each name, its side in plain words, how far it is from its level and what has to happen
// (the served words, ideas/desk_view.py scanner_line.ready); no sound, never an alert or a trade. Pure.
import {ageText} from './desk-view-model';

/** -> {title, rows: [{key, name, side, distance, needs}], note, tail} or null when the build served none (an older server,
 *  or nothing near a level: the one Next up line shows instead). */
export function gettingReady(body, now) {
  const s = body?.scanner;
  const rows = (Array.isArray(s?.ready) ? s.ready : []).filter(r => r && r.symbol && typeof r.needs === 'string' && r.needs)
    .map(r => ({key: `${r.symbol}:${r.side}`, name: String(r.symbol), side: String(r.side || ''), needs: r.needs,
      distance: Number(r.distance_pct) > 0 ? `${Number(r.distance_pct).toFixed(1)} % from its level` : 'at its level'}));
  if (!rows.length) return null;
  const age = ageText(s.at, now);
  const count = Number.isFinite(Number(s.scanned)) ? `${Number(s.scanned)} scanned` : null;
  return {title: 'Getting ready', rows, note: 'No sound: a name near its level, not an alert.', tail: [count, age ? `${age} ago` : null].filter(Boolean).join(', ')};
}
