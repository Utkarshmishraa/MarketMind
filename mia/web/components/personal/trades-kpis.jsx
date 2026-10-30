// T-1402 (T-1394 spec 6.3): the KPI strip of Trades › Today / History. Pure: the Tracker day block (positions payload
// `day`), the page strip (model.stripFigures), the list lanes and risk-day's loss pattern in, the six KPIs out (layout
// component ui/KpiStrip). Nothing is computed that the services did not send: counts of the rows on the page, and
// formatting. Open risk at the stops is NOT here (it lives once, in the Market panel); Kite cash is on Trades › Holdings.
import {kpiMoney, sentenceMoney} from '@/lib/ui-core/money.js';
import {dayNetKpi, dayNetView, isNum} from '@/lib/personal-trades';
import {emptyLine} from '@/lib/ui-core/empty-words.js';
import {matchesFilter} from './model';

const num = v => (isNum(v) ? Number(v) : null);
// T-1478: a day's net is signed, the same rule as the Dashboard "My day, net" tile for the same figure (+₹1,924, never ₹1,924)
const money = v => (num(v) === null ? null : kpiMoney(num(v), {sign: true}));

function GainDetails({give, gains}) {
  const sincePeak = num(gains.entriesSincePeak);
  const minutes = num(gains.minutesSinceLastExit);
  const record = gains.reentryRecord || {};
  const attempts = num(record.within_5_minutes ?? record.reentries_within_5m ?? record.reentries ?? record.attempts ?? record.count);
  const wins = num(record.wins ?? record.won ?? record.win_count);
  const days = gains.gaveBackDays || [];
  const dayRows = days.map((row, i) => {
    const day = row?.day || row?.date || row?.session_day;
    const peak = num(row?.peak_realised_net ?? row?.peak);
    const given = num(row?.given_back_from_peak ?? row?.given_back ?? row?.amount);
    if (!day || peak === null || given === null) return null;
    return <li key={`${day}-${i}`}>{day}: kept {kpiMoney(peak - given)} of {kpiMoney(peak)}</li>;
  }).filter(Boolean);
  return <section aria-label="Keep the gains" data-testid="keep-gains">
    {give?.state === 'ok' && num(gains.kept) !== null ? <p data-testid="keep-today-line">Kept today {kpiMoney(gains.kept)} of the {kpiMoney(give.peak)} best result{num(gains.current) < 0 ? ` · current result ${kpiMoney(gains.current)}` : ''}{sincePeak === null ? '' : ` · ${sincePeak} trade${sincePeak === 1 ? '' : 's'} opened since`}</p> : null}
    {minutes !== null && minutes >= 0 && minutes <= 5 ? <section data-testid="just-exited-card" aria-label="Just exited">
      <b>Just exited · {minutes < 1 ? 'less than 1' : Math.floor(minutes)} min ago</b>
      <p>{attempts !== null && wins !== null ? `Re-entries within 5 minutes: ${wins} of ${attempts} won.` : 'Your re-entry record is not available yet.'}</p>
    </section> : null}
    {dayRows.length ? <section aria-label="Recent give-back days" data-testid="gave-back-history"><b>Recent give-back days</b><ul>{dayRows}</ul></section> : null}
  </section>;
}

/** The loss streak from GET /api/orchestrator/risk-day `pattern` (advisory facts, D-006) and the owner's warn level. */
export function lossStreak(riskDay) {
  const pattern = riskDay?.pattern || null;
  const n = num(pattern?.facts?.losses_in_a_row);
  const check = (pattern?.checks || []).find(c => c?.name === 'loss_streak');
  return {n, limit: num(check?.limit), text: check?.text || null, reason: pattern ? (n === null ? pattern?.note || 'the loss pattern has no facts today' : null) : riskDay ? 'risk-day sent no loss pattern' : null};
}

