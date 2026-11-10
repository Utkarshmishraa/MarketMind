'use client';
// T-3284 (owner 9 Nov 2026: the Trades rebuild dropped them): the Performance figures and the equity and drawdown chart,
// moved back from components/personal/Performance.jsx (deleted in e2cc54be4) onto the new Trades page. The figures are the
// trades service's (the Trades view's results part `performance`, core/trades/view_results.py); this only says them.
// Descriptive statistics of your own closed trades, no advice.
import {useEffect, useState} from 'react';
import {exactMoney, percentOf} from '@/lib/ui-core/money.js';
import {EquityChart} from './EquityChart';
import {DASH, rMult, tone} from './trades-words';
import styles from './Trades.module.css';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const ci = m => (Array.isArray(m?.ci95) && m.ci95.length === 2 ? m.ci95 : null);

// A metric object ({value, n, reason, min_n, ci95}) -> display text. Never a number without n (old lib/personal-trades).
export function metricText(m, fmt = v => String(v)) {
  if (!m || typeof m !== 'object') return {value: DASH, note: 'no data'};
  if (m.reason === 'LOW_SAMPLE') return {value: DASH, note: `needs n ≥ ${m.min_n} (have ${m.n ?? 0})`, low: true};
  if (!isNum(m.value)) return {value: DASH, note: m.reason ? String(m.reason).replace(/_/g, ' ').toLowerCase() : `n=${m.n ?? 0}`};
  return {value: fmt(Number(m.value)), note: `n=${m.n}`};
}

function Kpi({label, metric, fmt, extra}) {
  const t = metricText(metric, fmt);
  const range = ci(metric);
  return <div className={styles.kpi} data-testid="perf-kpi">
    <span>{label}</span>
    <b className={styles.num}>{t.value}</b>
    <small>{t.note}{range ? ` · 95% ${fmt(range[0])} to ${fmt(range[1])}` : ''}{extra ? ` · ${extra}` : ''}</small>
  </div>;
}

/** Net P&L: the partial sum (with its coverage) when some trades have no charges yet (old NetKpi, live 23 Oct). */
export function NetKpi({metric}) {
  if (isNum(metric?.value) || !isNum(metric?.partial_value)) return <Kpi label="Net P&L" metric={metric} fmt={v => exactMoney(v, {sign: true})} />;
  const missing = Number(metric.n_missing_costs) || 0, total = (Number(metric.n) || 0) + missing;
  return <div className={styles.kpi} data-testid="net-pnl-partial" title="Sum of the closed trades whose charges are known; the others are not counted">
    <span>Net P&amp;L</span>
    <b className={styles.num}>{exactMoney(metric.partial_value, {sign: true})}</b>
    <small>{metric.n} of {total} trades with charges · {missing} without charges not counted</small>
  </div>;
}

const EQUITY_PREF = 'mia.pt.v2.equityChart';

export default function Performance({perf, initialOpen}) {
  // User, 8 Oct: the equity and drawdown chart is kept open (closing it is remembered on this browser only).
  const [open, setOpen] = useState(initialOpen ?? true);
  useEffect(() => {
    if (initialOpen !== undefined) return;
    try { if (window.localStorage.getItem(EQUITY_PREF) === 'closed') setOpen(false); } catch { /* preference only */ }
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = () => setOpen(o => {
    try { window.localStorage.setItem(EQUITY_PREF, o ? 'closed' : 'open'); } catch { /* preference only */ }
    return !o;
  });
  if (!perf) return null;
  const f = perf.figures || {}, mdd = perf.max_drawdown || {}, st = perf.streaks || {}, days = perf.days || [];
  return <div data-testid="performance">
    <div className={styles.kpis}>
      <NetKpi metric={f.net_pnl} />
      <Kpi label="Win rate" metric={f.win_rate} fmt={v => percentOf(v)} />
      <Kpi label="Expectancy (₹, net)" metric={f.expectancy} fmt={v => exactMoney(v, {sign: true})} />
      <Kpi label="Expectancy (trade R, gross)" metric={f.expectancy_r} fmt={v => rMult(v)}
        extra={perf.r_unknown ? `${perf.r_unknown} without a stop` : ''} />
      <Kpi label="Profit factor" metric={f.profit_factor} fmt={v => Number(v).toFixed(2)} />
      <div className={styles.kpi} data-testid="perf-kpi"><span>Max drawdown</span><b className={styles.num}>{isNum(mdd.value) ? exactMoney(mdd.value, {sign: true}) : DASH}</b>
        <small>n={mdd.n ?? 0}</small></div>
      <div className={styles.kpi} data-testid="perf-kpi"><span>Charges</span><b className={styles.num}>{isNum(f.charges?.value) ? exactMoney(f.charges.value) : DASH}</b>
        <small>{isNum(f.charges?.drag_pct_of_gross) ? `${f.charges.drag_pct_of_gross}% of gross` : DASH} · n={f.charges?.n ?? 0}</small></div>
      <div className={styles.kpi} data-testid="perf-kpi"><span>Longest losing streak</span><b className={styles.num}>{isNum(st.longest_loss) ? st.longest_loss : DASH}</b><small>n={st.n ?? 0}</small></div>
    </div>
    <h4 className={styles.subHead}>Equity and drawdown <button type="button" className={styles.pill} aria-expanded={open}
      aria-label={`${open ? 'Close' : 'Open'} equity and drawdown chart`} onClick={toggle}>{open ? 'Close chart' : 'Open chart'}</button></h4>
    {open ? <EquityChart points={perf.equity} /> : null}
    {days.length ? <details className={styles.noteShots}><summary>Daily figures ({days.length})</summary><div className={styles.scroll}><table className={styles.table} data-testid="equity-table">
      <thead><tr><th scope="col">Date</th><th scope="col" className={styles.num}>Net</th><th scope="col" className={styles.num}>Cumulative</th><th scope="col" className={styles.num}>Drawdown ₹</th></tr></thead>
      <tbody>{days.map(d => <tr key={d.date}><td>{d.date}</td><td className={styles.num} data-tone={tone(d.net)}>{exactMoney(d.net, {sign: true})}</td>
        <td className={styles.num} data-tone={tone(d.cumulative)}>{exactMoney(d.cumulative, {sign: true})}</td><td className={styles.num}>{exactMoney(d.drawdown, {sign: true})}</td></tr>)}</tbody>
    </table></div></details> : null}
  </div>;
}
