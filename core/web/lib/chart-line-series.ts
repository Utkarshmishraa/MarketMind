import type {IChartApi, ISeriesApi, LineSeriesPartialOptions, LineWidth, SeriesDefinition} from 'lightweight-charts';

/** Build consistently hidden lightweight-charts line series across both chart layouts. */
export function createLineSeriesAdder(chart: IChartApi, lineSeries: SeriesDefinition<'Line'>) {
  return (color: string, width: LineWidth = 1, pane = 0, extra: LineSeriesPartialOptions = {}): ISeriesApi<'Line'> =>
    chart.addSeries(lineSeries, {
      color,
      lineWidth: width,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
      ...extra,
    }, pane);
}
