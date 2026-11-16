// T-3231 (owner 8 Nov 2026: every rule discussed must scan the stocks daily in the backtest; more rules keep being added): the words of Backtest >
// Tuning's "Research rules" card from the `research_rules` block of GET /api/ideas/research-loop (core/backtest/research_rules.py view). Pure: no
// fetch, no clock; every figure and tier comes from the server. Owner 8 Nov: "look for an edge that can help us", so each line shows its tier
// (Proven / Small edge / No edge), n, the after-cost mean and t, and the fired-today list shows the same beside each signal.
// RESEARCH · NOT CERTIFIED: a research rule never makes an idea, an alert or an order.
import {fixed, signedNumber} from '@/lib/ui-core/money.js';
import {LAYOUT} from '@/lib/ui-layout.js';
import {ruleName} from './research-cells';

const TIERS = {PROVEN: ['Proven', 'act'], 'SMALL EDGE': ['Small edge', 'watch'], 'NO EDGE': ['No edge', 'info'],
  'NOT SCORED YET': ['Not scored yet', 'info']};   // T-3433: a line not scored yet is never graded
const RANK = {PROVEN: 0, 'SMALL EDGE': 1, 'NO EDGE': 2, 'NOT SCORED YET': 3};
export const tierWords = t => TIERS[t] || ['Not scored', 'unknown'];

const KIND = {BREAKOUT: 'first breakout', RETEST: 'retest', REVERSAL: 'reversal'};
const FILTER = {
  'F1 BREAKOUT|60 range>0.5% entry<12:00': 'filter: 60-min breakout, range over 0.5%, in before noon',
  'F2 RETEST|30 range<=0.5% within 60m': 'filter: 30-min retest, range up to 0.5%, within an hour',
  'F3 REVERSAL|5 entry<12:00': 'filter: 5-min reversal in before noon',
  'F3b REVERSAL|5 entry>=12:00': 'filter: 5-min reversal from noon',
};
const SIDE_LINES = {bull: 'bull flag', bear: 'bear flag', W: 'W (double bottom)', M: 'M (double top)', cup: 'cup with handle',
  inverted: 'inverted cup', pullback: 'trend pullback'};
const FILTER_SHORT = {'F1 BREAKOUT|60 range>0.5% entry<12:00': 'ORB filter 1', 'F2 RETEST|30 range<=0.5% within 60m': 'ORB filter 2',
  'F3 REVERSAL|5 entry<12:00': 'ORB filter 3', 'F3b REVERSAL|5 entry>=12:00': 'ORB filter 3b'};

const MARKET = {TREND_UP: 'trending up', RANGE: 'range', TREND_DOWN: 'trending down'};
const TF = tf => (/^\d+m$/.test(tf) ? `${tf.slice(0, -1)} min` : tf === 'day' ? 'day' : tf);
/** T-3249 / T-3273: a market-type cell line "day|long|TREND_UP" -> "Day · long · trending up" (never the code), else null. */
export function cellLabel(line) {
  const m = /^([^|]+)\|(long|short)\|(TREND_UP|RANGE|TREND_DOWN)$/.exec(String(line || ''));
  if (!m) return null;
  const w = `${TF(m[1])} · ${m[2]} · ${MARKET[m[3]]}`;
  return w.charAt(0).toUpperCase() + w.slice(1);
}

/** The row's face label (a few words): "ORB retest 30-min", "Bull flag", "ORB filter 1", "Day · long · trending up". */
export function lineLabel(line) {
  if (FILTER_SHORT[line]) return FILTER_SHORT[line];
  const cell = cellLabel(line);
  if (cell) return cell;
  const m = /^(BREAKOUT|RETEST|REVERSAL)\|(\d+)$/.exec(String(line || ''));
  if (m) return `ORB ${KIND[m[1]]} ${m[2]}-min`;
  const w = SIDE_LINES[line] || String(line || '');
  return w.charAt(0).toUpperCase() + w.slice(1);
}

/** "first breakout, 30-min range" for "BREAKOUT|30"; the plain name of every other line. */
export function lineWords(line) {
  if (FILTER[line]) return FILTER[line];
  const cell = cellLabel(line);
  if (cell) return cell.toLowerCase();
  const m = /^(BREAKOUT|RETEST|REVERSAL)\|(\d+)$/.exec(String(line || ''));
  if (m) return `${KIND[m[1]]}, ${m[2]}-min range`;
  return SIDE_LINES[line] || String(line || '');
}

