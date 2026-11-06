'use client';
// T-391 Performance view: tables by default (KPIs with n and interval, equity by day, trade-R buckets, rule adherence,
// what to fix, the trading calendar from market_calendar.json); each chart opens on request only (review must-fix 9).
// Descriptive statistics of your own past trades, no advice.
import {useEffect, useState} from 'react';
import {DASH, fmtInt, isNum, metricText} from '@/lib/personal-trades';
import {EquityChart, PERIODS} from './EquityChart';
import {equityByDay, fmtTradeR, monthsBetween, rBuckets, ruleAdherence, tradingMonth, unavailableText} from './model';
import AfterMount from '@/components/ui/AfterMount';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import DayVsMia from './DayVsMia';
import IdeaTypeResults from './IdeaTypeResults';
import LosingTypes from './LosingTypes';
import GaveBackRecord from './GaveBackRecord';
import styles from './PersonalTrades.module.css';
import {exactMoney, percentOf} from '@/lib/ui-core/money.js';
import {istDateTime} from '@/lib/ist-format';

const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');
const ci = m => (Array.isArray(m?.ci95) && m.ci95.length === 2 ? m.ci95 : null);

function Kpi({label, metric, fmt, extra}) {
  const t = metricText(metric, fmt);
  const range = ci(metric);
  return <div className={styles.kpi}>
    <span>{label}</span>
    <b className={styles.num}>{t.value}</b>
    <small>{t.note}{range ? ` · 95% ${fmt(range[0])} to ${fmt(range[1])}` : ''}{extra ? ` · ${extra}` : ''}</small>
  </div>;
}

/** Net P&L. The Tracker (trade_tracker/analytics.py overview) sends `value` only when EVERY closed trade has its charges;
 * otherwise value is null and the sum of the trades that do have them is `partial_value`, with `n` of them and
 * `n_missing_costs` without (live 23 Oct: "Net P&L —" beside a win rate and an equity curve). The page read only `value`,
 * so one trade without charges blanked the figure; now the partial sum is shown, labelled with its coverage. */
export function NetKpi({metric}) {
  if (isNum(metric?.value) || !isNum(metric?.partial_value)) return <Kpi label="Net P&L" metric={metric} fmt={v => exactMoney(v, {sign: true})} />;
  const missing = Number(metric.n_missing_costs) || 0, total = (Number(metric.n) || 0) + missing;
  return <div className={styles.kpi} data-testid="net-pnl-partial" title="Sum of the closed trades whose charges are known; the others are not counted">
    <span>Net P&amp;L</span>
    <b className={styles.num}>{exactMoney(metric.partial_value, {sign: true})}</b>
    <small>{fmtInt(metric.n)} of {fmtInt(total)} trades with charges · {fmtInt(missing)} without charges not counted</small>
  </div>;
}

function Buckets({buckets, open}) {
  const max = Math.max(1, ...buckets.rows.map(r => r.n));
  if (!open) return null;
  const W = 360, H = 120, bw = W / buckets.rows.length;
  return <svg viewBox={`0 0 ${W} ${H + 18}`} role="img" className={styles.chartSvg} data-testid="bucket-chart"
    aria-label={`Trade R distribution: ${buckets.rows.map(r => `${r.label} ${r.n}`).join(', ')}`}>
    {buckets.rows.map((r, i) => {
      const h = (r.n / max) * (H - 14);
      return <g key={r.key}><rect x={i * bw + 6} y={H - h} width={bw - 12} height={h} className={i === 0 ? styles.barWarn : styles.bar} />
        <text x={i * bw + bw / 2} y={H - h - 3} textAnchor="middle" className={styles.svgText}>{r.n}</text>
        <text x={i * bw + bw / 2} y={H + 13} textAnchor="middle" className={styles.svgText}>{r.label}</text></g>;
    })}
  </svg>;
}

