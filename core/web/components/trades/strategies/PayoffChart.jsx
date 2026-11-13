'use client';
// T-3527 (owner 14 Nov 2026): a strategy's payoff at expiry, from the workbench read's `curve` points [{spot, pnl}]
// (EXACT arithmetic of the legs, strategy_math.curve). The same chart form as the Trades equity chart (EquityChart.jsx):
// one line, a dashed zero line, the profit side and the loss side lightly shaded, the breakevens and the price now
// marked with their words, a hover line with the value under the pointer, and the table in <details>. One series, so no
// legend: the title names it. Never a target or an instruction.
import {useId, useState} from 'react';
import styles from './Strategies.module.css';
import {exactMoney} from '@/lib/ui-core/money.js';

const W = 640, H = 200, P = 10;
const fmt = v => Number(v).toLocaleString('en-IN', {maximumFractionDigits: 2});

export default function PayoffChart({curve, breakevens = [], spot = null}) {
  const pts = Array.isArray(curve) ? curve.filter(p => Number.isFinite(p?.spot) && Number.isFinite(p?.pnl)) : [];
  const [hover, setHover] = useState(null);
  const uid = `payoff${useId().replace(/[^a-zA-Z0-9]/g, '')}`;   // one clip per chart: several charts share a page
  if (pts.length < 2) return <p className={styles.dim} data-testid="payoff-none">No payoff chart: the payoff at expiry is unknown.</p>;
  const x0 = pts[0].spot, x1 = pts[pts.length - 1].spot;
  const lo = Math.min(0, ...pts.map(p => p.pnl)), hi = Math.max(0, ...pts.map(p => p.pnl));
  const span = hi - lo || 1, xspan = x1 - x0 || 1;
  const x = s => P + ((s - x0) * (W - 2 * P)) / xspan;
  const y = v => P + ((hi - v) * (H - 2 * P)) / span;
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.spot).toFixed(1)},${y(p.pnl).toFixed(1)}`).join(' ');
  const area = `${line} L${x(x1).toFixed(1)},${y(0).toFixed(1)} L${x(x0).toFixed(1)},${y(0).toFixed(1)} Z`;
  const inRange = v => Number.isFinite(v) && v >= x0 && v <= x1;
  const onMove = e => {
    const box = e.currentTarget.getBoundingClientRect();
    const sx = x0 + ((((e.clientX - box.left) / (box.width || 1)) * W - P) / (W - 2 * P)) * xspan;
    let best = pts[0];
    for (const p of pts) if (Math.abs(p.spot - sx) < Math.abs(best.spot - sx)) best = p;
    setHover(best);
  };
  const best = pts.reduce((a, p) => (p.pnl > a.pnl ? p : a), pts[0]);
  const worst = pts.reduce((a, p) => (p.pnl < a.pnl ? p : a), pts[0]);
  return <figure className={styles.chart} data-testid="payoff-chart">
    <svg viewBox={`0 0 ${W} ${H}`} role="img" preserveAspectRatio="none" className={styles.chartSvg} onMouseMove={onMove}
      onMouseLeave={() => setHover(null)}
      aria-label={`Profit or loss at expiry from ${fmt(x0)} to ${fmt(x1)}: highest ${exactMoney(best.pnl, {sign: true})} at ${fmt(best.spot)}, lowest ${exactMoney(worst.pnl, {sign: true})} at ${fmt(worst.spot)}`}>
      <defs>
        <clipPath id={`${uid}a`}><rect x="0" y="0" width={W} height={y(0)} /></clipPath>
        <clipPath id={`${uid}b`}><rect x="0" y={y(0)} width={W} height={H - y(0)} /></clipPath>
      </defs>
      <path d={area} className={styles.gain} clipPath={`url(#${uid}a)`} />
      <path d={area} className={styles.loss} clipPath={`url(#${uid}b)`} />
      <line x1={P} x2={W - P} y1={y(0)} y2={y(0)} className={styles.zero} />
      {breakevens.filter(inRange).map(b => <line key={`be-${b}`} x1={x(b)} x2={x(b)} y1={P} y2={H - P} className={styles.mark} />)}
      {inRange(spot) ? <line x1={x(spot)} x2={x(spot)} y1={P} y2={H - P} className={styles.now} /> : null}
      <path d={line} className={styles.line} />
      {hover ? <g data-testid="payoff-hover"><line x1={x(hover.spot)} x2={x(hover.spot)} y1={P} y2={H - P} className={styles.cross} />
        <circle cx={x(hover.spot)} cy={y(hover.pnl)} r="4" className={styles.dot} /></g> : null}
    </svg>
    <figcaption className={styles.dim}>
      {hover ? <span data-testid="payoff-hover-words">At {fmt(hover.spot)} at expiry: {exactMoney(hover.pnl, {sign: true})}. </span> : null}
      Profit or loss at expiry by the underlying&apos;s price ({fmt(x0)} to {fmt(x1)}); shaded above the dashed line = profit, below = loss.
      {breakevens.filter(inRange).length ? ` Thin lines: breakeven ${breakevens.filter(inRange).map(fmt).join(', ')}.` : ''}
      {inRange(spot) ? ` Dotted line: the price now ${fmt(spot)}.` : ''}
    </figcaption>
    <details><summary className={styles.dim}>Table</summary>
      <div className={styles.scroll}><table className={styles.table}><thead><tr><th scope="col">Underlying at expiry</th>
        <th scope="col" className={styles.num}>Profit or loss</th></tr></thead>
        <tbody>{pts.filter((_, i) => i % 10 === 0 || i === pts.length - 1 || breakevens.includes(pts[i].spot)).map(p =>
          <tr key={p.spot}><td>{fmt(p.spot)}</td><td className={styles.num}>{exactMoney(p.pnl, {sign: true})}</td></tr>)}</tbody></table></div>
    </details>
  </figure>;
}
