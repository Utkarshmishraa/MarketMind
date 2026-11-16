// T-3747: the market mood's view model (pure, tested in tests/mood-view.test.jsx). The mood is a labelled read from
// measurable parts, information only: nothing here changes an idea, its band or its status. Words only: event classes
// and part names arrive as words or are turned into words here; no code reaches the screen.
import {indexRoot} from '@/lib/indices.js';

const TONE = {ok: 'ok', dec: 'dec', info: 'info'};

/** Plain words of a stored class name ('ORDER_WIN' -> 'order win'). */
export const classWords = name => String(name || 'unknown').toLowerCase().replace(/_/g, ' ');

/** The underlying a mood is read for: an index name or root, an option or future's root, or a stock symbol. */
export function moodSymbol(name) {
  const raw = String(name || '').replace(/^[A-Z]+:/, '').trim().toUpperCase();
  if (!raw) return null;
  const root = indexRoot(raw);
  if (root) return root;
  const m = raw.match(/^([A-Z][A-Z&-]*?)\d{2}(?:[A-Z]{3}|[0-9OND]\d{2})[0-9.]*(?:CE|PE|FUT)$/);
  if (m) return indexRoot(m[1]) || m[1];
  return /^[A-Z][A-Z0-9&-]{0,29}$/.test(raw) ? raw : null;
}

/** The one-line read: 'Market mood: Bearish · 4 of 6 parts', its tone and its time words. */
export function moodLine(mood) {
  if (!mood || !mood.label) return null;
  const text = `Market mood: ${mood.label} · ${mood.confidence || '0 of 0 parts'}`;
  const drivers = (mood.drivers || []).join(', ');
  const against = (mood.against || []).join(', ');
  const title = [drivers && `Led by ${drivers.toLowerCase()}`, against && `against: ${against.toLowerCase()}`,
    'Information only: it never changes an idea.'].filter(Boolean).join('. ');
  return {text, tone: TONE[mood.tone] || 'info', when: mood.as_of_label || '', title};
}

const SIGN = r => (r > 0 ? `+${r}` : String(r));

/** One row per part: its name, its reading in words (or why it has none) and its record sentence. */
export function partRows(mood) {
  const record = mood?.record?.parts || {};
  return (mood?.parts || []).map(p => {
    const lean = p.reading == null ? 'no reading' : p.reading > 0 ? 'bullish' : p.reading < 0 ? 'bearish' : 'neutral';
    return {key: p.key, label: p.name, value: p.reading == null ? 'No data' : `${SIGN(p.reading)} ${lean}`,
      tone: p.reading == null ? 'info' : p.reading > 0 ? 'ok' : p.reading < 0 ? 'dec' : 'info',
      sentence: [p.reason, record[p.key]?.text].filter(Boolean).join(' ')};
  });
}

/** The positioning facts of an index as label / value rows (PCR named by its basis, walls, IV rank or its floor). */
export function positioningRows(mood) {
  const f = (mood?.parts || []).find(p => p.key === 'positioning')?.facts;
  if (!f || !f.walls) return [];
  const rows = [];
  if (f.pcr_oi != null) rows.push({label: 'Put-call ratio (open interest)', value: String(f.pcr_oi)});
  if (f.pcr_volume != null) rows.push({label: 'Put-call ratio (volume)', value: String(f.pcr_volume)});
  rows.push({label: 'Call wall / put wall', value: `${f.walls.call_wall ?? 'none'} / ${f.walls.put_wall ?? 'none'}`});
  const shift = (s, when) => s && (s.call_wall != null || s.put_wall != null)
    ? rows.push({label: `Walls moved since ${when}`, value: `calls ${SIGN(s.call_wall ?? 0)}, puts ${SIGN(s.put_wall ?? 0)}`}) : null;
  shift(f.walls_shift_since_open, 'the first read today');
  shift(f.walls_shift_since_yesterday, 'yesterday');
  if (f.max_pain != null) rows.push({label: 'Max pain', value: String(f.max_pain)});
  if (f.atm_iv != null) rows.push({label: 'At-the-money implied volatility', value: `${f.atm_iv} %`});
  const r = f.iv_rank || {};
  rows.push({label: 'Implied volatility rank', value: r.status === 'OK' ? `${r.rank} (percentile ${r.percentile}, ${r.sessions} sessions)`
    : `Not enough data: ${r.sessions ?? 0} of ${r.min_sessions ?? '?'} sessions stored`});
  if (f.skew != null) rows.push({label: 'Skew (put minus call volatility)', value: `${SIGN(f.skew)} points`});
  for (const [side, word] of [['ce', 'Calls'], ['pe', 'Puts']]) {
    if (f.buildup?.[side]) rows.push({label: `${word} build-up`, value: f.buildup[side]});
  }
  return rows;
}

/** The day's news flow by category and class, in words, with each class's measured past move or its floor. */
export function newsFlowRows(flow) {
  if (!flow) return [];
  const rows = Object.entries(flow.by_category || {}).map(([k, n]) => ({label: classWords(k), value: `${n} stories`}));
  const tone = flow.tone || {};
  rows.push({label: 'Tone', value: `${tone.POSITIVE || 0} positive, ${tone.NEGATIVE || 0} negative, ${tone.MIXED || 0} mixed`});
  return rows;
}

export function classEffectRows(mood) {
  const f = (mood?.parts || []).find(p => p.key === 'news')?.facts;
  return Object.entries(f?.class_effects || {}).map(([k, e]) => ({label: classWords(k),
    value: e.status === 'OK' ? `median ${SIGN(e.median_same_day_pct)} % the same day, up ${e.same_day_up} of ${e.events}`
      : `Not enough data: ${e.events} of ${e.min_events} events recorded`}));
}

/** The extracted facts of one name: each record's words, 'unknown' where the document did not say, and its link. */
export function extractedRows(entry) {
  return (entry?.items || []).map(x => ({label: `${classWords(x.kind)}${x.title ? `: ${x.title}` : ''}`,
    value: Object.entries(x.facts || {}).map(([k, v]) => `${classWords(k)} ${v}`).join(', ') || 'unknown', url: x.url || null}));
}
