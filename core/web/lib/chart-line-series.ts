// The shapes read here, written out: the chart library is imported in one place only (lib/chart-library.js;
// tests/t2103-chart-bundle.test.js), so even its types are not imported from it.
/** lightweight-charts LineWidth. */
export type LineWidth = 1 | 2 | 3 | 4;
/** The line-series options this helper sets; `extra` may add any other line option. */
export type LineOptions = {
  color?: string; lineWidth?: LineWidth; priceLineVisible?: boolean; lastValueVisible?: boolean;
  crosshairMarkerVisible?: boolean; [option: string]: unknown;
};
/** The part of a lightweight-charts chart this helper calls. */
export type SeriesHost<D, S> = {addSeries: (definition: D, options: LineOptions, pane?: number) => S};

/** Build consistently hidden lightweight-charts line series across both chart layouts. */
export function createLineSeriesAdder<D, S>(chart: SeriesHost<D, S>, lineSeries: D) {
  return (color: string, width: LineWidth = 1, pane = 0, extra: LineOptions = {}): S => chart.addSeries(lineSeries, {
    color,
    lineWidth: width,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: false,
    ...extra,
  }, pane);
}
