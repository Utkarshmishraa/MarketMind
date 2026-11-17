// Owner 9 Nov 2026 ("refactor, not change"): Trades > Performance's history parts, moved back from
// components/personal/model.js and lib/keep-gains.js (deleted in the 8-9 Nov Trades rebuild): the period buttons, the
// figures of the chosen period, the equity by day, the trading calendar's months and the gave-back rows. Every figure is
// the trades service's (GET /api/trades/analytics, core/trades/analytics_review.py); this file only shapes and words
// it. Pure: no DOM, fetch or clock of its own.
import {istDate} from '@/lib/ist-format';
import {sentenceMoney} from '@/lib/ui-core/money.js';
import {specialSession} from '@/lib/market-calendar';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';

export const PERIODS = Object.freeze([['today', 'Today'], ['week', 'Week'], ['month', 'Month'], ['all', 'All']]);
export const DEFAULT_PERIOD = 'month';
// T-3419: `account` = the viewer's Kite account choice (a, b or both; lib/account-choice)
export const ANALYTICS_PATH = (period, account = DEFAULT_ACCOUNT) => withAccount(`/api/trades/analytics?period=${encodeURIComponent(period)}`, account);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);

/** A day's net in words when the service sent none: its trades without a net said, never a bare dash (review 14 Nov). */
export function dayNetMissing(cell) {
  const n = num(cell?.n_unknown);
  return n ? `Unavailable · ${n} trade${n === 1 ? '' : 's'} without net` : null;
}

/** Equity by day: day net, cumulative and drawdown in rupees (old model.js equityByDay); `missing` says why a net is absent. */
export function equityByDay(points = [], cells = []) {
  const lastOfDay = {};
  for (const p of Array.isArray(points) ? points : []) if (p?.date) lastOfDay[p.date] = p;
  const net = Object.fromEntries((Array.isArray(cells) ? cells : []).map(c => [c.date, c]));
  return Object.keys(lastOfDay).sort().map(d => ({date: d, net: net[d]?.net_pnl ?? null, n: net[d]?.n_trades ?? null,
    missing: num(net[d]?.net_pnl) === null ? dayNetMissing(net[d]) : null,
    cumulative: lastOfDay[d].equity, drawdown: lastOfDay[d].drawdown}));
}

/** The analytics answer as the Performance card's figures (the same shape the Trades view's 30-day part serves). */
export function periodPerf(data) {
  const ov = obj(data?.overview);
  if (!ov) return null;
  return {figures: {net_pnl: ov.net_pnl, win_rate: ov.win_rate, expectancy: ov.expectancy, expectancy_r: ov.expectancy_r,
    profit_factor: ov.profit_factor, charges: ov.charges}, max_drawdown: ov.max_drawdown, streaks: ov.streaks,
  equity: Array.isArray(data.equity) ? data.equity : [], days: equityByDay(data.equity, data.calendar),
  r_unknown: num(data.coverage?.r_unknown) || 0};
}

// UI spec TH4 (16 Nov: "2026-11-01 to 2026-11-16"): a span of IST days in words, "1–16 Nov" (one month) or "28 Oct – 3 Nov".
const isoDay = d => (/^\d{4}-\d{2}-\d{2}$/.test(String(d || '')) ? `${d}T12:00:00+05:30` : d);
export function spanWords(from, to) {
  const a = from ? istDate(isoDay(from)) : '', b = to ? istDate(isoDay(to)) : '';
  if (!a || !b) return a || b || '—';
  if (a === b) return a;
  const [da, ma] = a.split(' '), [db, mb] = b.split(' ');
  return ma === mb && String(from).slice(0, 4) === String(to).slice(0, 4) ? `${da}–${db} ${mb}` : `${a} – ${b}`;
}

/** "12 trades closed on 5 trading days, 1–9 Nov · 1 has no net (its fills were not read)" (old Performance coverage line).
 *  T-3811 (live 17 Nov: "25 closed · 2 sessions · 1–17 Nov · 1 without net · 1 without a stop (trade R unknown)"): in
 *  plain words, each gap with what it means for the figures below. */
