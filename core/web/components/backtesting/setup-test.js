// T-3103 Backtest > Test a setup: the tab's pure logic (no React). The server words the result (backtest.setup_view); this
// keeps the form's values, reads its answers and formats figures with the app's one money and R formats.
import {sentenceMoney} from '@/lib/ui-core/money.js';
import rFormat from '@/lib/r-format.js';
import {chartColor} from '@/lib/chart-palette';

export const STATE_WORDS = Object.freeze({QUEUED: 'Queued', RUNNING: 'Running', DONE: 'Done', FAILED: 'Failed', REFUSED: 'Refused'});
export const isOpen = run => run?.state === 'QUEUED' || run?.state === 'RUNNING';

export const clone = value => JSON.parse(JSON.stringify(value));

export function getAt(config, path) {
  return path.split('.').reduce((node, key) => (node == null ? undefined : node[key]), config);
}

/** A copy of `config` with `path` set; the original is never changed. */
export function setAt(config, path, value) {
  const out = clone(config);
  const keys = path.split('.');
  const last = keys.pop();
  keys.reduce((node, key) => node[key], out)[last] = value;
  return out;
}

/** What a number box holds: empty stays empty so the server names it, never a silent zero. */
export const numberOf = text => (String(text).trim() === '' ? null : Number(text));

/** A field whose switch is off stays editable but reads as not in use. */
export const inUse = (field, config) => !field.needs || getAt(config, field.needs) === true;

/** The answer of a write, in one shape: {ok, status, message, problems, data}. */
export async function readAnswer(response) {
  let data = {};
  try { data = await response.json(); } catch { /* an empty body: the status says it */ }
  const detail = data?.detail;
  const message = typeof detail === 'string' ? detail : detail?.message || (Array.isArray(detail) ? 'The form could not be read.' : `HTTP ${response.status}`);
  return {ok: response.ok, status: response.status, data, message: response.ok ? '' : message, problems: Array.isArray(detail?.problems) ? detail.problems : []};
}

export const problemFor = (problems, path) => (problems || []).find(problem => problem.path === path) || null;

/** Problems no field on the form shows (a group's problem): said over the form, so none is lost. */
export function loosePlaces(problems, groups) {
  const paths = new Set((groups || []).flatMap(group => group.fields.map(field => field.path)));
  return (problems || []).filter(problem => !paths.has(problem.path) && !['date_from', 'date_to', 'name'].includes(problem.path));
}

export const heldWords = freeze => (freeze?.held
  ? `Runs are held ${freeze.start}-${freeze.end} IST on trading days: a run is heavy work and shares the machine with the live market system. Saved results stay readable.`
  : '');

export const rText = value => rFormat.rText(value, {unknown: 'no result'});
export const rupeeText = value => (value == null ? 'no result' : sentenceMoney(value, {sign: true}));
export const countText = value => (value == null ? '—' : Number(value).toLocaleString('en-IN'));
export const toneOf = value => (value == null ? 'none' : value < 0 ? 'loss' : 'gain');

/** A compare row's value in its own format. */
export function figureText(value, kind) {
  if (kind === 'r') return rText(value);
  if (kind === 'rupees') return rupeeText(value);
  if (kind === 'count') return countText(value);
  if (kind === 'pct') return value == null ? '—' : `${value}%`;
  return value == null ? '—' : String(value);
}

/** The interval by whole sessions, in words. */
export function rangeText(ci) {
  return Array.isArray(ci) ? `${rText(ci[0])} to ${rText(ci[1])}` : 'needs two or more days';
}

