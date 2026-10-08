'use client';
// T-395: mounts the current dashboard (default) or Dashboard v2 (?dash=v2, or the remembered choice). With no query the
// remembered choice is read after mount, so nothing renders (and nothing polls) until the choice is known.
import {useEffect, useState} from 'react';
import SignalHeatmapDashboard from '@/components/SignalHeatmapDashboard';
import DashboardV2 from './DashboardV2';
import {pickDashMode, queryChoice} from './switch';

export default function DashSwitch({query, config}) {
  const fromQuery = queryChoice(query);
  const [mode, setMode] = useState(fromQuery);
  useEffect(() => { setMode(pickDashMode(query)); }, [query]);
  if (!mode) return null;
  if (mode === 'v2') return <DashboardV2 config={config} />;
  return (
    <>
      <p style={{margin: '6px 16px 0', fontSize: 12}}>
        <a href="?dash=v2" style={{color: 'var(--accent, #c6f277)', textDecoration: 'underline'}} title="Try the T-395 dashboard layout; ?dash=v1 returns here (remembered in this browser)">Try the new dashboard layout</a>
      </p>
      <SignalHeatmapDashboard />
    </>
  );
}
