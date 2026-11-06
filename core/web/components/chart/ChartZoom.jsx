'use client';
// Owner 6 Nov ("zoom in and out"): the chart's zoom on the chart itself, one set per chart (a pair shares one window).
// Ctrl + scroll, a click then scroll, a pinch and a drag do the same; Fit is back to the opening view.
import styles from './LiveChart.module.css';

export function ChartZoom({ onZoom }) {
  return (
    <div className={styles.zoomBar} role="group" aria-label="Chart zoom" data-testid="live-chart-zoom">
      <button type="button" className={styles.zoomBtn} aria-label="Zoom in" title="Zoom in" data-testid="live-chart-zoom-in" onClick={() => onZoom('in')}>+</button>
      <button type="button" className={styles.zoomBtn} aria-label="Zoom out" title="Zoom out" data-testid="live-chart-zoom-out" onClick={() => onZoom('out')}>−</button>
      <button type="button" className={styles.zoomBtn} aria-label="Back to the default view" title="Back to the default view" data-testid="live-chart-zoom-fit" onClick={() => onZoom('fit')}>Fit</button>
    </div>
  );
}
