// T-3765 (the opportunity board): the words of GET /api/ideas/opportunities for the Ideas section and Home's one line.
// Pure: the served body in, display rows out. The server ranks (grade first, then the distance to the trigger; ideas/opportunities.py);
// nothing here reorders, sizes or decides. Decision support only: it never alerts, approves or orders anything.

import {researchLabel} from '@/lib/research-label.js';

export const OPPORTUNITIES_PATH = '/api/ideas/opportunities';

const GRADE_WORDS = Object.freeze({'PROVEN': 'Proven', 'SMALL EDGE': 'Small edge', 'NO EDGE': 'No edge yet', 'NOT TESTED': 'Not tested'});
const GRADE_TONES = Object.freeze({'PROVEN': 'ok', 'SMALL EDGE': 'info', 'NO EDGE': 'mute', 'NOT TESTED': 'mute'});

/** The grade in the Backtest page's words; an unknown word is "Not tested", never an edge. */
export const gradeWord = grade => GRADE_WORDS[grade] || GRADE_WORDS['NOT TESTED'];

/** How far the price is from the level that fires the rule, as the scanner measured it (0 = a candle already closed beyond it). */
export function distanceText(pct) {
  const n = Number(pct);
  if (pct === null || pct === undefined || !Number.isFinite(n)) return 'trigger not read';
  return n === 0 ? 'at its trigger' : `${Math.abs(n).toFixed(2)}% from its trigger`;
}

const rowView = (r, i) => ({
  key: `${r.name}-${r.side}-${i}`, name: String(r.name || ''), side: String(r.side || ''), grade: gradeWord(r.grade),
  tone: GRADE_TONES[r.grade] || 'mute', distance: distanceText(r.distance_pct), why: r.why_not || '',
  strength: r.strength || '',   // T-3767: against its sector, in points (words as served)
  unusual: Array.isArray(r.unusual) ? r.unusual : [],   // T-3763: the bar that just closed is big for this time of day (words as served)
});

/** The section's body: `state` ('none' before the first scan, 'ready'), the ranked rows, the unproven group (kept folded
 *  by the section), the silence pointer, the scope and sample size, and the label saying what the order is. */
export function boardView(body) {
  if (!body) return null;
  if (body.state !== 'READY') return {state: 'none', note: body.note || '', label: researchLabel(body.label), scope: body.scope || '', ranked: [], unproven: [], near: [], silence: '', sample: '', dayShape: []};
  const s = body.sample || {};
  const sample = Number.isFinite(s.listed) ? `${s.listed} names listed${Number.isFinite(s.scanned) ? ` of ${s.scanned} scanned` : ''}` : '';
  return {state: 'ready', note: body.grades_note || '', label: researchLabel(body.label), scope: body.scope || '', sample,
    ranked: (body.ranked || []).map(rowView), unproven: (body.unproven || []).map(rowView), near: body.near || [], silence: body.silence || '',
    dayShape: body.day_shape || []};
}

/** Home's one line: how many verified names are near a trigger (named), else the silence pointer; null before a read. */
export function homeLine(body) {
  if (!body) return null;
  if (body.state !== 'READY') return {text: 'Opportunities: ranked once the market is scanning', tone: 'mute'};
  const near = body.near || [];
  if (near.length) return {text: `Opportunities: ${near.length} verified ${near.length === 1 ? 'name' : 'names'} near a trigger (${near.slice(0, 3).join(', ')}${near.length > 3 ? ', …' : ''})`, tone: 'info'};
  return {text: 'Opportunities: nothing verified is near a trigger', tone: 'mute'};
}