// "What to fix" (analytics.py behaviour checks): rule, n and rupee impact; R values are labelled "trade R (gross)".
export function FixList({fixes, findings}) {
  const top = Array.isArray(fixes) ? fixes : [];
  const all = Array.isArray(findings) ? findings : [];
  return <div>
    {top.length ? <ol className={styles.fixList}>{top.map(f => <li key={f.id} data-testid="fix">
      <b>{f.title}</b> <span className={styles.dim}>· {f.n_flagged} of {f.n_base} trades</span>
      <div>Rule: {f.rule}</div>
      <div>Avg net of these {exactMoney(f.effect?.expectancy_flagged, {sign: true})} vs {exactMoney(f.effect?.expectancy_rest, {sign: true})} for the rest (n={f.effect?.n_rest}) · impact <b data-tone="down">{exactMoney(f.impact_inr, {sign: true})}</b></div>
      <details><summary>Show the {(f.trades || []).length} trades</summary>
        <ul>{(f.trades || []).map(t => <li key={t.id}>{(istDateTime(t.entry_at) || DASH)} · {t.name} · <span data-tone={tone(t.pnl)}>{exactMoney(t.pnl, {sign: true})}</span>{isNum(t.r) ? ` · ${fmtTradeR(t.r)} (gross)` : ''}</li>)}</ul>
      </details>
    </li>)}</ol> : <EmptyState title="Nothing to fix yet" reason="No behaviour check has enough closed trades with a cost to you yet. A finding shows here once a check has its minimum number of trades." />}
    {all.length ? <details><summary className={styles.dim}>All checks ({all.length})</summary>
      <ul>{all.map(f => <li key={f.id}><b>{f.title}</b>: {f.status === 'OK' ? `${f.n_flagged} flagged of ${f.n_base}` : f.status === 'LOW_SAMPLE' ? `not enough data (have ${f.have ?? 0} of ${f.need})` : `not measurable${f.reason ? `: ${f.reason}` : ''}`}<span className={styles.dim}> · {f.rule}</span></li>)}</ul>
    </details> : null}
  </div>;
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** T-3089: a booked day's tooltip: what the cell is made of, in plain words. */
function bookedTitle(c) {
  const parts = [`${c.date}: booked after charges ${exactMoney(c.net, {sign: true})}`,
    `gross ${exactMoney(c.gross, {sign: true})}`, `charges ${exactMoney(c.charges)}`, plural(c.sells, 'sell')];
  if (c.partSales) parts.push(`${plural(c.partSales, 'part-sale')} included (the rest still held)`);
  if (c.unpriced) parts.push(`${c.unpriced} unpriced, left out of the figure`);
  if (c.chargesUnknown) parts.push(`charges unknown on ${plural(c.chargesUnknown, 'leg')}, left out of the charges`);
  if (c.older) parts.push(`${c.older} from the older closed-trade record (no fills recorded for it)`);
  return parts.join(' · ');
}

function openTitle(open) {
  return `${plural(open.open_legs, 'open leg')} now ${isNum(open.gross) ? exactMoney(open.gross, {sign: true}) : '(price not known)'}: from each leg's buy price, not booked until sold`;
}

export function TradingCalendar({months, schedule, calendar}) {
  if (!schedule?.session_days) return <p className={styles.warn}>{unavailableText('the session schedule is not readable, so trading days and holidays cannot be marked')}</p>;
  return <div className={styles.calendars}>
    {calendar?.reason ? <p className={styles.warn} data-testid="calendar-reason">{calendar.reason}</p> : null}
    {months.map(month => {
      const weeks = tradingMonth(month, schedule, calendar?.days, calendar?.open_today);
      const label = new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-IN', {month: 'short', year: 'numeric', timeZone: 'UTC'});
      const total = (calendar?.months || []).find(m => m.month === month);
      return <table key={month} className={styles.cal} aria-label={`Booked P&L after charges by trading day, ${label}`} data-testid="calendar">
        <caption>{label}{total ? <small data-testid="calendar-month-total"> · booked after charges {exactMoney(total.net_pnl, {sign: true})}{total.n_unpriced ? ` · ${total.n_unpriced} unpriced` : ''}</small> : null}</caption>
        <thead><tr>{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => <th key={d} scope="col">{d}</th>)}</tr></thead>
        <tbody>{weeks.map((w, i) => <tr key={i}>{w.map((c, j) => {
          if (!c) return <td key={j} />;
          if (c.kind === 'weekend') return <td key={j} data-kind="weekend" title={`${c.date}: weekend`}>{c.day}{c.conflict ? <small>P&amp;L on a non-trading day: check the data</small> : null}</td>;
          if (c.kind === 'holiday') return <td key={j} data-kind="holiday" title={`${c.date}: NSE holiday (market_calendar.json)`}>{c.day}<small>HOLIDAY</small>{c.conflict ? <small>P&amp;L on a holiday: check the data</small> : null}</td>;
          const note = c.kind === 'special' ? ' (special session)' : c.kind === 'unverified' ? ' (day not verified by the session schedule)' : '';
          return <td key={j} data-kind={c.kind} data-tone={tone(c.net)} title={(c.recorded ? bookedTitle(c) : `${c.date}: no trades recorded (not a confirmed zero)`) + (c.open ? ` · ${openTitle(c.open)}` : '') + note}>
            {c.day}{c.kind === 'special' ? <small>SPECIAL</small> : null}<small>{c.recorded ? (isNum(c.net) ? exactMoney(Math.round(Number(c.net)), {sign: true}).replace('.00', '') : DASH) : ''}</small>
            {c.unpriced ? <small data-testid="calendar-unpriced">{c.unpriced} unpriced</small> : null}
            {c.older ? <small>older record</small> : null}
            {c.open ? <small data-testid="calendar-open">open {isNum(c.open.gross) ? exactMoney(Math.round(Number(c.open.gross)), {sign: true}).replace('.00', '') : DASH}</small> : null}</td>;
        })}</tr>)}</tbody>
      </table>;
    })}
    <p className={styles.dim}>Each day: booked after charges, every sell on its own day, part-sales included. Open legs show apart on today only. Trading days, weekends, NSE holidays and special sessions from the session schedule; an empty trading day is &quot;no trades recorded&quot;, not zero.</p>
  </div>;
}

