// T-2103 (Codex probe 28 Oct: /charts moved 361 KB of JavaScript against a 230 KB budget): the ONE loader of the chart
// library. Every chart that draws candles (the Charts page's main chart, components/market-insight/CandlesChart.jsx for
// the paired pane, the Desk drawer and the quick view) loads lightweight-charts through here, after mount, never in a
// page's first bundle. `webpackExports` names the only parts of the library core draws with, so the build drops the
// rest (the yield-curve and options charts, area / bar / baseline series, the watermark plugins); a namespace import
// (`mod = await import('lightweight-charts')`) marked every export as used and shipped the whole library.
// A chart that needs another part of the library adds its name to CHART_LIBRARY_EXPORTS and to the import below.
export const CHART_LIBRARY_EXPORTS = Object.freeze([
  'createChart', 'createSeriesMarkers', 'CandlestickSeries', 'HistogramSeries', 'LineSeries',
]);

/** The chart library's parts core uses (a promise of {createChart, createSeriesMarkers, CandlestickSeries, ...}). */
export function loadChartLibrary() {
  return import(
    /* webpackExports: ["createChart", "createSeriesMarkers", "CandlestickSeries", "HistogramSeries", "LineSeries"] */
    'lightweight-charts'
  );
}
