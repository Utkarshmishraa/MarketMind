'use client';
// T-3284 (owner 9 Nov 2026: the Trades rebuild dropped them): the Performance figures and the equity and drawdown chart,
// moved back from components/personal/Performance.jsx (deleted in e2cc54be4) onto the new Trades page. The figures are the
// trades service's (the Trades view's results part `performance`, core/trades/view_results.py); this only says them.
// Descriptive statistics of your own closed trades, no advice.
import StatTile from '@/components/ui/StatTile';
import {istDateWeekday} from '@/lib/ist-format';
import {useEffect, useState} from 'react';
import {exactMoney, percentOf} from '@/lib/ui-core/money.js';
import {EquityChart} from './EquityChart';
import {DASH, rMult, tone} from './trades-words';
import styles from './Trades.module.css';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const dayOf = d => (/^\d{4}-\d{2}-\d{2}$/.test(String(d || '')) ? istDateWeekday(`${d}T12:00:00+05:30`) : '') || d;   // UI spec X9: a day in words
const ci = m => (Array.isArray(m?.ci95) && m.ci95.length === 2 ? m.ci95 : null);
const trades = n => `${n ?? 0} trade${n === 1 ? '' : 's'}`;
const signTone = v => tone(v);

/** A metric object ({value, n, reason, min_n, ci95, provisional_value}) -> what its tile says (owner 12 Nov 2026: less
 * text). `value` is the shown figure; an early figure (below its minimum sample, the service's LOW_SAMPLE with its
 * `provisional_value`, or a win rate under its headline n) is still shown, with `early` {n, min} for its small chip;
 * `tip` holds the notes (n, 95% range, why there is no figure) for the tile's tooltip, never a paragraph. */
export function metricText(m, fmt = v => String(v)) {
  if (!m || typeof m !== 'object') return {value: DASH, raw: null, tip: 'No data', early: null};
  const range = ci(m), rangeTip = range ? ` · 95% range ${fmt(range[0])} to ${fmt(range[1])}` : '';
  if (m.reason === 'LOW_SAMPLE') {
    const raw = isNum(m.provisional_value) ? Number(m.provisional_value) : null;
    return {value: raw === null ? DASH : fmt(raw), raw, early: {n: m.n ?? 0, min: m.min_n},
      tip: `Early figure from ${trades(m.n)}; ${m.min_n} needed for a firm one${rangeTip}`};
  }
  if (!isNum(m.value)) {
    const why = m.reason ? String(m.reason).replace(/_/g, ' ').toLowerCase() : 'no figure';
    return {value: DASH, raw: null, early: null, tip: `${why[0].toUpperCase()}${why.slice(1)} · ${trades(m.n)}`};
  }
  const early = m.headline === false && isNum(m.min_n) ? {n: m.n ?? 0, min: m.min_n} : null;
  return {value: fmt(Number(m.value)), raw: Number(m.value), early,
    tip: `${early ? 'Early figure from ' : ''}${trades(m.n)}${early ? `; ${m.min_n} needed for a firm one` : ''}${rangeTip}`};
}

/** The small "early · 9 of 20" mark beside an early figure. */
export function EarlyChip({early}) {
  return early ? <span className={`ui-chip ${styles.early}`} data-tone="mute" data-testid="early-chip">early · {early.n} of {early.min}</span> : null;
}

/** One figure: its label, the value (toned) with its early chip, an optional picture, at most one short line. The notes
 * sit in the tooltip. */
function Figure({label, value, valueTone, early, tip, line, children, testId = 'perf-kpi'}) {
  return <div data-testid={testId} title={tip}><StatTile label={label} value={<><b data-tone={valueTone}>{value}</b><EarlyChip early={early} /></>}
    sparkline={children} footnote={line || undefined} /></div>;
}

function Kpi({label, metric, fmt, toneOf, line}) {
  const t = metricText(metric, fmt);
  return <Figure label={label} value={t.value} valueTone={toneOf ? toneOf(t.raw) : undefined} early={t.early} tip={t.tip} line={line} />;
}

