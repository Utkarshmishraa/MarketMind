// T-398 (user 8 Oct 2026): the chart keeps today's EMA set (9/20/50/200) and adds Supertrend (7,3). The shared
// Base history catalogue remains separate from the live chart overlays and includes no unsupported Supertrend history data.
import { INDICATORS } from '@/lib/chart-history';

const SUPERTREND_ROW = { id: 'supertrend', label: 'Supertrend 7,3', kind: 'overlay', color: '#22c55e', on: false };
const at = INDICATORS.findIndex(i => i.id === 'vwap');
export const CHART_INDICATORS = [...INDICATORS.slice(0, at), SUPERTREND_ROW, ...INDICATORS.slice(at)];
export const CHART_INDICATORS_DEFAULT = Object.fromEntries(CHART_INDICATORS.map(i => [i.id, i.on]));
export const SUPERTREND_UP = '#22c55e';
export const SUPERTREND_DOWN = '#ef4444';
