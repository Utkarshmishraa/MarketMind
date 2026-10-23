'use client';

// The Charts page always shows the chart, so its code loads with the page (23 Oct: a dynamic import here saved nothing
// and delayed the history-failure banner; T-1412 keeps chart code off the pages that show none, e.g. the stock pop-up)
import ChartSwitch from '@/components/chart/ChartSwitch';

export default function LiveChartPage() {
  return <ChartSwitch />;
}
