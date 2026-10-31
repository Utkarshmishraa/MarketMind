import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {EmptySessionContext} from '../components/ui/EmptyState';
import {EventsBody, SectorBars, MoversBody, IndexToday, HeatBody} from '../components/dashboard/parts';
const session = {mode: 'CLOSED', trading_day: false, as_of: '2026-10-31T11:00:00+05:30'};
const R = node => render(<EmptySessionContext.Provider value={session}>{node}</EmptySessionContext.Provider>);
describe('Dashboard empty cards', () => {
  it('explains empty calendar periods even when the calendar has no empty message', () => {
    const html=R(<EventsBody events={{groups:[{when:'Today',items:[],empty:''}]}} />);
    expect(html).toContain('data-testid="empty-state"');
    expect(html).toContain('No recorded events');
    expect(html).toContain('when the calendar records them');
    expect(html).toContain('Market closed');
  });
  it('uses the shared state for missing indices, sectors, movers and company lists', () => {
    for (const node of [<IndexToday row={null} />, <SectorBars sectors={[]} />, <MoversBody lists={{rising:[],falling:[]}} />, <HeatBody universe={{items:[],status:'DEGRADED'}} groups={[]} fresh={{}} />]) {
      expect(R(node)).toContain('data-testid="empty-state"');
    }
  });
  it('distinguishes an unreadable calendar from an empty calendar', () => {
    const html=R(<EventsBody events={{groups:[],detail:'Calendar read is unavailable'}} />);
    expect(html).toContain('data-state="unavailable"');
    expect(html).toContain('Calendar read is unavailable');
  });
});
