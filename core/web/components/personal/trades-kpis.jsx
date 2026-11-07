// T-1402 / T-2507 C (design 8.2): the KPI strips of Trades › Today and Trades › History (each its own, five tiles). Pure:
// the Tracker day block (positions payload `day`), the page strip (model.stripFigures) and the list lanes in, the KPIs out
// (layout component ui/KpiStrip). Nothing is computed that the services did not send: counts and sums of the Tracker's
// per-trade figures on the page, and formatting. Losses in a row live on the Desk's Room today; cash on the Desk's Size;
// the money at risk on each open row (lib/open-risk.js tradeRisk) and its total in the header.
import {fixed, kpiMoney, percentOf, sentenceMoney} from '@/lib/ui-core/money.js';
import {istDate, istDateKey, istDateWeekday} from '@/lib/ist-format';
import {dayNetKpi, dayNetView, isNum} from '@/lib/personal-trades';
import {emptyLine} from '@/lib/ui-core/empty-words.js';
import {closedReview, figuresDay, isHoldingsSale, matchesFilter} from './model';
import {keptTodayLine} from '@/lib/keep-gains';

const num = v => (isNum(v) ? Number(v) : null);

/** The rows on the page that broke a rule / have no stop (the two red chips). */
// T-2395 (live 30 Oct: 'Rule broken 20 trades' with one trade today): the rows each tab lists. The Today tiles and chips
// counted every lane, the History range's earlier trades included; each now counts only the rows its tab shows.
export const TAB_ROWS = Object.freeze({
  today: lanes => [...lanes.open, ...lanes.closedToday],
  history: lanes => [...lanes.closedToday, ...lanes.earlier],
});
const allLanes = lanes => ({open: [], carried: [], closedToday: [], earlier: [], ...lanes});
export function ruleCounts(lanes, ctx, tab = 'today') {
  // T-1525: each closed trade is counted once
  const rows = TAB_ROWS[tab](allLanes(lanes));
  return {broken: rows.filter(r => matchesFilter(r, 'broken', ctx)).length, noStop: rows.filter(r => matchesFilter(r, 'nostop', ctx)).length};
}

// T-2507 C (design 8.3 "Rules broken: <name> ×n", audit 7.4): a broken rule by its name on the KPI face; the Tracker's
// check ids in plain words (its own label otherwise). A trade without a stop counts as "No stop".
const RULE_NAMES = {stop: 'No stop at entry', window: 'Outside entry window', chase: 'Chased the entry', exitStop: 'Exit past stop',
  plan: 'Exit after plan time', size: 'Size over cash'};
/** [{name, n}] of the rules broken on the rows this tab lists, the most broken first. */
export function ruleBreaks(lanes, ctx, tab = 'today') {
  const tally = new Map();
  const add = name => tally.set(name, (tally.get(name) || 0) + 1);
  for (const r of TAB_ROWS[tab](allLanes(lanes))) {
    if (matchesFilter(r, 'nostop', ctx)) add('No stop');
    if (r.kind === 'closed') for (const c of closedReview(r.p).broken) add(RULE_NAMES[c.id] || c.label || c.id);
  }
  return [...tally].map(([name, n]) => ({name, n})).sort((a, b) => b.n - a.n || a.name.localeCompare(b.name));
}

