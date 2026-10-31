// T-2128: the Dashboard reads /monitor?view=dashboard (decisions read_views.dashboard_view), not the 600-714 KB default
// body. Old code: DASHBOARD_MONITOR_PATH was the default body. The Dashboard's model gives the same answers on a full
// row and on the view's trimmed row (the fields the view keeps). SIMULATED payloads only.
import { describe, expect, it } from 'vitest';

import { DASHBOARD_MONITOR_PATH, DESK_MONITOR_PATH, MONITOR_PATH } from '../components/alerts-global/monitor-paths.js';
import { DATASETS } from '../hooks/query-core';
import { toApprove, yourDayView } from '../components/dashboard/model.js';
import { monitorSymbols as mySymbols } from '../lib/story-match.js';

const NOW = Date.parse('2026-10-29T05:00:00Z');
const fullItem = (n) => ({
  event_id: `e${n}`, symbol: 'RELIANCE', title: `IDEA ${n} (SIMULATED)`, segment: 'FNO', status: 'PENDING',
  message: 'SIMULATED '.repeat(50), backtest: { view: 'summary', summary: { n: 3 } }, approval: { state: 'REFUSED' },
  payload: { price: 10, detail: { stop: 8, targets: [11] }, contract: { display_name: `RELIANCE ${n} CE`, tradingsymbol: `RELIANCE26OCT${n}CE`, underlying: 'RELIANCE', lot_size: 500 } },
  liquidity: { verdict: 'OK', ask: 10.6, ltp: 10.5, bid: 10.4, as_of: '2026-10-29T04:59:50Z', limits: { max_spread_pct: 2 } },
  risk_gate: { verdict: 'PASS', checks: [{ name: 'premium_chase', status: 'PASS', limit: 5, reason: 'x' }, { name: 'last_entry_time', status: 'PASS', limit: '15:00' }] },
});
// the same row as decisions read_views._dashboard_queue_row keeps it
const viewItem = (n) => {
  const f = fullItem(n);
  return { event_id: f.event_id, symbol: f.symbol, title: f.title, segment: f.segment, payload: { price: 10, contract: { display_name: f.payload.contract.display_name, tradingsymbol: f.payload.contract.tradingsymbol, underlying: 'RELIANCE' } },
    liquidity: { ask: 10.6, ltp: 10.5, bid: 10.4, as_of: f.liquidity.as_of }, risk_gate: { checks: [{ name: 'premium_chase', status: 'PASS', limit: 5 }] } };
};
const day = { closed_today: { day: { day_net: -120, unrealised: 30, trades: 2, open_legs: 1 }, items: [{ net_today: 50 }] } };
const body = (item, active) => ({ as_of: '2026-10-29T05:00:00Z', counts: { queue: 6 }, ...day, active,
  queue: { items: [1, 2, 3, 4, 5, 6].map(item) } });

describe('the Dashboard reads its own monitor view', () => {
  it('its dataset is view=dashboard; the Desk and the shell keep their own views', () => {
    expect(DASHBOARD_MONITOR_PATH).toBe('/api/orchestrator/monitor?mode=live&view=dashboard');
    expect(DATASETS.monitorDashboard.path).toBe(DASHBOARD_MONITOR_PATH);
    expect(DESK_MONITOR_PATH).toBe('/api/orchestrator/monitor?mode=live&view=desk');
    expect(MONITOR_PATH).toBe('/api/orchestrator/monitor?mode=live&view=alerts');
  });

  it('To approve, My day and my symbols read the same on the trimmed view as on the full body', () => {
    const full = body(fullItem, [{ position_id: 'p1', underlying: 'TCS', tradingsymbol: 'TCS26OCT4000CE', ltp: 12, pnl: 5 }]);
    const view = body(viewItem, [{ position_id: 'p1', underlying: 'TCS', tradingsymbol: 'TCS26OCT4000CE' }]);
    expect(toApprove(view, NOW)).toEqual(toApprove(full, NOW));
    expect(toApprove(view, NOW).top[0].facts.live).toBe(10.6);
    expect(yourDayView(view)).toEqual(yourDayView(full));
    expect(mySymbols(view)).toEqual(mySymbols(full));
    expect(mySymbols(view)).toEqual(['TCS', 'RELIANCE']);
  });
});
