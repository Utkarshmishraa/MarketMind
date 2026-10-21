'use client';
// Supplies the server-read chart configuration to the single supported chart page.
import { createContext, useContext } from 'react';
import LiveChart from './LiveChart';

const ChartConfigContext = createContext(null);

/** Server-read session schedule, holiday calendar and quote_stale_seconds (app/chart/layout.jsx). */
export function ChartConfigProvider({ config, children }) {
  return <ChartConfigContext.Provider value={config}>{children}</ChartConfigContext.Provider>;
}

export default function ChartSwitch({ config }) {
  const fromContext = useContext(ChartConfigContext);
  return <LiveChart config={config ?? fromContext ?? {}} />;
}
