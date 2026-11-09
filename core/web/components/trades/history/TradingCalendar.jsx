'use client';
// Owner 9 Nov 2026 ("refactor, not change"): the trading calendar, moved back from components/personal/Performance.jsx
// (deleted in the 9 Nov Trades rebuild). T-3089: each trading day's P&L BOOKED after charges (every sell on its own
// day, part-sales included; today's open legs apart), the month totals, weekends, NSE holidays and special sessions
// from the served session schedule; an empty trading day is "no trades recorded", never a zero. The figures are the
// trades service's (GET /api/trades/analytics booked_calendar); this file only draws them.
import {exactMoney} from '@/lib/ui-core/money.js';
import {monthsBetween, tradingMonth} from './history-model';
import styles from './History.module.css';

const DASH = '—';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const tone = v => (!isNum(v) || v === 0 ? undefined : v > 0 ? 'up' : 'down');
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const whole = v => exactMoney(Math.round(Number(v)), {sign: true}).replace('.00', '');

/** T-3089: a booked day's tooltip: what the cell is made of, in plain words. */
export function bookedTitle(c) {
  const parts = [`${c.date}: booked after charges ${exactMoney(c.net, {sign: true})}`,
    `gross ${exactMoney(c.gross, {sign: true})}`, `charges ${exactMoney(c.charges)}`, plural(c.sells, 'sell')];
  if (c.partSales) parts.push(`${plural(c.partSales, 'part-sale')} included (the rest still held)`);
  if (c.unpriced) parts.push(`${c.unpriced} unpriced, left out of the figure`);
  if (c.chargesUnknown) parts.push(`charges unknown on ${plural(c.chargesUnknown, 'leg')}, left out of the charges`);
  if (c.older) parts.push(`${c.older} from the older closed-trade record (no fills recorded for it)`);
  return parts.join(' · ');
}

const openTitle = open => `${plural(open.open_legs, 'open leg')} now ${isNum(open.gross) ? exactMoney(open.gross, {sign: true}) : '(price not known)'}: from each leg's buy price, not booked until sold`;

function Cell({c}) {
  if (!c) return <td />;
  if (c.kind === 'weekend') return <td data-kind="weekend" title={`${c.date}: weekend`}>{c.day}{c.conflict ? <small>P&amp;L on a non-trading day: check the data</small> : null}</td>;
  if (c.kind === 'holiday') return <td data-kind="holiday" title={`${c.date}: NSE holiday`}>{c.day}<small>HOLIDAY</small>{c.conflict ? <small>P&amp;L on a holiday: check the data</small> : null}</td>;
  const note = c.kind === 'special' ? ' (special session)' : c.kind === 'unverified' ? ' (day not verified by the session schedule)' : '';
  return <td data-kind={c.kind} data-tone={tone(c.net)} title={(c.recorded ? bookedTitle(c) : `${c.date}: no trades recorded (not a confirmed zero)`) + (c.open ? ` · ${openTitle(c.open)}` : '') + note}>
    {c.day}{c.kind === 'special' ? <small>SPECIAL</small> : null}<small>{c.recorded ? (isNum(c.net) ? whole(c.net) : DASH) : ''}</small>
    {c.unpriced ? <small data-testid="calendar-unpriced">{c.unpriced} unpriced</small> : null}
    {c.older ? <small>older record</small> : null}
    {c.open ? <small data-testid="calendar-open">open {isNum(c.open.gross) ? whole(c.open.gross) : DASH}</small> : null}</td>;
}

export default function TradingCalendar({period, schedule, calendar}) {
  if (!schedule?.session_days) return <p className={styles.warn}>Not available: the session schedule is not readable, so trading days and holidays cannot be marked.</p>;
  const months = monthsBetween(period?.from, period?.to);
  return <div className={styles.calendars}>
    {calendar?.reason ? <p className={styles.warn} data-testid="calendar-reason">{calendar.reason}</p> : null}
    {months.map(month => {
      const weeks = tradingMonth(month, schedule, calendar?.days, calendar?.open_today);
      const label = new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-IN', {month: 'short', year: 'numeric', timeZone: 'UTC'});
      const total = (calendar?.months || []).find(m => m.month === month);
      return <table key={month} className={styles.cal} aria-label={`Booked P&L after charges by trading day, ${label}`} data-testid="calendar">
        <caption>{label}{total ? <small data-testid="calendar-month-total"> · booked after charges {exactMoney(total.net_pnl, {sign: true})}{total.n_unpriced ? ` · ${total.n_unpriced} unpriced` : ''}</small> : null}</caption>
        <thead><tr>{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => <th key={d} scope="col">{d}</th>)}</tr></thead>
        <tbody>{weeks.map((w, i) => <tr key={i}>{w.map((c, j) => <Cell key={j} c={c} />)}</tr>)}</tbody>
      </table>;
    })}
    <p className={styles.dim}>Each day: booked after charges, every sell on its own day, part-sales included. Open legs show apart on today only. An empty trading day is &quot;no trades recorded&quot;, not zero.</p>
  </div>;
}
