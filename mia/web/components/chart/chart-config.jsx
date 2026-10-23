'use client';
import {createContext, useContext} from 'react';

const ChartConfigContext = createContext(null);
export function ChartConfigProvider({config, children}) {
  return <ChartConfigContext.Provider value={config}>{children}</ChartConfigContext.Provider>;
}
export const useChartConfig = () => useContext(ChartConfigContext);