/** T-2569: each KPI tile's (?) text on Trades › Today and History, the one place: what the number is and where it comes
 *  from, then what to do when it is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const TRADES_KPI_HELP = Object.freeze({
  net: 'Today’s profit or loss on all your trades after charges, from the trades service’s day net of your Kite fills. Red means the day is down: check Rules broken and your open trades’ stops before the next trade.',
  openpnl: 'The lots you still hold: open quantity × (price − your average) before charges, from the trades service; lots already sold are in Net. Red means an open trade has reached its stop: look at Needs you first.',
  wonlost: 'How many of today’s closed trades made money and how many lost, from the trades service. Amber means fewer than half won: read the losing trades’ reviews in the list.',
  giveback: 'How much of today’s best day net (after charges) you have given back since, from the trades service’s record of the day. Amber means you are below your best; it is a fact about your trades and nothing is blocked.',
  broken: 'Your own trading rules broken on the trades this tab lists, by name (a trade without a stop counts as No stop), from the trades service’s checks. Red means at least one: the red chips above the list show those trades.',
  periodnet: 'The profit or loss after charges of the closed trades in the chosen range, from the trades service. Red means the range lost money: Results by idea type in Performance shows where.',
  winrate: 'The share of the range’s closed trades that made money after charges, from the trades service. Amber means fewer than half won: compare the average win and loss next to it.',
  avgwinloss: 'The average profit of a winning trade and the average loss of a losing trade in the range, after charges, from the trades service. It is never red; a win much smaller than a loss needs a high win rate to break even.',
  worstday: 'The day in the range with the biggest loss after charges, all its closed trades added, from the trades service. Amber means a losing day exists: open that day’s trades in the list to see what went wrong.',
  trades: 'How many trades you closed in the range (shares sold from your holdings are not counted), from the trades service. It is never red; the line under it counts the rules broken in the range.',
});

function rulesTile(breaks, base, loading) {
  return {id: 'broken', label: 'Rules broken', ...base, loading, value: loading ? null : breaks.length ? `${breaks[0].name} ×${breaks[0].n}` : 'None',
    change: breaks.slice(1).map(b => `${b.name} ×${b.n}`).join(' · '), numeric: breaks.reduce((s, b) => s + b.n, 0),
    rules: [{op: '>', value: 0, state: 'crit'}, {op: '==', value: 0, state: 'ok'}],
    help: TRADES_KPI_HELP.broken,
    source: 'the rule checks on closed trades in your trade record · trades without a stop'};
}

/**
 * Trades › Today (design 8.2): Net today (after charges), Open P&L, Won / lost, Profit given back, Rules broken (named).
 * `at` is the last successful Kite fills read (the age of every Tracker figure); `closed` = the session is over.
 */
