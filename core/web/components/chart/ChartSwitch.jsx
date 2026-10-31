'use client';
// Supplies the server-read chart configuration to the single supported chart page.
import {useChartConfig} from './chart-config';
import LiveChart from './LiveChart';

export default function ChartSwitch({ config }) {
  const fromContext = useChartConfig();
  return <LiveChart config={config ?? fromContext ?? {}} />;
}