const tText = v => (typeof v === 'number' && Number.isFinite(v) ? fixed(v, 2) : '—');

/** "n 312 · +0.18% a trade after costs · t 2.4" (the figures every row and fired signal shows). */
export function figures(p) {
  if (!p || !p.n) return 'no trades yet';
  return `n ${p.n} · ${signedNumber(p.mean, 2, '%')} a trade after costs · t ${tText(p.t)}`;
}

/** T-3256 / T-3433: the grade is the line's own result after costs; where the library has a no-signal control (an entry every few candles
 * on the same stocks), what the rule adds over it is shown beside, never used for the grade. */
export function controlWords(t) {
  if (typeof t?.edge_over_control_pct === 'number') {
    return ` Beside it: buying anyway made ${signedNumber(t.control_mean_net_pct, 2, '%')} a trade, so the rule adds `
      + `${signedNumber(t.edge_over_control_pct, 2, '%')} (t ${tText(t.edge_t)}).`;
  }
  return '';
}

/** T-3433: the gross edge against the cost a trade, the server's plain words ("gross +0.031 % a trade, cost 0.060 % ..."). */
export const costWords = t => (t?.cost_words ? ` ${t.cost_words.charAt(0).toUpperCase()}${t.cost_words.slice(1)}.` : '');

/** T-3451: the nightly CUSUM decay monitor's words for a line (forward signal minus control against development); a warning only. */
export const DECAY = 'DECAY WARNING';
export function decayWords(d) {
  if (d?.state !== DECAY && d?.state !== 'RECOVERED') return '';
  const head = d.state === DECAY ? 'Decay warning' : 'Decay warning cleared';
  return ` ${head}: its live edge over the control has fallen below its development record since ${d.breach_on} (CUSUM ${fixed(d.s, 1)} `
    + `against a limit of ${fixed(d.h, 1)}, ${d.days} days, ${d.masked} event days left out). A warning only: it still runs and still alerts.`;
}

/** T-3451: the decay monitor's face row: lines warned tonight and the index rules together (portfolio CUSUM). */
export function decayRow(b, rows) {
  const warned = rows.filter(r => r.decay === DECAY).length;
  const p = b?.decay?.portfolio;
  const base = {key: 'rr-decay', testId: 'research-rules-decay', label: 'Decay check'};
  if (!b?.decay) return {...base, value: 'Not run yet', level: 'info', sentence: 'The nightly decay check has not run yet.'};
  const port = p?.state === DECAY ? `the index rules together show a decay warning since ${p.breach_on}`
    : p?.lines ? `the index rules together (${p.lines} lines): ${String(p.state || '').toLowerCase()}` : 'no index rule line to combine yet';
  return {...base, value: warned || p?.state === DECAY ? `${warned} line${warned === 1 ? '' : 's'} warned` : 'No decay', level: warned || p?.state === DECAY ? 'watch' : 'info',
    sentence: `${b.decay.session}: ${warned} rule line${warned === 1 ? '' : 's'} with a decay warning; ${port}. ${b.decay.masked_days} RBI, Budget and expiry days `
      + `left out. Page's CUSUM (1954), thresholds not calibrated: a warning only, nothing is switched off and no alert is held.`};
}

// UI spec RR3 (16 Nov: 12 rows said only "Signal · No edge"): a line whose own label does not name its rule (an
// oscillator's or crossover's one "signal" line) is labelled with the rule's short name ("CCI(10) · stocks"), cut to the
// glance-row word limit (layout.json glanceWords); the full title stays in the row's sentence.
const NAMED_LINE = line => Boolean(FILTER_SHORT[line] || cellLabel(line) || /^(BREAKOUT|RETEST|REVERSAL)\|\d+$/.test(String(line || '')) || SIDE_LINES[line]);
const wordsOf = s => String(s || '').split(/\s+/).filter(w => /[A-Za-z0-9]/.test(w));
/** The row's face label: the line's own words when they name the rule, else the rule's short name. */
export function rowLabel(rule, line) {
  if (NAMED_LINE(line)) return lineLabel(line);
  const name = ruleName(rule?.name, rule?.title);
  const max = LAYOUT.glanceWords;
  const w = wordsOf(name);
  return w.length <= max ? name : `${String(name).split(/\s+/).filter(Boolean).slice(0, max).join(' ')}…`;
}

