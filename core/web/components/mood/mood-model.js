// T-3747: the market mood's view model (pure, tested in tests/mood-view.test.jsx). The mood is a labelled read from
// measurable parts, information only: nothing here changes an idea, its band or its status. Words only: event classes
// and part names arrive as words or are turned into words here; no code reaches the screen.
import {indexRoot} from '@/lib/indices.js';
import {dayLabel} from '@/lib/market-calendar';

// T-3834 (owner 17 Nov 2026, "still says bullish" on a falling call): the mood is never louder than an idea's own
// evidence, so its chip is always the plain information tone, whatever its word; its time, staleness, dissent and scope
// are said in words.
export const MOOD_TONE = 'info';
/** What the mood is not (served as ``not_this``; this is the words when an older answer lacks them). */
export const MOOD_NOT_THIS = "The market's day so far, not this contract. Not measured against outcomes yet.";
const cap = s => (s ? s[0].toUpperCase() + s.slice(1) : s);
/** T-4055: a served reason as a sentence of its own: first letter up, a full stop at its end (the service's reasons are
 *  lower-case clauses, and three of them ran together with the next sentence on the Ideas page). */
const sentenceOf = s => { const t = String(s ?? '').trim(); return t ? cap(t) + (/[.!?]$/.test(t) ? '' : '.') : ''; };
/** T-4192 (live 19 Nov 2026: 'the GIFT NIFTY estimate is now of the next open (2026-11-20)' in every Overnight cue line): a
 *  date the service wrote as an ISO day is said as a day, 'Fri 20 Nov'; text without one is unchanged. */
export const inWords = text => String(text ?? '').replace(/\b(\d{4}-\d{2}-\d{2})\b/g, (m, day) => dayLabel(day) || m);

/** Plain words of a stored class name ('ORDER_WIN' -> 'order win'). */
export const classWords = name => (/^(|none|unknown)$/i.test(String(name || '')) ? 'not classified' : String(name).toLowerCase().replace(/_/g, ' '));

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

/** The time words: the served 'Read at 10:15' / 'As of the close, Fri 13 Nov', with ', stale' when a part is older
 *  than its own refresh (never 'Live'). */
export function moodWhen(mood) {
  const when = String(mood?.as_of_label || '');
  return mood?.stale && when && !/stale/i.test(when) ? `${when}, stale` : when;
}

/** What speaks against the label ('Against: put-call ratio (in option positioning).'), or ''. */
export function moodAgainst(mood) {
  const against = (mood?.against || []).filter(Boolean);
  return against.length ? `Against: ${against.join(', ').toLowerCase()}.` : '';
}

/** Whose breadth the mood read: an index's own members, or the whole F&O market (said so). '' without one. */
export function moodScope(mood) {
  const scope = (mood?.parts || []).find(p => p.key === 'breadth')?.scope;
  return scope ? `Breadth: ${scope}.` : '';
}

/** The one-line read: 'Market mood: Bearish · 4 of 6 parts', its (plain) tone and its time words. */
export function moodLine(mood) {
  if (!mood || !mood.label) return null;
  const text = `Market mood: ${mood.label} · ${mood.confidence || '0 of 0 parts'}`;
  const drivers = (mood.drivers || []).join(', ');
  const notThis = mood.not_this || MOOD_NOT_THIS;
  const title = [drivers && `Led by ${drivers.toLowerCase()}.`, moodAgainst(mood), notThis,
    'Information only: it never changes an idea.'].filter(Boolean).join(' ');
  return {text, tone: MOOD_TONE, when: moodWhen(mood), stale: Boolean(mood.stale), against: moodAgainst(mood),
    scope: moodScope(mood), notThis, title};
}

const SIGN = r => (r > 0 ? `+${r}` : String(r));

/** One row per part: its name, its reading in words (or why it has none) and its record sentence. */
export function partRows(mood) {
  const record = mood?.record?.parts || {};
  return (mood?.parts || []).map(p => {
    // T-3728 (live 19 Nov 2026: SENSEX 50 'balanced', NIFTY FPI 150 'leans down' on a chain with no open interest): a part the
    // service could not read (a status other than OK, or no reading) draws no lean word, only the service's reason
    const none = p.reading == null || (p.status != null && p.status !== 'OK');
    const lean = none ? 'no reading' : p.reading > 0 ? 'bullish' : p.reading < 0 ? 'bearish' : 'neutral';
    return {key: p.key, label: p.name, value: none ? 'No data' : p.reading === 0 ? 'Neutral' : `${SIGN(p.reading)} ${lean}`,
      tone: none ? 'info' : p.reading > 0 ? 'ok' : p.reading < 0 ? 'dec' : 'info',
      sentence: inWords([sentenceOf(p.reason), p.read_label ? `${cap(p.read_label)}${p.stale ? ', stale' : ''}.` : '', record[p.key]?.text]
        .filter(Boolean).join(' '))};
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

/** T-3747: the index's measured record by mood label ("Bullish: closed higher on 2 of 3 sessions ..."), one row per label the
 *  index has read, each saying whether the label's own rate differs from every session's (an edge) or not, and how many
 *  sessions are still needed. The server's words and figures (ideas/mood/record.py record_table); RESEARCH, never a gate. */
export function recordTableRows(mood) {
  const t = mood?.record?.table;
  return (t?.rows || []).map(r => ({label: `Record: ${r.label}`,
    value: `${r.text}${r.measured ? (r.edge ? ` An edge: ${r.vs_every_session} every session.` : ' No edge over every session.') : ''}`}));
}

export function classEffectRows(mood) {
  const f = (mood?.parts || []).find(p => p.key === 'news')?.facts;
  return Object.entries(f?.class_effects || {}).map(([k, e]) => ({label: classWords(k),
    value: e.status === 'OK' ? `median ${SIGN(e.median_same_day_pct)} % the same day, up ${e.same_day_up} of ${e.events}`
      : `Not enough data: ${e.events} of ${e.min_events} events recorded`}));
}

/** The extracted facts of one name: each record's words, a plain "no figures taken from it" where the document gave none
 *  (T-4312: no 'none:' / 'unknown' code words), and its link. A record with no kind is its title alone. */
const NO_KIND = new Set(['', 'none', 'unknown']);
export function extractedRows(entry) {
  return (entry?.items || []).map(x => ({label: NO_KIND.has(String(x.kind || '').toLowerCase()) ? (x.title || 'A story') : `${classWords(x.kind)}${x.title ? `: ${x.title}` : ''}`,
    value: Object.entries(x.facts || {}).map(([k, v]) => `${classWords(k)} ${v}`).join(', ') || 'no figures taken from it', url: x.url || null}));
}
