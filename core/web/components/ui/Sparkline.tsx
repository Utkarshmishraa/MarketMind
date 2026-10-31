import styles from './ui.module.css';

// T-1212: a small SVG trend line. Points are given in order; null is a gap (no data), never drawn as zero.
// Fewer than two numbers draws a dashed baseline labelled "no trend data", never a fake flat line.
export interface SparklineProps {
  points: ReadonlyArray<number | null>;
  /** Accessible name, e.g. "p95 latency, last 24 h". */
  label: string;
  width?: number;
  height?: number;
}

export default function Sparkline({points, label, width = 96, height = 24}: SparklineProps) {
  const values = (points || []).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  if (values.length < 2) {
    return (
      <svg className={styles.sparkline} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img"
        aria-label={`${label}: no trend data`} data-empty="true">
        <path d={`M1 ${height / 2}H${width - 1}`} stroke="currentColor" strokeDasharray="3 3" opacity="0.5" fill="none" />
      </svg>
    );
  }
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const step = points.length > 1 ? (width - 2) / (points.length - 1) : 0;
  let d = '', pen = false;
  points.forEach((v, i) => {
    if (typeof v !== 'number' || !Number.isFinite(v)) { pen = false; return; }
    const x = 1 + i * step, y = 1 + (height - 2) * (1 - (v - min) / span);
    d += `${pen ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    pen = true;
  });
  return (
    <svg className={styles.sparkline} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