/** The rows on the page that broke a rule / have no stop (the two red chips). */
// T-2395 (live 30 Oct: 'Rule broken 20 trades' with one trade today): the rows each tab lists. The Today tiles and chips
// counted every lane, the History range's earlier trades included; each now counts only the rows its tab shows.
export const TAB_ROWS = Object.freeze({
  today: lanes => [...lanes.open, ...lanes.carried, ...lanes.closedToday],
  history: lanes => [...lanes.closedToday, ...lanes.earlier],
});
export function ruleCounts(lanes, ctx, tab = 'today') {
  // T-1525: each closed trade is counted once
  const rows = TAB_ROWS[tab]({open: [], carried: [], closedToday: [], earlier: [], ...lanes});
  return {broken: rows.filter(r => matchesFilter(r, 'broken', ctx)).length, noStop: rows.filter(r => matchesFilter(r, 'nostop', ctx)).length};
}

/**
 * The six KPIs in priority order (the 6th shows from 1600 px; at 1366 it stays in the 5th KPI's drawer).
 * `at` is the last successful Kite fills read (the age of every Tracker figure); `closed` = the session is over.
 */
export function tradesKpis({day, strip, lanes, ctx, riskDay, riskDayAt, riskDayError, loading, error, staleAfterS = 60, session = null}) {
  const at = strip?.lastSync || null;
  const closed = Boolean(strip?.marketClosed);
  const base = {asOf: at, staleAfterS, closed};
  // T-1098: the shared empty words (ui/EmptyState): no fills read yet is waiting for them (pre-open: "Expected from 09:15")
  const why = error ? emptyLine({state: 'unavailable', title: 'Trade Tracker positions not readable', reason: error})
    : !at && !loading ? emptyLine({state: 'waiting', what: 'Kite fills', session}) : null;
  const na = (k) => (why && k.value === null ? {...k, reason: why} : k);
  // T-2113: Net today is the Tracker's ONE day net (Kite positions P&L from each leg's entry - charges paid today), the same
  // figure as the Dashboard "My day, net"; its own as-of and STALE / closed state (the closed-legs-only sum is gone)
  const dn = dayNetView(day);
  const net = dn.value;
  const trades = num(day?.trades);
  const wins = num(day?.wins), losses = num(day?.losses);
  const open = [...(lanes?.open || []), ...(lanes?.carried || [])];
  const unreal = num(strip?.open?.value);
  const counts = ruleCounts(lanes || {open: [], carried: [], closedToday: [], earlier: []}, ctx || {});
  const give = strip?.discipline?.giveBack || null;
  const gains = strip?.discipline?.keepGains || {};
  const streak = lossStreak(riskDay);
  const charges = dn.charges;
  const breakdown = day?.charges_breakdown && typeof day.charges_breakdown === 'object' ? Object.entries(day.charges_breakdown) : [];
  return [
    // an empty day is no trades closed, not zero and not "not available". T-1012 (root cause of the e2e failure): the
    // Tracker's answer with no closed rows and no day block (no `trades`, no sync stamp) read "Not available: Kite fills not
    // synced yet", three-way like the old band; the old band and this list both say "No trades closed today" for it, so the
    // KPI does too once the positions read answered without an error (the age stays empty: no sync time is claimed)
    // T-2113 (live 29 Oct): the one day-net KPI (lib dayNetKpi, also the Desk's): ₹0 + "no trades today" for a day
    // without trades, the last session's figure + "Closed · <date>" off-market. No day_net sent: the T-1012 words above
    na({...base, ...dayNetKpi(day, {id: 'net', label: 'Net today', loading, staleAfterS: base.staleAfterS}),
      ...(day?.day_net ? {} : {asOf: base.asOf, closed: base.closed,
        value: net === null && (trades === 0 || (trades === null && !error && !loading && !(lanes?.closedToday || []).length)) ? 'No trades' : money(net)}),
      ...(day?.day_net && (dn.closed || day.day_net.legs === 0) ? {} : {change: trades === null ? '' : `${trades} trade${trades === 1 ? '' : 's'}`}),
      detail: <div data-testid="net-today-detail">
        <p data-testid="net-today-parts">{dn.partsLine}</p>
        {dn.m2mLine ? <p data-testid="net-today-m2m">{dn.m2mLine}</p> : null}
        <p>Charges paid today: <b>{charges === null ? 'not available' : sentenceMoney(charges)}</b> · closed trades {sentenceMoney(dn.chargesClosed)}, open trades' entries {sentenceMoney(dn.chargesOpen)}</p>
        {breakdown.length ? <table className="ui-table" data-testid="charges-breakdown"><caption>Closed trades' charges</caption><tbody>{breakdown.map(([k, v]) => <tr key={k}><th scope="row">{k.replaceAll('_', ' ')}</th><td>{sentenceMoney(num(v))}</td></tr>)}</tbody></table> : null}
        <p>Trades opened today: {num(strip?.trades?.value) ?? '—'} (count only, no limit). {strip?.discipline?.entries?.basis || ''}</p>
        <p data-testid="net-today-asof">Net = gross minus charges paid today; {dn.label || 'as-of unknown'}.</p>
      </div>}),
    na({id: 'wonlost', label: 'Won / lost', ...base, loading, value: wins === null || losses === null ? null : `${wins} / ${losses}`, unit: 'trades',
      reason: wins === null || losses === null ? 'the Tracker day block has no wins / losses' : undefined,
      change: wins !== null && losses !== null && wins + losses > 0 ? `${Math.round((100 * wins) / (wins + losses))} % won` : '',
      numeric: wins !== null && losses !== null && wins + losses > 0 ? wins / (wins + losses) : null, rules: [{op: '<', value: 0.5, state: 'act'}],
      help: 'Closed trades today that made money / lost money.', source: 'Tracker personal/positions day.wins / day.losses'}),
    na({id: 'open', label: 'Open now', ...base, loading, value: loading ? null : String(open.length), unit: 'trades',
      change: open.length && unreal !== null ? kpiMoney(unreal, {sign: true}) : '', changeValue: unreal ?? undefined, changeKind: 'money',
      state: open.some(r => r.p?.stop_reached || r.p?.risk_now?.stop_reached) ? 'crit' : 'info',
      help: 'Your open trades and their profit or loss now, before charges.', source: 'Tracker personal/positions?status=all items (OPEN) · unrealised',
      detail: <p>{strip?.open?.sub || 'gross · open trade rows'}{strip?.livePrices ? ` · ${strip.livePrices.text}` : ''}. Your open risk at the stops is in the Market panel (one place).</p>}),
    na({id: 'broken', label: 'Rule broken', ...base, loading, value: loading ? null : String(counts.broken), unit: 'trades', change: `no stop: ${counts.noStop}`,
      numeric: counts.broken + counts.noStop, rules: [{op: '>', value: 0, state: 'crit'}, {op: '==', value: 0, state: 'ok'}],
      help: "Today's trades (open now, carried and closed today) that broke one of your measurable rules, and those with no stop. The red chips in the list filter them.",
      source: "closed-trade rule checks (the Tracker's review.checks) · open rows without risk_now.stop"}),
    na({id: 'giveback', label: 'Given back', ...base, loading, value: give && give.state === 'ok' ? kpiMoney(give.value) : null,
      reason: give && give.state !== 'ok' ? give.sub : undefined,
      change: give && give.state === 'ok' ? `peak ${kpiMoney(give.peak)}` : '', numeric: give?.value ?? null, rules: [{op: '>', value: 0, state: 'act'}],
      help: "How much of today's best closed result you have given back since. A fact; nothing is blocked.", source: `Tracker day.given_back_from_peak · peak_realised_net (${give?.basis || 'closed legs, net'})`,
      detail: <><p>{give?.sub || 'Given-back figures are not available yet.'}</p><GainDetails give={give} gains={gains} /></>}),
    {id: 'streak', label: 'Losses in a row', asOf: riskDayAt || null, staleAfterS: 180, closed,
      loading: !riskDay && !riskDayError, value: streak.n === null ? null : String(streak.n),
      reason: riskDayError ? `risk-day not readable (${riskDayError})` : streak.reason || undefined,
      change: streak.limit !== null ? `warns at ${streak.limit}` : '', numeric: streak.n,
      rules: streak.limit !== null ? [{op: '>=', value: streak.limit, state: 'act'}] : [],
      help: 'Losing trades in a row today. Advisory: your preference warns, nothing is blocked.', source: 'Orchestrator day risk: losing trades in a row',
      detail: streak.text ? <p>{streak.text}</p> : null},
  ];
}
