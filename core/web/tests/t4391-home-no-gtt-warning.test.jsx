import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {dashboardCards, NoGttHomeWarning, noGttPositionRows} from '../components/dashboard/Dashboard.jsx';

const view = {ownerKite: true, ideasPrivate: false, noGttRows: [], indexLoading: true, everyIndex: [],
  readFailures: {}, phase: {id: 'SESSION'}};

describe('Home warns when a confirmed Kite read finds no GTT exit', () => {
  it('flags the status Kite reads give when no exit trigger exists, never an unread or protected position', () => {
    const rows = [
      {name: 'NIFTY 26000 CE', file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}}},
      {name: 'OLD LEG', expired: true, file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}}},
      {name: 'BANKNIFTY 60000 PE', file: {gtt: {status: 'UNAVAILABLE', triggers: []}}},
      {name: 'SENSEX 85000 CE', file: {gtt: {status: 'AVAILABLE', triggers: [123]}}},
    ];
    expect(noGttPositionRows(rows).map(row => row.name)).toEqual(['NIFTY 26000 CE']);
    expect(noGttPositionRows([{file: {}}])).toHaveLength(0);
  });

  it('puts the act-now warning on Home and says MarketMind places no order', () => {
    const rows = [{name: 'NIFTY 26000 CE', symbol: 'NIFTY26', file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}}}];
    const card = dashboardCards({view: {...view, noGttRows: rows}, ui: {}, set: {}, universe: {items: []}})
      .find(item => item.id === 'no-gtt');
    expect(card).toMatchObject({urgency: 'act', title: 'Check your stop'});
    const html = renderToStaticMarkup(<NoGttHomeWarning rows={rows} />);
    expect(html).toContain('No GTT at Kite for 1 open position');
    expect(html).toContain('this app places no order');
    expect(html).toContain('Review open positions in Trades');
  });

  it('does not add an act-now card for other owners or when no position is flagged', () => {
    expect(dashboardCards({view: {...view, ownerKite: false, noGttRows: [{name: 'X'}]}, ui: {}, set: {}, universe: {items: []}})
      .some(item => item.id === 'no-gtt')).toBe(false);
    expect(dashboardCards({view: {...view, noGttRows: []}, ui: {}, set: {}, universe: {items: []}})
      .some(item => item.id === 'no-gtt')).toBe(false);
  });
});
