import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import TodayPlanStrip from '../components/desk/TodayPlanStrip.jsx';

const NOW = new Date('2026-10-29T11:00:00+05:30');
const PLAN = {
  source: 'Orchestrator inbox (INDEX_PLAN by event id)',
  as_of: '2026-10-29T10:55:00+05:30',
  bias: {value: 'TREND_UP', source: 'Orchestrator regime snapshot', as_of: '2026-10-29T10:50:00+05:30', stale: false},
  today: {
    status: 'PENDING', set_at: '2026-10-29T09:30:00+05:30', set_at_ist: '09:30', window_closes_ist: '15:40',
    levels: {bullish_above: 25210.5, bearish_below: 25080, upside: [25260], downside: [25030]},
    contracts: {CE: {label: 'NIFTY 13 OCT 25200 CE', lot_size: 75}},
    contract_reasons: {PE: 'no PE contract in today’s plan'},
  },
};

afterEach(() => vi.useRealTimers());

describe("T-2319 Desk Today's plan strip", () => {
  it('renders the shared plan words, NIFTY levels, watch list, and as-of time from the fixture', () => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    const html = renderToStaticMarkup(<TodayPlanStrip sessionPlan={PLAN} />).replaceAll('&#x27;', "'");
    expect(html).toContain('desk-today-plan');
    expect(html).toContain('Trend up');
    expect(html).toContain('Levels to watch · NIFTY');
    expect(html).toContain('25,210.5');
    expect(html).toContain('25,080');
    expect(html).toContain("Today's watch list");
    expect(html).toContain('NIFTY 13 OCT 25200 CE (lot 75)');
    expect(html).toContain('no PE contract in today’s plan');
    expect(html).toContain('as of 10:55 IST');
  });

  it('shows a plain unavailable reason if the plan read fails', () => {
    const html = renderToStaticMarkup(<TodayPlanStrip error="the pre-market plan could not be read" />);
    expect(html).toContain('Not available (the pre-market plan could not be read)');
  });
});
