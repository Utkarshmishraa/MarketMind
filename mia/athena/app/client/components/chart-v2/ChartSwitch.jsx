'use client';
// T-398: mounts the current Live chart (default) or Live chart v2 (?chart=v2, or the remembered choice). With no query
// the remembered choice is read after mount, so nothing renders (and nothing polls) until it is known.
import { createContext, useContext, useEffect, useState } from 'react';
import ChartV2 from './ChartV2';
import { pickChartMode, queryChoice } from './switch';

const ChartConfigContext = createContext(null);

/** Server-read session schedule, holiday calendar and quote_stale_seconds (app/chart/layout.jsx). */
export function ChartConfigProvider({ config, children }) {
  return <ChartConfigContext.Provider value={config}>{children}</ChartConfigContext.Provider>;
}

export default function ChartSwitch({ query, renderV1, config }) {
  const fromContext = useContext(ChartConfigContext);
  const [mode, setMode] = useState(queryChoice(query));
  useEffect(() => { setMode(pickChartMode(query)); }, [query]);
  if (!mode) return null;
  if (mode === 'v2') return <ChartV2 config={config ?? fromContext ?? {}} />;
  return (
    <>
      <p style={{ margin: '6px 16px 0', fontSize: 12 }}>
        <a href="?chart=v2" title="Try the T-398 Live chart layout; ?chart=v1 returns here (remembered in this browser)">Try the new Live chart layout</a>
      </p>
      {renderV1()}
    </>
  );
}