export function tradesKpis({day, strip, lanes, ctx, loading, error, staleAfterS = 60, session = null}) {
  const at = strip?.lastSync || null;
  const closed = Boolean(strip?.marketClosed);
  const base = {asOf: at, staleAfterS, closed};
  // T-1098: the shared empty words (ui/EmptyState): no fills read yet is waiting for them (pre-open: "Expected from 09:15")
  const why = error ? emptyLine({state: 'unavailable', title: 'Your open trades are not readable', reason: error})
    : !at && !loading ? emptyLine({state: 'waiting', what: 'Kite fills', session}) : null;
  const na = (k) => (why && k.value === null ? {...k, reason: why} : k);
  // T-2113: Net today is the Tracker's ONE day net (Kite positions P&L from each leg's entry - charges paid today)
  const dn = dayNetView(day);
  const net = dn.value;
  const {trades, wins, losses} = dn;   // T-2507 audit M6: the day block's counts, read once by dayNetView
  const open = [...(lanes?.open || [])];
  const unreal = num(strip?.open?.value);
  const kept = keptTodayLine(day?.kept_today);   // T-993: the trades service's best point of the day net
  const charges = dn.charges;
  const breakdown = day?.charges_breakdown && typeof day.charges_breakdown === 'object' ? Object.entries(day.charges_breakdown) : [];
  // T-3178: off-market the headline and its parts are the kept figure of the last session, while the day block's breakdown and
  // entry count are the calendar day's: the two are never drawn as one. The kept figure's day names its charges.
  const keptSession = day?.day_net?.kept === true;
  const chargesDay = keptSession ? `on ${strip?.view?.words || dn.date}` : 'today';
  return [
    // T-1012: an empty day is no trades closed, not zero and not "not available". T-2113: the one day-net KPI (lib
    // dayNetKpi): ₹0 + "no trades today" for a day without trades, the last session's figure + "Closed · <date>" off-market
    na({...base, ...dayNetKpi(day, {id: 'net', label: strip?.view?.is_today === false ? `Net · ${figuresDay(strip.view)}` : 'Net today', loading, staleAfterS: base.staleAfterS}), help: TRADES_KPI_HELP.net,
      ...(day?.day_net ? {} : {asOf: base.asOf, closed: base.closed,
        value: net === null && (trades === 0 || (trades === null && !error && !loading && !(lanes?.closedToday || []).length)) ? 'No trades' : net === null ? null : kpiMoney(net, {sign: true})}),
      ...(day?.day_net && (dn.closed || day.day_net.legs === 0) ? {} : {change: trades === null ? '' : `${trades} trade${trades === 1 ? '' : 's'} · after charges`}),
      detail: <div data-testid="net-today-detail">
        <p data-testid="net-today-parts">{dn.partsLine}</p>
        {dn.m2mLine ? <p data-testid="net-today-m2m">{dn.m2mLine}</p> : null}
        <p>Charges paid {chargesDay}: <b>{charges === null ? 'not available' : sentenceMoney(charges)}</b> · closed trades {sentenceMoney(dn.chargesClosed)}, open trades' entries {sentenceMoney(dn.chargesOpen)}</p>
        {breakdown.length && !keptSession ? <table className="ui-table" data-testid="charges-breakdown"><caption>Closed trades' charges</caption><tbody>{breakdown.map(([k, v]) => <tr key={k}><th scope="row">{k.replaceAll('_', ' ')}</th><td>{sentenceMoney(num(v))}</td></tr>)}</tbody></table> : null}
        {keptSession ? null : <p>Trades opened today: {num(strip?.trades?.value) ?? '—'} (count only, no limit). {strip?.discipline?.entries?.basis || ''}</p>}
        <p data-testid="net-today-asof">Net = gross minus charges paid {chargesDay} (after charges); {dn.label || 'as-of unknown'}.</p>
      </div>}),
    na({id: 'openpnl', label: 'Open P&L', ...base, loading,
      value: loading ? null : !open.length ? 'None open' : unreal === null ? null : kpiMoney(unreal, {sign: true}),
      reason: open.length && unreal === null ? 'an open trade has no profit or loss in your trade record yet' : undefined,
      change: open.length ? `${open.length} open` : '', numeric: open.length ? unreal : null,
      state: open.some(r => r.p?.stop_reached || r.p?.risk_now?.stop_reached) ? 'crit' : undefined,
      rules: [{op: '<', value: 0, state: 'act'}],
      help: TRADES_KPI_HELP.openpnl,
      source: 'Your trade record: open quantity × (price − your average) of each open trade',
      detail: <p>{strip?.open?.sub || 'gross · open trade rows'}{strip?.livePrices ? ` · ${strip.livePrices.text}` : ''}.</p>}),
    na({id: 'wonlost', label: 'Won / lost', ...base, loading, value: wins === null || losses === null ? null : `${wins} / ${losses}`, unit: 'trades',
      reason: wins === null || losses === null ? 'your trade record has no wins / losses for today' : undefined,
      change: wins !== null && losses !== null && wins + losses > 0 ? `${Math.round((100 * wins) / (wins + losses))} % won` : '',
      numeric: wins !== null && losses !== null && wins + losses > 0 ? wins / (wins + losses) : null, rules: [{op: '<', value: 0.5, state: 'act'}],
      help: TRADES_KPI_HELP.wonlost, source: 'Your trade record: today\'s wins and losses'}),
    // T-993 (owner 17 Oct, T-981): Profit given back from the day's best point of THE day net (recorded by the trades
    // service), with the Kept today line beside Net today: "Best today ₹8,200 at 10:41 · kept 62% · 3 trades since"
    na({id: 'giveback', label: 'Profit given back', ...base, loading, value: kept.value,
      reason: kept.value === null ? kept.reason : undefined,
      change: kept.line, numeric: kept.givenBack, rules: [{op: '>', value: 0, state: 'act'}],
      help: TRADES_KPI_HELP.giveback,
      source: 'The trades service’s record of the day: the best day net so far today and how much of it is kept',
      detail: <div data-testid="keep-gains">
        {kept.line ? <p data-testid="keep-today-line">{kept.line}</p> : null}
        {kept.reason ? <p>{kept.reason}</p> : null}
        <p>{day?.kept_today?.basis || 'Basis: the day net every screen shows.'}</p>
        <p>The record of earlier days (best, close, given back) is in History › Performance.</p>
      </div>}),
    na(rulesTile(ruleBreaks(lanes || {}, ctx || {}), base, loading)),
  ];
}

/** History's own figures over the closed trades of the range: the Tracker's net after charges per trade (a trade without
 *  a net is counted apart, never added as zero); shares sold from your holdings are not trades. */
export function historyFigures(rows = []) {
  const trades = rows.filter(r => r?.kind === 'closed' && !isHoldingsSale(r.p));
  const known = trades.filter(r => isNum(r.p?.net_since_entry)).map(r => ({net: Number(r.p.net_since_entry), day: istDateKey(r.p.exit_at || r.p.closed_at)}));
  const sum = xs => xs.reduce((a, b) => a + b, 0);
  const wins = known.filter(t => t.net > 0).map(t => t.net), losses = known.filter(t => t.net < 0).map(t => t.net);
  const byDay = new Map();
  for (const t of known) if (t.day) byDay.set(t.day, (byDay.get(t.day) || 0) + t.net);
  const worst = [...byDay].sort((a, b) => a[1] - b[1])[0] || null;
  return {count: trades.length, unknown: trades.length - known.length, net: known.length ? sum(known.map(t => t.net)) : null,
    wins: wins.length, losses: losses.length, avgWin: wins.length ? sum(wins) / wins.length : null, avgLoss: losses.length ? sum(losses) / losses.length : null,
    worstDay: worst && worst[1] < 0 ? {day: worst[0], net: worst[1]} : null};
}

const dayWords = iso => (iso ? istDate(`${iso}T12:00:00+05:30`) : '');
/** Trades › History (design 8.2, its own strip): Net this period, Win rate, Average win / loss, Worst day, Trades. */
export function historyKpis({lanes, ctx, range, loading, error}) {
  const f = historyFigures(TAB_ROWS.history(allLanes(lanes)));
  const period = range?.from && range?.to ? `${dayWords(range.from)} – ${dayWords(range.to)}` : 'this range';
  const why = error ? `closed trades not readable (${error})` : undefined;
  const none = f.count ? null : 'No trades';
  const decided = f.wins + f.losses;
  const breaks = ruleBreaks(lanes || {}, ctx || {}, 'history').reduce((s, b) => s + b.n, 0);
  return [
    {id: 'periodnet', label: 'Net this period', loading, value: f.net === null ? none : kpiMoney(f.net, {sign: true}), numeric: f.net,
      reason: why || (f.count && f.net === null ? 'no trade in this range has a net after charges yet' : undefined),
      change: [period, f.unknown ? `${f.unknown} without a net yet (not added)` : ''].filter(Boolean).join(' · '),
      rules: [{op: '<', value: 0, state: 'crit'}, {op: '>', value: 0, state: 'ok'}],
      help: TRADES_KPI_HELP.periodnet, source: 'Your trade record: closed trades, net after charges'},
    {id: 'winrate', label: 'Win rate', loading, value: decided ? percentOf(f.wins / decided) : none, numeric: decided ? f.wins / decided : null,
      reason: why || (f.count && !decided ? 'no trade with a net yet' : undefined), change: decided ? `${f.wins} won of ${decided}` : '',
      rules: [{op: '<', value: 0.5, state: 'act'}], help: TRADES_KPI_HELP.winrate},
    {id: 'avgwinloss', label: 'Average win / loss', loading, reason: why,
      value: f.avgWin === null && f.avgLoss === null ? none : `${kpiMoney(f.avgWin)} / ${kpiMoney(f.avgLoss, {sign: true})}`,
      change: f.avgWin !== null && f.avgLoss !== null ? `a win is ${fixed(f.avgWin / Math.abs(f.avgLoss), 1)}× a loss` : '',
      help: TRADES_KPI_HELP.avgwinloss},
    {id: 'worstday', label: 'Worst day', loading, reason: why, numeric: f.worstDay?.net ?? null,
      value: f.worstDay ? kpiMoney(f.worstDay.net, {sign: true}) : f.count ? 'No losing day' : 'No trades',
      change: f.worstDay ? istDateWeekday(`${f.worstDay.day}T12:00:00+05:30`) : '', rules: [{op: '<', value: 0, state: 'act'}],
      help: TRADES_KPI_HELP.worstday},
    {id: 'trades', label: 'Trades', loading, reason: why, value: loading ? null : String(f.count), unit: 'trades',
      change: [period, breaks ? `rules broken ${breaks}` : ''].filter(Boolean).join(' · '),
      help: TRADES_KPI_HELP.trades},
  ];
}
