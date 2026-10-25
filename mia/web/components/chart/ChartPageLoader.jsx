'use client';
import {useEffect, useState} from 'react';
import dynamic from 'next/dynamic';

const ChartSwitch = dynamic(() => import('./ChartSwitch'), {
  ssr: false,
  loading: () => <div className="ui-state" role="status">Loading the live chart…</div>,
});

export default function ChartPageLoader() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    // Chart deep links already express a request to open a particular symbol or trade.
    if (window.location.search) setOpen(true);
  }, []);

  if (open) return <ChartSwitch />;
  return <main className="ui-page" data-testid="chart-lazy-page">
    <h1 className="ui-sr">Charts</h1>
    <section className="ui-card" aria-label="Live chart">
      <p>Load the live chart, candle history and indicator tools when you need them.</p>
      <button type="button" className="ui-btn" data-testid="live-chart-load" onClick={() => setOpen(true)}>Load live chart</button>
    </section>
  </main>;
}
