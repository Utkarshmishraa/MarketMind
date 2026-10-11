'use client';

import ChartSwitch from '@/components/chart-v2/ChartSwitch';
import LiveChartV1 from '@/components/chart/LiveChartV1';

export default function LiveChartPage({ searchParams }) {
  return <ChartSwitch query={searchParams?.chart ?? null} renderV1={() => <LiveChartV1 />} />;
}