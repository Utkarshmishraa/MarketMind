'use client';

import { DASH, fmtDateTime, fmtInt, fmtR, fmtRupees, isNum, toneOf } from '@/lib/personal-trades';
import styles from './PersonalTrades.module.css';

export const PERIODS = [['today', 'Today'], ['week', 'This week'], ['month', 'This month'], ['all', 'All']];

// Equity curve (realised net, exit order) with the drawdown below the running peak shaded. Table fallback in <details>.
export function EquityChart({ points }) {
  const pts = Array.isArray(points) ? points : [];
  if (pts.length < 2) return <p className={styles.empty}>Equity curve needs at least 2 closed trades with known P&amp;L (have {pts.length}).</p>;
  const W = 640, H = 180, P = 8;
  const eq = [0, ...pts.map(p => Number(p.equity))];
  const dd = [0, ...pts.map(p => Number(p.drawdown))];
  const lo = Math.min(0, ...eq, ...dd), hi = Math.max(0, ...eq);
  const span = hi - lo || 1;
  const x = i => P + (i * (W - 2 * P)) / (eq.length - 1);
  const y = v => P + ((hi - v) * (H - 2 * P)) / span;
  const line = eq.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  // drawdown band: between the running peak and equity
  const peak = eq.map((_, i) => Math.max(...eq.slice(0, i + 1)));
  const upper = peak.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const lower = eq.map((v, i) => [i, v]).reverse().map(([i, v]) => `L${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const last = pts[pts.length - 1];
  const worst = Math.min(...dd);
  return <figure className={styles.chart}>
    <svg viewBox={`0 0 ${W} ${H}`} role="img" preserveAspectRatio="none" className={styles.chartSvg}
      aria-label={`Realised net equity over ${pts.length} trades: ends ${fmtRupees(last.equity)}, deepest drawdown ${fmtRupees(worst)}`}>
      <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} className={styles.zero} />
      <path d={`${upper} ${lower} Z`} className={styles.ddBand} />
      <path d={line} className={styles.eqLine} />
      {eq.map((v, i) => (i ? <circle key={i} cx={x(i)} cy={y(v)} r="2.5" className={styles.eqDot}>
        <title>{`${fmtDateTime(pts[i - 1].at)} · equity ${fmtRupees(v)} · drawdown ${fmtRupees(dd[i])}`}</title></circle> : null))}
    </svg>
    <figcaption className={styles.source}>Realised net equity by trade (exit order), starting at ₹0; shaded = drawdown below the running peak. n={pts.length}</figcaption>
    <details><summary className={styles.source}>Table</summary>
      <table className={styles.table}><thead><tr><th scope="col">Exit</th><th scope="col" className={styles.num}>Equity</th><th scope="col" className={styles.num}>Drawdown</th></tr></thead>
        <tbody>{pts.map(p => <tr key={`${p.id}-${p.at}`}><td>{fmtDateTime(p.at)}</td><td className={styles.num}>{fmtRupees(p.equity)}</td><td className={styles.num}>{fmtRupees(p.drawdown)}</td></tr>)}</tbody></table>
    </details>
  </figure>;
}

// Calendar heatmap: one cell per day with recorded trades; colour = sign and size of net P&L, value + n as text.
export function PnlCalendar({ cells }) {
  const rows = Array.isArray(cells) ? cells : [];
  if (!rows.length) return <p className={styles.empty}>No closed trades recorded in this period.</p>;
  const max = Math.max(1, ...rows.map(c => Math.abs(Number(c.net_pnl) || 0)));
  const months = {};
  for (const c of rows) (months[c.date.slice(0, 7)] ||= []).push(c);
  return <div className={styles.calendars}>
    {Object.entries(months).map(([month, list]) => {
      const first = new Date(`${month}-01T00:00:00Z`);
      const lead = (first.getUTCDay() + 6) % 7;   // Monday first
      const days = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
      const byDay = Object.fromEntries(list.map(c => [Number(c.date.slice(8, 10)), c]));
      return <div key={month} className={styles.calendar} role="group" aria-label={`Net P&L by day, ${month}`}>
        <div className={styles.calTitle}>{first.toLocaleDateString('en-IN', { month: 'short', year: 'numeric', timeZone: 'UTC' })}</div>
        <div className={styles.calGrid}>
          {['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((d, i) => <span key={`h${i}`} className={styles.calHead}>{d}</span>)}
          {Array.from({ length: lead }, (_, i) => <span key={`b${i}`} />)}
          {Array.from({ length: days }, (_, i) => {
            const c = byDay[i + 1];
            if (!c) return <span key={i} className={styles.calCell} title="No trades recorded">{i + 1}</span>;
            const v = Number(c.net_pnl);
            const strength = isNum(c.net_pnl) ? 0.2 + (0.8 * Math.abs(v)) / max : 0;
            return <span key={i} className={styles.calCell} data-tone={toneOf(c.net_pnl)} style={{ '--s': strength.toFixed(2) }}
              title={`${c.date}: net ${fmtRupees(c.net_pnl)} · ${c.n_trades} trade${c.n_trades === 1 ? '' : 's'}${c.n_unknown ? ` (${c.n_unknown} unknown)` : ''}`}>
              {i + 1}<small>{isNum(c.net_pnl) ? fmtRupees(Math.round(v)).replace('.00', '') : DASH}</small></span>;
          })}
        </div>
      </div>;
    })}
  </div>;
}

// "What to fix": the top 3 measured behaviour findings by rupee impact, each with its rule, n and the trades behind it.
export function FixPanel({ fixes, findings }) {
  const top = Array.isArray(fixes) ? fixes : [];
  const all = Array.isArray(findings) ? findings : [];
  return <div className={styles.fixes}>
    {top.length ? <ol className={styles.fixList}>
      {top.map(f => <li key={f.id} data-testid="fix">
        <b>{f.title}</b> <span className={styles.source}>· {f.n_flagged} of {f.n_base} trades</span>
        <div>Rule: {f.rule}</div>
        <div>Avg net of these {fmtRupees(f.effect?.expectancy_flagged)} vs {fmtRupees(f.effect?.expectancy_rest)} for the rest (n={f.effect?.n_rest}) · impact <b data-tone="down">{fmtRupees(f.impact_inr)}</b></div>
        <details><summary>Show the {f.trades.length} trades</summary>
          <ul className={styles.fixTrades}>{f.trades.map(t => <li key={t.id}>{fmtDateTime(t.entry_at)} · {t.name} · {isNum(t.lots) ? `${fmtInt(t.lots)} lot${t.lots === 1 ? '' : 's'} · ` : ''}<span data-tone={toneOf(t.pnl)}>{fmtRupees(t.pnl)}</span>{isNum(t.r) ? ` · ${fmtR(t.r)}` : ''}</li>)}</ul>
        </details>
        <small className={styles.source}>{f.caption}</small>
      </li>)}
    </ol> : <p className={styles.empty}>Nothing to fix yet: no behaviour check has met its minimum sample with a negative impact.</p>}
    {all.length ? <details className={styles.allChecks}><summary className={styles.source}>All checks ({all.length})</summary>
      <ul>{all.map(f => <li key={f.id}><b>{f.title}</b>: {f.status === 'OK' ? `${f.n_flagged} flagged of ${f.n_base}`
        : f.status === 'LOW_SAMPLE' ? `not enough data (${f.have ?? 0} of ${f.need})` : `not measurable${f.reason ? `: ${f.reason}` : ''}`}
        <span className={styles.source}> · {f.rule}</span></li>)}</ul>
    </details> : null}
  </div>;
}

export default function Performance({ data, error, period, onPeriod }) {
  return <section className={styles.panel} aria-labelledby="pt-perf">
    <div className={styles.panelHead}>
      <h2 id="pt-perf" className={styles.panelTitle}>Performance</h2>
      <span className={styles.source}>your own closed trades · net of charges · descriptive only, no advice</span>
      <span className={styles.spacer} />
      <div className={styles.segmented} role="group" aria-label="Period">
        {PERIODS.map(([k, label]) => <button key={k} type="button" aria-pressed={period === k} onClick={() => onPeriod?.(k)}>{label}</button>)}
      </div>
    </div>
    {error ? <p className={styles.error} role="alert">{error}</p> : null}
    {!data && !error ? <p className={styles.empty}>Loading…</p> : null}
    {data ? <>
      <p className={styles.source} data-testid="coverage">
        {fmtInt(data.coverage?.trades)} closed trades · {fmtInt(data.coverage?.sessions)} sessions · {data.period?.from} to {data.period?.to}
        {data.coverage?.pnl_unknown ? ` · ${data.coverage.pnl_unknown} without net P&L` : ''}
        {data.coverage?.r_unknown ? ` · ${data.coverage.r_unknown} without a stop (R unknown)` : ''}
      </p>
      <div className={styles.perfGrid}>
        <div><h3 className={styles.subTitle}>Equity and drawdown</h3><EquityChart points={data.equity} /></div>
        <div><h3 className={styles.subTitle}>What to fix</h3><FixPanel fixes={data.fixes} findings={data.behaviour} /></div>
      </div>
      <h3 className={styles.subTitle}>Calendar (net P&amp;L by day)</h3>
      <PnlCalendar cells={data.calendar} />
      <p className={styles.source}>{(data.limitations || [])[0]}</p>
    </> : null}
  </section>;
}
