'use client';
// The Trades performance equity curve (T-1198: kept from the retired v1 Performance section; Performance uses it).

import { fmtDateTime, fmtRupees } from '@/lib/personal-trades';
import styles from './TradeParts.module.css';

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
