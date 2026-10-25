'use client';

// The chart workspace and renderer load on request. A symbol/trade query is an explicit chart deep link and opens at once.
import ChartPageLoader from '@/components/chart/ChartPageLoader';

export default function LiveChartPage() {
  return <ChartPageLoader />;
}
