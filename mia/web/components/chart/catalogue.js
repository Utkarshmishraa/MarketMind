// T-398 (user 8 Oct 2026): the chart keeps today's EMA set (9/20/50/200) and adds Supertrend (7,3). The shared
// Base history catalogue remains separate from the live chart overlays and includes no unsupported Supertrend history data.
import { INDICATORS } from '@/lib/chart-history';
import { chartColor } from '@/lib/chart-palette';

const SUPERTREND_ROW = { id: 'supertrend', label: 'Supertrend 7,3', kind: 'overlay', tone: 'up', on: false };
const at = INDICATORS.findIndex(i => i.id === 'vwap');
export const CHART_INDICATORS = [...INDICATORS.slice(0, at), SUPERTREND_ROW, ...INDICATORS.slice(at)];
export const CHART_INDICATORS_DEFAULT = Object.fromEntries(CHART_INDICATORS.map(i => [i.id, i.on]));
// T-1486: the house up / down tones (blue / orange), not red / green (colour-blind delta E 7.4 in the dataviz review)
export const supertrendColor = dir => chartColor(dir === 1 ? 'up' : 'down');