/** One rule x line -> its glance row. */
export function tierRow(rule, line, t) {
  const [word, level] = tierWords(t.tier);
  if (t.tier === 'NOT SCORED YET') {
    return {key: `rr-${rule.name}-${line}`, testId: 'research-rule-line', label: rowLabel(rule, line), value: word, level, tier: t.tier,
      sentence: `${rule.title} — ${lineWords(line)}: not scored yet, so not graded. It runs on a coming night.`};
  }
  const f = t.forward || {};
  const reasons = (t.reasons || []).length ? ` Why not higher: ${t.reasons.join('; ')}.` : '';
  const decay = t.decay?.state || null;
  return {key: `rr-${rule.name}-${line}`, testId: 'research-rule-line', label: rowLabel(rule, line), value: decay === DECAY ? `${word} · decay warning` : word, level,
    tier: t.tier, decay, sentence: `${rule.title} — ${lineWords(line)}: ${word.toLowerCase()} on development (${figures(t.primary)}; neighbour readings positive `
      + `${t.neighbours_positive}).${costWords(t)}${controlWords(t)} Forward since ${rule.registered}: ${figures(f)}.${reasons}${decayWords(t.decay)}`};
}

/** One fired signal -> its row (RESEARCH, never an idea). */
export function firedRow(x) {
  const [word, level] = tierWords(x.tier);
  const levels = [`level ${fixed(x.level)}`, x.stop != null ? `stop ${fixed(x.stop)}` : null, x.target != null ? `target ${fixed(x.target)}` : null]
    .filter(Boolean).join(', ');
  return {key: `fired-${x.rule}-${x.symbol}-${x.line}-${x.side}`, testId: 'research-rule-fired', label: `${x.symbol} ${x.side}`, value: word, level,
    tier: x.tier, sentence: `RESEARCH: ${x.title} — ${lineWords(x.line)} fired on ${x.signal_day} (${levels}). ${word}: ${figures({n: x.n, mean: x.mean_net_pct, t: x.t})}. Not an idea or an alert.`};
}

/** The card model from the research-loop body. */
export function researchRulesModel(body, isError = false) {
  if (isError) return {state: 'na', reason: 'Research rules unreadable'};
  if (!body) return {state: 'loading'};
  const b = body.research_rules;
  if (!b) return {state: 'na', reason: 'Research rules not served yet'};
  if (b.state !== 'OK') return {state: 'na', reason: b.reason || 'Research rules not run yet'};
  const rules = (b.rules || []).filter(r => !String(r.name || '').startsWith('CONTROL_'));   // T-3256: a no-signal control is no rule
  const rows = rules.flatMap(rule => {
    if (rule.state === 'FAILED') return [{key: `rr-${rule.name}`, testId: 'research-rule-line', label: rule.title, value: 'Failed', level: 'watch',
      sentence: `${rule.title}: tonight's run failed (${rule.reason}).`}];
    return Object.entries(rule.tiers || {}).map(([line, t]) => tierRow(rule, line, t));
  }).sort((a, b) => (RANK[a.tier] ?? 3) - (RANK[b.tier] ?? 3));   // an edge first; the order within a tier is the registry's
  const fired = (b.fired || []).map(firedRow);
  const counts = Object.fromEntries(Object.keys(TIERS).map(k => [k, rows.filter(r => r.tier === k).length]));
  const edge = counts.PROVEN + counts['SMALL EDGE'];
  const night = {key: 'rr-night', testId: 'research-rules-night', label: 'Last night', value: edge ? `${edge} edge${edge > 1 ? 's' : ''} found` : 'No edge yet',
    level: counts.PROVEN ? 'act' : edge ? 'watch' : 'info',
    sentence: `${b.session}: ${rules.length} rule${rules.length === 1 ? '' : 's'} in ${fixed(b.minutes, 1)} min; ${counts.PROVEN} proven, `
      + `${counts['SMALL EDGE']} small edge, ${counts['NO EDGE']} no edge, ${counts['NOT SCORED YET']} not scored yet; ${fired.length} fired today; `
      + `${b.tries_counted} tries counted across every search, shown for scale (each rule is judged on its own family's tries). `
      + `${b.coverage?.words || ''} ${b.tier_basis || ''}`.replace(/\s+/g, ' ').trim()};
  const none = {key: 'rr-none-fired', testId: 'research-rules-none-fired', label: 'Fired today', value: 'None', level: 'info',
    sentence: `No research rule fired on ${b.session}.`};
  return {state: 'ok', night, decay: decayRow(b, rows), rows, fired, firedFace: fired.length ? fired : [none], label: b.label, session: b.session, basis: b.tier_basis,
    tries: b.tries_counted, edge};
}