const EQUITY_PREF = 'mia.pt.v2.equityChart';

export default function Performance({data, error, at = null, onRetry, period, onPeriod, trades = [], tradesRange, ctx = {}, schedule, initialCharts = {}, noCharts = false}) {
  // User, 8 Oct: the equity and drawdown chart is kept open on Performance (it was behind "Open chart"); closing it is
  // remembered on this browser only. The R-buckets chart stays on demand.
  const [charts, setCharts] = useState({equity: true, buckets: false, ...initialCharts});
  useEffect(() => {
    if ('equity' in initialCharts) return;
    try { if (window.localStorage.getItem(EQUITY_PREF) === 'closed') setCharts(c => ({...c, equity: false})); } catch { /* preference only */ }
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = key => setCharts(c => {
    const next = {...c, [key]: !c[key]};
    if (key === 'equity') { try { window.localStorage.setItem(EQUITY_PREF, next.equity ? 'open' : 'closed'); } catch { /* preference only */ } }
    return next;
  });
  const ov = data?.overview || {};
  const days = data ? equityByDay(data.equity, data.calendar) : [];
  const buckets = rBuckets(trades);
  const adherence = ruleAdherence(trades, ctx);
  const mdd = ov.max_drawdown;
  return <section className={`${styles.panel} ${styles.performance}`} aria-labelledby="pt2-perf" data-testid="performance">
    <div className={styles.panelHead}>
      <h2 id="pt2-perf">Performance</h2>
      <span className={styles.dim}>your own closed trades · descriptive only, no advice</span>
      <span className={styles.grow} />
      <div className={styles.seg} role="group" aria-label="Period">
        {PERIODS.map(([k, label]) => <button key={k} type="button" aria-pressed={period === k} onClick={() => onPeriod?.(k)}>{period === k ? '✓ ' : ''}{label}</button>)}
      </div>
    </div>
    {error ? <ErrorState what="your results for this period" message={data ? 'Showing the last results read.' : undefined} lastGood={data ? at : null}
      onRetry={onRetry} detail={error} /> : null}
    {!data && !error ? <p className={styles.empty}>Loading…</p> : null}
    {data ? <>
      <p className={styles.dim} data-testid="coverage">{fmtInt(data.coverage?.trades)} closed · {fmtInt(data.coverage?.sessions)} sessions · {data.period?.from} to {data.period?.to}
        {data.coverage?.pnl_unknown ? ` · ${data.coverage.pnl_unknown} without net` : ''}{data.coverage?.r_unknown ? ` · ${data.coverage.r_unknown} without a stop (trade R unknown)` : ''}</p>
      <div className={`${styles.performanceColumns} fit-grid`}>
        <div className={styles.performanceColumn}>
          <section className={styles.performanceCard} aria-label="Performance figures" data-content-card>
            <h3 className={styles.sub}>Results</h3>
            <div className={styles.kpis}>
        <NetKpi metric={ov.net_pnl} />
        <Kpi label="Win rate" metric={ov.win_rate} fmt={v => percentOf(v)} />
      </div>
      <details className={styles.performanceMore}>
        <summary>More results</summary>
        <div className={styles.kpis}>
        <Kpi label="Expectancy (₹, net)" metric={ov.expectancy} fmt={v => exactMoney(v, {sign: true})} />
        <Kpi label="Expectancy (trade R, gross)" metric={ov.expectancy_r} fmt={v => fmtTradeR(v)} />
        <Kpi label="Profit factor" metric={ov.profit_factor} fmt={v => Number(v).toFixed(2)} />
        <div className={styles.kpi}><span>Max drawdown</span><b className={styles.num}>{isNum(mdd?.value) ? exactMoney(mdd.value, {sign: true}) : DASH}</b>
          <small>n={mdd?.n ?? 0}</small></div>
        <div className={styles.kpi}><span>Charges</span><b className={styles.num}>{isNum(ov.charges?.value) ? exactMoney(ov.charges.value) : DASH}</b>
          <small>{isNum(ov.charges?.drag_pct_of_gross) ? `${ov.charges.drag_pct_of_gross}% of gross` : DASH} · n={ov.charges?.n ?? 0}</small></div>
        <div className={styles.kpi}><span>Longest losing streak</span><b className={styles.num}>{isNum(ov.streaks?.longest_loss) ? fmtInt(ov.streaks.longest_loss) : DASH}</b><small>n={ov.streaks?.n ?? 0}</small></div>
      </div>
      </details>
          </section>
          <IdeaTypeResults byIdeaType={data.by_idea_type} />
          <LosingTypes losingTypes={data.losing_types} />
          <GaveBackRecord record={ctx?.day?.gave_back_sessions} />
          <section className={styles.performanceCard} data-content-card><h3 className={styles.sub}>What to fix</h3>
            <p className={styles.dim}>{(data.fixes || []).length ? `${data.fixes.length} priorities from your closed trades` : 'No behaviour findings yet.'}</p>
            <details className={styles.performanceMore}><summary>Review checks and evidence</summary><FixList fixes={data.fixes} findings={data.behaviour} /></details>
          </section>
        </div>
        <div className={styles.performanceColumn}>
          <section className={styles.performanceCard} data-content-card><h3 className={styles.sub}>Equity and drawdown {noCharts ? null : <button type="button" className={styles.btn} aria-expanded={charts.equity} aria-label={`${charts.equity ? 'Close' : 'Open'} equity and drawdown chart`} onClick={() => toggle('equity')}>{charts.equity ? 'Close chart' : 'Open chart'}</button>}</h3>
          {charts.equity && !noCharts ? <EquityChart points={data.equity} /> : null}
          {days.length ? <details className={styles.performanceMore}><summary>Daily figures ({days.length})</summary><table className={styles.table} data-testid="equity-table">
            <thead><tr><th scope="col">Date</th><th scope="col" className={styles.r}>Net</th><th scope="col" className={styles.r}>Cumulative</th><th scope="col" className={styles.r}>Drawdown ₹</th></tr></thead>
            <tbody>{days.map(d => <tr key={d.date}><td>{d.date}</td><td className={styles.r} data-tone={tone(d.net)}>{exactMoney(d.net, {sign: true})}</td><td className={styles.r} data-tone={tone(d.cumulative)}>{exactMoney(d.cumulative, {sign: true})}</td>
              <td className={styles.r}>{exactMoney(d.drawdown, {sign: true})}</td></tr>)}</tbody>
          </table></details> : <EmptyState title="No closed trades with a known P&L in this period" reason="Each closed trade with its charges adds a day here. Pick a longer period to see older days." />}</section>
          <section className={styles.performanceCard} data-content-card><h3 className={styles.sub}>Rule adherence</h3>
            <p className={styles.dim}>{adherence.filter(a => a.n > 0).length} checks measured</p>
      <details className={styles.performanceMore}><summary>Review all checks</summary><table className={styles.table} data-testid="adherence">
        <thead><tr><th scope="col">Rule</th><th scope="col" className={styles.r}>Kept</th><th scope="col">Note</th></tr></thead>
        <tbody>{adherence.map(a => <tr key={a.id}><td>{a.label}</td><td className={styles.r}>{a.n ? `${a.kept}/${a.n}` : DASH}</td>
          <td>{a.unavailable ? `${a.unavailable} not measurable` : a.n < 20 ? `needs n ≥ 20 (have ${a.n})` : ''}</td></tr>)}</tbody>
      </table></details></section>
        </div>
        <div className={styles.performanceColumn}>
          <section className={styles.performanceCard} data-content-card><h3 className={styles.sub}>Trade R buckets (net) {noCharts ? null : <button type="button" className={styles.btn} aria-expanded={charts.buckets} aria-label={`${charts.buckets ? 'Close' : 'Open'} trade result buckets chart`} onClick={() => toggle('buckets')}>{charts.buckets ? 'Close chart' : 'Open chart'}</button>}</h3>
          <Buckets buckets={buckets} open={charts.buckets && !noCharts} />
          <p className={styles.dim}>{buckets.n} trades with known trade R · {buckets.unknown} without a stop</p>
          <details className={styles.performanceMore}><summary>Review bucket counts</summary><table className={styles.table} data-testid="bucket-table">
            <thead><tr><th scope="col">trade R (net)</th><th scope="col" className={styles.r}>Trades</th></tr></thead>
            <tbody>{buckets.rows.map(r => <tr key={r.key}><td>{r.label}</td><td className={styles.r}>{r.n}</td></tr>)}
              <tr><td>No stop (trade R unknown)</td><td className={styles.r}>{buckets.unknown}</td></tr></tbody>
          </table><p className={styles.dim}>Beyond −1 trade R = exits past the stop. Closed trades {tradesRange?.from || DASH} to {tradesRange?.to || DASH} (the list range).</p></details></section>
          <section className={styles.performanceCard} data-content-card><h3 className={styles.sub}>Calendar (booked after charges, by trading day)</h3>
            <p className={styles.dim}>{monthsBetween(data.period?.from, data.period?.to).length} months · empty days are not confirmed zeroes</p>
            <details className={styles.performanceMore}><summary>Review trading calendar</summary><TradingCalendar months={monthsBetween(data.period?.from, data.period?.to)} schedule={schedule} calendar={data.booked_calendar} /></details>
          </section>
        </div>
      </div>
      <p className={styles.dim}>{(data.limitations || [])[0]}</p>
    </> : null}
    <AfterMount placeholder={<section className={styles.performanceCard} data-testid="trades-day-review"><h3 className={styles.sub}>Your day vs the ideas</h3>
      <p className={styles.dim} role="status">Reading today’s review…</p></section>}><DayVsMia /></AfterMount>
  </section>;
}