/** Win rate as a won / lost bar; the counts in one short line, the 95% range in the tooltip. */
export function WinRateKpi({metric}) {
  const t = metricText(metric, v => percentOf(v));
  const n = Number(metric?.n) || 0, won = isNum(t.raw) ? Math.round(t.raw * n) : null;
  return <Figure label="Win rate" value={t.value} early={t.early} tip={t.tip} line={won === null ? '' : `${won} won · ${n - won} lost`}>
    {won === null || !n ? null : <div className={styles.gaugeBar} data-testid="win-bar" role="img" aria-label={`${won} won, ${n - won} lost`}>
      <span className={styles.gaugeFill} data-tone="up" style={{width: `${(100 * won) / n}%`}} />
      <span className={styles.gaugeFill} data-tone="down" style={{left: `${(100 * won) / n}%`, width: `${(100 * (n - won)) / n}%`}} />
    </div>}
  </Figure>;
}

/** Net P&L: the partial sum (with its coverage) when some trades have no charges yet (old NetKpi, live 23 Oct). */
export function NetKpi({metric}) {
  if (isNum(metric?.value) || !isNum(metric?.partial_value)) return <Kpi label="Net P&L" metric={metric} fmt={v => exactMoney(v, {sign: true})} toneOf={signTone} />;
  const missing = Number(metric.n_missing_costs) || 0, total = (Number(metric.n) || 0) + missing;
  return <Figure testId="net-pnl-partial" label="Net P&L" value={exactMoney(metric.partial_value, {sign: true})} valueTone={signTone(metric.partial_value)}
    tip={`Sum of the ${metric.n} closed trades whose charges are known; ${missing} without charges are not counted`}
    line={`${metric.n} of ${total} with charges`} />;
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
      <WinRateKpi metric={f.win_rate} />
      {/* T-3811 (live 17 Nov: "Expectancy (trade R, gross)", "Profit factor 0.14"): what each average means, in words */}
      <Kpi label="Average per trade, after charges" metric={f.expectancy} fmt={v => exactMoney(v, {sign: true})} toneOf={signTone} />
      <Kpi label="Average per trade, in R" metric={f.expectancy_r} fmt={v => rMult(v)} toneOf={signTone}
        line={['before charges; 1 R = the loss to the entry stop', perf.r_unknown ? `${perf.r_unknown} without a stop left out` : ''].filter(Boolean).join(' · ')} />
      <Kpi label="Won for each ₹1 lost" metric={f.profit_factor} fmt={v => exactMoney(v)} toneOf={v => (isNum(v) ? signTone(v - 1) : undefined)}
        line="profit factor: above ₹1 the wins outweigh the losses" />
      <Figure label="Max drawdown" value={isNum(mdd.value) ? exactMoney(mdd.value, {sign: true}) : DASH}
        valueTone={isNum(mdd.value) && mdd.value < 0 ? 'down' : undefined} tip={trades(mdd.n)} />
      <Figure label="Charges" value={isNum(f.charges?.value) ? exactMoney(f.charges.value) : DASH} tip={trades(f.charges?.n)}
        line={isNum(f.charges?.drag_pct_of_gross) ? `${f.charges.drag_pct_of_gross}% of gross` : ''} />
      <Figure label="Longest losing streak" value={isNum(st.longest_loss) ? st.longest_loss : DASH} tip={trades(st.n)} />
    </div>
    <h4 className={styles.subHead}>Equity and drawdown <button type="button" className={styles.pill} aria-expanded={open}
      aria-label={`${open ? 'Close' : 'Open'} equity and drawdown chart`} onClick={toggle}>{open ? 'Close chart' : 'Open chart'}</button></h4>
    {open ? <EquityChart points={perf.equity} /> : null}
    {days.length ? <details className={styles.noteShots}><summary>Daily figures ({days.length})</summary><div className={styles.stackWrap}><table className={`${styles.table} ${styles.stackRows}`} data-testid="equity-table">
      <thead><tr><th scope="col">Date</th><th scope="col" className={styles.num}>Net</th><th scope="col" className={styles.num}>Cumulative</th><th scope="col" className={styles.num}>Drawdown ₹</th></tr></thead>
      <tbody>{days.map(d => <tr key={d.date}><td data-label="Date">{dayOf(d.date)}</td><td data-label="Net" className={styles.num} data-tone={tone(d.net)}>{d.missing || exactMoney(d.net, {sign: true})}</td>
        <td data-label="Cumulative" className={styles.num} data-tone={tone(d.cumulative)}>{exactMoney(d.cumulative, {sign: true})}</td><td data-label="Drawdown ₹" className={styles.num}>{exactMoney(d.drawdown, {sign: true})}</td></tr>)}</tbody>
    </table></div></details> : null}
  </div>;
}