export function coverageLine(data) {
  const c = obj(data?.coverage) || {};
  const n = num(c.trades) ?? 0, days = num(c.sessions) ?? 0;
  const noNet = num(c.pnl_unknown), noStop = num(c.r_unknown);
  return [`${n} trade${n === 1 ? '' : 's'} closed on ${days} trading day${days === 1 ? '' : 's'}, ${spanWords(data?.period?.from, data?.period?.to)}`,
    noNet ? `${noNet} ${noNet === 1 ? 'has' : 'have'} no net (fills not read), left out of the rupee figures` : null,
    noStop ? `${noStop} had no stop, so ${noStop === 1 ? 'its' : 'their'} result in R is not known` : null]
    .filter(Boolean).join(' · ');
}

// T-1664: the served schedule reader's day answer -> kind
const DAY_KIND = {OPEN: 'trading', HOLIDAY: 'holiday', WEEKEND: 'weekend'};
export function calendarDayKind(schedule, iso) {
  if (specialSession(schedule, iso)) return 'special';
  return DAY_KIND[schedule?.session_days?.days?.[iso]] || 'unverified';
}

/** One month as weeks (Mon-Sun) from the served schedule; booked cells by date; today's open figure on its date only. */
export function tradingMonth(month, schedule, cells = [], openToday = null) {
  const [y, m] = String(month).split('-').map(Number);
  if (!y || !m) return [];
  const byDate = Object.fromEntries((cells || []).map(c => [c.date, c]));
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7;
  const out = [];
  let week = Array.from({length: lead}, () => null);
  for (let d = 1; d <= days; d += 1) {
    const date = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    const kind = calendarDayKind(schedule, date);
    const c = byDate[date];
    const trading = kind !== 'weekend' && kind !== 'holiday';
    week.push({date, day: d, kind, net: c?.net_pnl ?? null, gross: c?.gross ?? null, charges: c?.charges ?? null, sells: c?.n_sells ?? 0,
      partSales: c?.n_part_sales ?? 0, unpriced: c?.n_unpriced ?? 0, chargesUnknown: c?.n_charges_unknown ?? 0, older: c?.n_older ?? 0,
      open: trading && openToday?.date === date ? openToday : null, recorded: Boolean(c), conflict: Boolean(c) && !trading});
    if (week.length === 7) { out.push(week); week = []; }
  }
  if (week.length) out.push([...week, ...Array.from({length: 7 - week.length}, () => null)]);
  return out;
}

export function monthsBetween(from, to) {
  const out = [];
  if (!from || !to) return out;
  let [y, m] = from.slice(0, 7).split('-').map(Number);
  const [ty, tm] = to.slice(0, 7).split('-').map(Number);
  while (y < ty || (y === ty && m <= tm)) { out.push(`${y}-${String(m).padStart(2, '0')}`); m += 1; if (m > 12) { m = 1; y += 1; } if (out.length > 24) break; }
  return out;
}

/** A session day ('2026-11-05') as a time inside that IST day (its UTC noon), for the one IST day format. */
const sessionNoon = day => { const [y, m, d] = String(day).split('-').map(Number); return Date.UTC(y, m - 1, d, 12); };

/** The last sessions' best point, close and amount given back, newest first (old lib/keep-gains.js gaveBackRows). */
export function gaveBackRows(record) {
  const g = obj(record);
  const rows = (Array.isArray(g?.rows) ? g.rows : []).filter(obj).map(r => ({key: r.session, date: istDate(sessionNoon(r.session)),
    best: r.recorded ? sentenceMoney(num(r.best)) : 'not recorded',
    close: num(r.close) === null ? 'not kept' : sentenceMoney(num(r.close), {sign: true}),
    gaveBack: r.recorded && num(r.given_back) !== null ? sentenceMoney(num(r.given_back)) : '—',
    // T-3913: what the close adds (the service's split): the trades closed that day and the positions open from entry
    parts: num(r.closed_net) === null || num(r.open_from_entry) === null ? '' :
      `closed ${sentenceMoney(num(r.closed_net), {sign: true})} · open from entry ${sentenceMoney(num(r.open_from_entry), {sign: true})}`}));
  return {rows, basis: g?.basis || '',
    empty: g ? 'No finished session recorded yet. The best point is recorded from the first live session after this change.'
      : 'The trades service did not send the per-session record.'};
}

/** A rule adherence row's note (old Performance table): "2 not measurable" or "needs n ≥ 20 (have 3)". */
export function adherenceNote(a) {
  if (a.unavailable) return `${a.unavailable} not measurable`;
  return a.n < (a.min_n || 20) ? `needs n ≥ ${a.min_n || 20} (have ${a.n})` : '';
}
