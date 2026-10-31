import s from './MarketInsight.module.css';
import { isNum } from './lib/format';
import EmptyState from '@/components/ui/EmptyState';

// Small SVG line chart with an optional right axis and a hover index shared between panels (the original price-vs-OI
// and smart-OI views synchronised their crosshair across panes). Missing values break the line; nothing is filled in.
export default function MultiLine({ times, series, hover, onHover, height = 170, label, fmtLeft = v => v.toFixed(1), fmtRight = v => v.toFixed(2) }) {
  const n = (times || []).length;
  if (!n) return <EmptyState state="waiting" what={label ? `points for ${label}` : 'chart points'} />;
  const W = 520, H = height, L = 48, R = 48, T = 10, B = 22, cw = W - L - R, ch = H - T - B;
  const bounds = axis => {
    const vals = series.filter(x => (x.axis || 'left') === axis).flatMap(x => x.values).filter(isNum);
    if (!vals.length) return null;
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (lo === hi) { lo -= 1; hi += 1; }
    return [lo, hi];
  };
  const bl = bounds('left'), br = bounds('right');
  const fx = i => L + (n === 1 ? cw / 2 : (i / (n - 1)) * cw);
  const fy = (v, b) => T + ch - ((v - b[0]) / (b[1] - b[0])) * ch;
  const path = (vals, b) => {
    let d = '';
    vals.forEach((v, i) => { if (isNum(v)) d += `${d && isNum(vals[i - 1]) ? 'L' : 'M'} ${fx(i).toFixed(1)} ${fy(v, b).toFixed(1)} `; });
    return d.trim();
  };
  const ticks = [0, Math.floor((n - 1) / 2), n - 1].filter((v, i, a) => a.indexOf(v) === i);
  const move = e => {
    if (!onHover) return;
    const rect = e.currentTarget.getBoundingClientRect();
    onHover(Math.round(Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * (n - 1)));
  };
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={s.chart} role="img" aria-label={label}>
      {bl && [0, 0.5, 1].map(f => <text key={`l${f}`} x={L - 4} y={T + f * ch + 3} fontSize="9" textAnchor="end" fill="var(--muted)">{fmtLeft(bl[1] - f * (bl[1] - bl[0]))}</text>)}
      {br && [0, 0.5, 1].map(f => <text key={`r${f}`} x={W - R + 4} y={T + f * ch + 3} fontSize="9" fill="var(--hold-text)">{fmtRight(br[1] - f * (br[1] - br[0]))}</text>)}
      {[0, 0.5, 1].map(f => <line key={f} x1={L} x2={W - R} y1={T + f * ch} y2={T + f * ch} stroke="var(--border)" strokeDasharray="2,2" />)}
      {ticks.map(i => <text key={`t${i}`} x={fx(i)} y={H - 6} fontSize="9" textAnchor="middle" fill="var(--muted)">{times[i]}</text>)}
      {series.map(x => {
        const b = (x.axis || 'left') === 'right' ? br : bl;
        return b ? <path key={x.name} d={path(x.values, b)} fill="none" stroke={x.colour} strokeWidth="1.8" strokeDasharray={x.dashed ? '4,3' : undefined} /> : null;
      })}
      {isNum(hover) && hover >= 0 && hover < n && <line x1={fx(hover)} x2={fx(hover)} y1={T} y2={T + ch} stroke="var(--text)" strokeDasharray="2,2" opacity="0.6" />}
      <rect x={L} y={T} width={cw} height={ch} fill="transparent" onMouseMove={move} onMouseLeave={() => onHover && onHover(null)} />
    </svg>
  );
}
