// Perf probe 12 Nov 2026: the Dashboard's layout shift went from 0.043 to 0.69 after the pick lists became two-column
// tile grids (Ideas on the Desk widened from 1 to 2 columns the moment the plan answered, moving every card beside and
// under it). The cards drawn while the reads are pending must be the answered page's first cards, in the same order and
// with the same column spans, in every phase and grid width, list or no list; off-session the desk reserves its list's
// tiles while the plan is read. Structure only (ids, spans, reserved tiles), never pixels; fixed clock, mocked reads.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {configContext} from './support/config-context.js';

const {schedule, calendar, staleSeconds, rules} = configContext();
const config = {schedule, calendar, staleSeconds, rules};
const D = '2026-10-08';   // a Thursday trading day
const ist = (day, hms) => Date.parse(`${day}T${hms}+05:30`);
const item = (symbol, pct, sector) => ({symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct,
  quoteStatus: 'VALID', quoteTimestamp: `${D}T11:40:00+05:30`});
const universe = {name: 'NIFTY 50', status: 'OK', error: '', source: 'NSE', items: [item('BEL', 2.05, 'Capital Goods'), item('INFY', -1.12, 'IT')]};
const WAIT = {data: null, error: ''};
const PICK = (symbol, side) => ({symbol, close: 100, previous_close: 99, plain: {direction: side === 'PE' ? 'PE, bearish' : 'CE, bullish'},
  live: {state: 'WAITING', at: 'close', triggers: [{level: 101, side}]}});
const LIST = {state: 'UPCOMING', desk_visible: true, label: 'RESEARCH', heading: 'For Fri 9 Oct: 4 picks', target_session: '2026-10-09',
  picks: [PICK('INFY', 'CE'), PICK('PNB', 'PE'), PICK('TCS', 'CE'), PICK('SBIN', 'PE')]};
const PLAN = {as_of: `${D}T09:00:00+05:30`, calendar: {events_today: []}};
const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
const noop = () => {};
const set = {selected: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const viewAt = (now, extra) => ({...buildView({config, now, insight: WAIT, universe, catalogue: {rows: []},
  monitor: {data: {events: []}, error: ''}, plan: WAIT, news: {data: null, error: ''}, ui, ...extra}), sectorOf: () => ''});
const shape = cards => cards.map(c => `${c.id}:${c.w ?? 1}`);

describe('Dashboard CLS: the pending cards are the answered page\'s first cards, same order and spans', () => {
  for (const [label, hms] of [['pre-open', '09:05:00'], ['session', '11:42:07'], ['closed', '18:00:00']]) {
    for (const cols of [null, 1, 3, 4]) {
      for (const [what, plan] of [['with the next list', {...PLAN, tomorrow_watchlist: LIST}], ['no list', PLAN]]) {
        it(`${label}, ${cols ?? 'unmeasured'} columns, ${what}`, () => {
          const now = ist(D, hms);
          const pendingView = viewAt(now, {monitor: WAIT});
          expect(pendingView.cardsPending).toBe(true);
          const pending = dashboardCards({view: pendingView, ui, set, universe, cols, now, pending: true});
          const done = dashboardCards({view: viewAt(now, {plan: {data: plan, error: ''}}), ui, set, universe, cols, now});
          expect(shape(done).slice(0, pending.length)).toEqual(shape(pending));
          expect(pending.find(c => c.id === 'desk').w).toBe(2);   // a list card from the first frame
        });
      }
    }
  }

  it('off-session the desk reserves four list tiles while the plan is read; in session it reserves none', () => {
    const desk = hms => renderToStaticMarkup(<>{dashboardCards({view: viewAt(ist(D, hms), {}), ui, set, universe, pending: true})
      .find(c => c.id === 'desk').body}</>);
    expect(desk('09:05:00').match(/data-testid="pick-placeholder"/g)).toHaveLength(4);
    expect(desk('18:00:00').match(/data-testid="pick-placeholder"/g)).toHaveLength(4);
    expect(desk('11:42:07')).not.toContain('pick-placeholder');
    // answered with its list, the reserved tiles are replaced by the picks, one tile each
    const listed = renderToStaticMarkup(<>{dashboardCards({view: viewAt(ist(D, '09:05:00'), {plan: {data: {...PLAN, tomorrow_watchlist: LIST}, error: ''}}),
      ui, set, universe}).find(c => c.id === 'desk').body}</>);
    expect(listed).not.toContain('pick-placeholder');
    expect(listed.match(/data-testid="desk-next-pick"/g)).toHaveLength(4);
  });
});
