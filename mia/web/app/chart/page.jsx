'use client';

import dynamic from 'next/dynamic';
import styles from '@/components/chart/LiveChart.module.css';

const ChartSwitch = dynamic(() => import('@/components/chart/ChartSwitch'), {ssr: false,
  loading: () => <div className={styles.root} aria-busy="true" aria-label="Loading chart" />});

export default function LiveChartPage() {
  return <ChartSwitch />;
}
