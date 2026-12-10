// T-3242 (owner 8 Nov 2026: "far too much text", "move the approved and live ones to the top and keep the priority"): the
// Research > My strategies cards' order and short face, pure. Every figure arrives from GET /api/ideas/backtest/view/my-strategies
// (the setups and the stored day); this only orders and words them. The long sentences stay reachable behind each card's Details.
import {fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';

const GRADE_RANK = Object.freeze({PROVEN: 0, 'SMALL EDGE': 1, 'NO EDGE': 2});
export const GRADE_BADGE = Object.freeze({PROVEN: {word: 'Proven', tone: 'ok'}, 'SMALL EDGE': {word: 'Small edge', tone: 'dec'}, 'NO EDGE': {word: 'No edge', tone: 'act'}});
/** The verdict beside every setup: the grade's word, or 'Not enough data' while it is ungraded. */
export const verdictOf = s => GRADE_BADGE[s?.grade] || {word: 'Not enough data', tone: 'mute'};
const num = v => typeof v === 'number' && Number.isFinite(v);
/** Results a figure needs before it is shown (the forward record's own 30: "30 are needed before that record can move the grade"). */
export const FIGURE_MIN = 30;
const NOT_ENOUGH = 'not enough sessions';

/** The three figures of the verdict table, after costs, each with where it comes from. Win rate and success ratio (wins for each
 *  loss) come from the live paper record once it has FIGURE_MIN results, otherwise from the nightly research run on its own
 *  record (named 'research', modelled prices); the profit factor (gross win R over gross loss R) is the live record's alone.
 *  A figure with too few results says 'not enough sessions' (never a guess). */
export function recordFigures(s) {
  const f = s?.forward, n = s?.nightly;
  const live = f && num(f.trades) && f.trades >= FIGURE_MIN ? f : null;
  const research = !live && n && num(n.n) && n.n >= FIGURE_MIN && num(n.win_pct) ? n : null;
  const win = live && num(live.win_pct) ? live.win_pct : research ? research.win_pct : null;
  const source = live ? `live, ${live.trades} trades` : research ? `research, ${research.n} trades` : '';
  const pf = live ? (num(live.profit_factor) ? live.profit_factor.toFixed(2) : 'not read') : NOT_ENOUGH;
  return {win: win == null ? NOT_ENOUGH : `${Math.round(win)} %`,
    ratio: win == null || win >= 100 || win <= 0 ? NOT_ENOUGH : `${(win / (100 - win)).toFixed(2)} to 1`, pf, source};
}

/** Live trades still needed before the forward record can move the grade (the server's sentence names it), or null. */
export function neededTrades(s) {
  const m = /(\d+) are needed/.exec(String(s?.grade_forward || ''));
  return m ? Number(m[1]) : null;
}

/** What a setup may do now: 'off' (switched off), 'paper' (switched on, but the server says the live lane holds it to
 *  paper and why, `paper_only`) or 'live'. The one reader of that pair: a held setup is never worded as alerting. */
export const alertMode = s => (!s?.enabled ? 'off' : s.paper_only ? 'paper' : 'live');
const MODE_RANK = Object.freeze({live: 0, paper: 1, off: 2});

/** The cards' order: live alerts first, then paper only; then the grade (Proven, Small edge, No edge yet, ungraded); inside a group the
 *  stronger evidence first (more live trades, then the higher backtest result a trade, then more backtest trades); the
 *  server's order breaks any tie. Returns a new array. */
export function myStrategyOrder(list) {
  const key = (s, i) => ({
    on: MODE_RANK[alertMode(s)],
    grade: GRADE_RANK[s.grade] ?? 3,
    live: num(s.forward?.trades) ? s.forward.trades : 0,
    r: num(s.backtest?.net_r) ? s.backtest.net_r : -Infinity,
    n: num(s.backtest?.trades) ? s.backtest.trades : 0,
    i,
  });
  return (list || []).map((s, i) => [s, key(s, i)])
    .sort(([, a], [, b]) => a.on - b.on || a.grade - b.grade || b.live - a.live || b.r - a.r || b.n - a.n || a.i - b.i)
    .map(([s]) => s);
}

/** The cautions that stay on the face as short badges (each said in full in Details). */
export function strategyWarnings(s) {
  const out = [];
  if (!GRADE_BADGE[s.grade]) out.push('Not proven');
  if (Array.isArray(s.watchlist) && !s.watchlist.length) out.push('Fires nothing');
  if (Array.isArray(s.watchlist) && s.watchlist.length) out.push('Picked after the test');
  if (/^exploratory/i.test(String(s.evidence || ''))) out.push('Exploratory');
  if (/^without/i.test(String(s.live_note || ''))) out.push('Not as tested');
  return out;
}

// T-3404: one word per market type on a table row ("up holds · sideways unclear · down loses"); the server's words in Details
const TILT_SHORT = Object.freeze({'holds up': 'holds', 'not clear': 'unclear'});

/** T-3205: the server's tilt by market type in a few words ("up holds · sideways unclear · down loses"), or null. A label
 *  (UNCALIBRATED), never a gate; the full line with its numbers is in Details. */
export function marketTiltFace(s) {
  const cells = s?.market_tilt?.cells;
  return Array.isArray(cells) && cells.length ? cells.map(c => `${c.market} ${TILT_SHORT[c.tilt] || c.tilt}`).join(' · ') : null;
}

/** One card's face: the headline (name and timeframe), the alert state, the grade badge, the cautions and 3-4 numbers. */
export function strategyFace(s) {
  const tf = num(s.timeframe_minutes) ? `${s.timeframe_minutes} min` : '';
  const headline = tf && !String(s.name).includes(tf) ? `${s.name} · ${tf}` : String(s.name);
  const f = s.forward || {}, b = s.backtest || {}, need = neededTrades(s);
  const liveTrades = num(f.trades) ? f.trades : 0;
  const facts = [
    ...(num(b.net_r) ? [{key: 'r', label: 'Backtest, a trade after costs', value: signedNumber(b.net_r, 3, ' R')}] : []),
    ...(num(b.trades) ? [{key: 'n', label: 'Backtest trades', value: fixed(b.trades, 0)}] : []),
    // T-3800 (owner 17 Nov 2026: "1 of 30 needed, −1.103 R" read as one figure): the live count and its result a trade apart
    {key: 'live', label: 'Live trades', value: `${liveTrades}${need ? ` of ${need} needed` : ''}`},
    ...(liveTrades && num(f.mean_net_r) ? [{key: 'liveR', label: 'Live, a trade after costs', value: signedNumber(f.mean_net_r, 3, ' R')}] : []),
    {key: 'today', label: 'Ideas today', value: String(num(s.today) ? s.today : 0)},
    ...(marketTiltFace(s) ? [{key: 'market', label: 'By market type (uncalibrated)', value: marketTiltFace(s)}] : []),
  ];
  return {headline, mode: alertMode(s), grade: GRADE_BADGE[s.grade] || null, verdict: verdictOf(s), record: recordFigures(s), warnings: strategyWarnings(s), facts};
}

/** A rupee figure with its sign, or 'not yet' (shared by the face and the Details lines). */
export const moneyOrWait = v => (num(v) ? sentenceMoney(v, {sign: true}) : 'not yet');
/** T-3969 ('10 trades, –' then '₹5,729' on the next line): a line may break between a minus or plus sign and '₹' (both
 *  prefix characters in Unicode line breaking), so a word joiner (U+2060, invisible) keeps the sign with its amount. */
export const keepSignWithAmount = text => String(text).replace(/([−+-])₹/g, '$1\u2060₹');
const sideFact = (key, label, side, rupees) => ({key, label,
  value: side ? `${side.trades} trade${side.trades === 1 ? '' : 's'}${side.trades ? `, ${keepSignWithAmount(moneyOrWait(rupees))}` : ''}` : 'not known'});

/** The day card's face: the three sides of the closed session and the setups' signals, each a short number. */
export function daySummary(day) {
  if (!day || !day.session) return [];
  const sides = day.sides || {};
  const signals = (day.strategies || []).reduce((n, s) => n + (s.signals || []).length, 0);
  const taken = (day.strategies || []).reduce((n, s) => n + (s.taken || 0), 0);
  return [
    sideFact('mine', 'My strategies (paper)', sides.my_strategies, sides.my_strategies?.net_rupees_1_lot ?? sides.my_strategies?.net_rupees),
    sideFact('system', 'System (paper)', sides.system, sides.system?.net_rupees_1_lot ?? sides.system?.net_rupees),
    // T-4291 (live 20 Nov: '23 trades +₹33,394' beside the Trades page's Account B +₹42,931): the day's closed trades are read for
    // every Kite account together, so the label says so; the Trades page shows one account at a time
    sideFact('owner', 'Your trades, both accounts', sides.owner, sides.owner?.net_rupees),
    {key: 'signals', label: 'Setup signals', value: `${signals}${signals ? `, you took ${taken}` : ''}`},
  ];
}