/** One group's figures, top down: the counts, then net per trade, then after realistic spread. */
export function lineFacts(line) {
  if (!line?.priced) return [{key: 'ideas', label: 'Ideas', value: countText(line?.ideas ?? 0)}, {key: 'priced', label: 'With a result', value: '0'}];
  return [
    {key: 'ideas', label: 'Ideas', value: countText(line.ideas)},
    {key: 'priced', label: 'With a result', value: countText(line.priced)},
    {key: 'days', label: 'Trading days', value: countText(line.sessions)},
    {key: 't1', label: 'Target 1', value: countText(line.t1)},
    {key: 't2', label: 'Target 2', value: countText(line.t2)},
    {key: 't3', label: 'Target 3', value: countText(line.t3)},
    {key: 'stopped', label: 'Stopped', value: countText(line.stopped)},
    {key: 'net', label: 'Net per trade', value: rText(line.mean_r), tone: toneOf(line.mean_r)},
    {key: 'rs', label: 'Net per trade, one lot', value: rupeeText(line.rs_per_lot), tone: toneOf(line.rs_per_lot)},
    {key: 'stress', label: 'After realistic spread', value: rText(line.stress_r), tone: toneOf(line.stress_r)},
    {key: 'stressRs', label: 'After spread, one lot', value: rupeeText(line.stress_rs_per_lot), tone: toneOf(line.stress_rs_per_lot)},
    {key: 'range', label: 'Likely average, by day', value: rangeText(line.ci95)},
  ];
}

/** T-3129: what the chart draws from a saved idea chart: its lines, the crossing candle's marker, a stock idea's levels. An
 *  option's levels are premiums and its candles the underlying's, so they are stated in words and never drawn. */
export function chartView(body) {
  const line = (id, tone, points, scale) => ({id, color: chartColor(tone), points: points || [], ...(scale ? {scale} : {})});
  const up = body.direction > 0;
  const last = body.candles.at(-1);
  const markers = [
    ...(body.cross?.found && body.cross.on_chart ? [{time: body.cross.time, position: up ? 'belowBar' : 'aboveBar', color: chartColor('dec'), shape: up ? 'arrowUp' : 'arrowDown', text: 'Cross'}] : []),
    ...(last ? [{time: last.time, position: up ? 'aboveBar' : 'belowBar', color: chartColor('muted'), shape: 'circle', text: 'Last before the idea'}] : []),
  ];
  const level = (price, title, tone) => (price == null ? [] : [{price, title, color: chartColor(tone)}]);
  const lines = body.levels?.draw ? [...level(body.levels.entry, 'Entry', 'text'), ...level(body.levels.stop, 'Stop', 'down'),
    ...(body.levels.targets || []).flatMap((t, i) => level(t, `Target ${i + 1}`, 'up'))] : [];
  return {
    candles: body.candles, markers, lines,
    overlays: [line('fast', 'dec', body.fast?.points), line('slow', 'act', body.slow?.points),
      ...(body.supertrends || []).map((st, i) => line(st.id, i ? 'muted' : 'lineStrong', st.points)), line('usual', 'text', body.usual, 'vol')],
  };
}

/** The crossing candle's volume against its usual, in words. */
export function volumeWords(volume) {
  if (!volume) return '';
  const rule = volume.rule === 'on' ? `The rule asks for ${volume.min_ratio} times the usual.` : '';
  const said = volume.usual != null
    ? `That candle traded ${countText(volume.volume)}, usual for that time of day ${countText(Math.round(volume.usual))}: ${volume.ratio} times.`
    : `No usual volume to compare: ${volume.unknown || 'not enough earlier days'}.`;
  return [said, rule, volume.note].filter(Boolean).join(' ');
}

/** The idea's levels, in words, naming what they are prices of. */
export function levelsWords(levels) {
  if (!levels) return '';
  const targets = (levels.targets || []).join(', ');
  return `Entry ${levels.entry ?? 'not recorded'}, stop ${levels.stop ?? 'not recorded'}, targets ${targets || 'not recorded'} (${levels.basis}).`;
}

/** The saved runs a compare can pick from. */
export function compareChoices(runs) {
  return (runs || []).filter(run => run.state === 'DONE');
}
