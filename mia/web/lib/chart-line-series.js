/** Build consistently hidden lightweight-charts line series across both chart layouts. */
export function createLineSeriesAdder(chart, lineSeries) {
  return (color, width = 1, pane = 0, extra = {}) => chart.addSeries(lineSeries, {
    color,
    lineWidth: width,
    priceLineVisible: false,
    lastValueVisible: false,
    crosshairMarkerVisible: false,
    ...extra,
  }, pane);
}
