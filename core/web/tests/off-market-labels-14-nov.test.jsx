// Review 14 Nov (a Saturday): labels that said "today" or "late" off-market. Holdings' day-change tile is named with the
// last session's day; the Dashboard's Next event tile and its Events card read one next-listed event; System's service
// cards say when the market last updated them (never "late" against the in-session budget), the Ready verdict names a
// check before the next session, and the jobs tile names a failed job. SIMULATED bodies, fixed clocks; behaviour only.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {marketSession} from '../lib/trading-window.js';
import {configContext} from './support/config-context.js';
import {holdingsKpis, kiteFigures} from '../components/portfolio/holdings-template.jsx';
import {eventsView, nextEvent} from '../components/dashboard/model.js';
import {dashboardKpis} from '../components/dashboard/template.js';
import {EventsBody} from '../components/dashboard/parts.jsx';
import {mapSystemCard} from '../components/system/board-model';
import {serviceCards} from '../components/system/system-screens.js';
import {healthKpis, healthSummary, jobsFigure} from '../components/system/health-summary.js';
import {servedReadiness} from './support/served-readiness.js';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';

const {schedule, calendar} = configContext();
const config = {schedule, calendar};
const ist = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const ROWS = [{symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25}];
const clone = x => JSON.parse(JSON.stringify(x));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('Holdings: the day-change tile off-market', () => {
  it('the served schedule names the session the prices are from (Saturday: Friday; after the close: today)', () => {
    expect(marketSession(config, ist('2026-10-10', '11:00')).lastSession).toBe('2026-10-09');
    expect(marketSession(config, ist('2026-10-08', '18:00')).lastSession).toBe('2026-10-08');
    expect(marketSession(config, ist('2026-10-08', '11:00')).lastSession).toBeUndefined();
  });
  it('says "Last session · <day>" when the market is closed, "Today" in session; the value is unchanged', () => {
    const kite = kiteFigures(ROWS);
    const closed = holdingsKpis({kite, kiteAt: '2026-10-10T11:00:00+05:30', showRupees: true, closed: true, lastSession: '2026-10-09'})
      .find(t => t.id === 'today');
    const open = holdingsKpis({kite, kiteAt: '2026-10-09T11:00:00+05:30', showRupees: true, closed: false}).find(t => t.id === 'today');
    expect(closed.label).toBe('Last session · Fri 9 Oct');
    expect(open.label).toBe('Today');
    expect(closed.value).toBe(open.value);
    expect(closed.change).toBe(open.change);
  });
});

describe('Dashboard: one next listed event for the tile and the Events card', () => {
  const plan = {calendar: {events_today: [], events_next: {session: '2026-11-16', items: [],
    reason: 'no scheduled event that session; next: NIFTY weekly options expiry Tue 17 Nov (Kite instrument list)'},
  next_listed: {date: '2026-11-17', kind: 'EXPIRY', label: 'NIFTY weekly options expiry', symbols: [], source: 'Kite instrument list'}}};
  it('a weekend with nothing on Monday: the tile names Tuesday\'s expiry, never "None listed"', () => {
    const events = eventsView(plan, '', {id: 'WEEKEND'}, '2026-11-16');
    expect(nextEvent(events)).toMatchObject({when: 'Tue 17 Nov', text: 'NIFTY weekly options expiry'});
    const kpi = dashboardKpis({events, planLoading: false, sectors: [], news: {}}).find(k => k.id === 'event');
    expect(kpi).toMatchObject({value: 'NIFTY weekly options expiry', change: 'Tue 17 Nov'});
    expect(text(renderToStaticMarkup(<EventsBody events={events} />))).toContain('Next listed · Tue 17 Nov NIFTY weekly options expiry');
  });
  it('an event in the shown groups stays the first one, with no extra row', () => {
    const today = eventsView({calendar: {...plan.calendar, events_today: [{kind: 'RBI', label: 'RBI policy', symbols: []}], events_next: null}}, '', {id: 'SESSION'});
    expect(nextEvent(today)).toMatchObject({when: 'Today', text: 'RBI policy'});
    expect(renderToStaticMarkup(<EventsBody events={today} />)).not.toContain('dash-next-listed');
  });
});

describe('System: service cards, the Ready verdict and the jobs tile off-market', () => {
  const card = {id: 'ideas', label: 'Ideas', service: 'ideas', health: 'OK', degrading: false, degrading_reasons: [], sparkline: [],
    freshness: {age_seconds: 18 * 3600, budget_seconds: 300, over_budget: false, market_trading: false}};
  it('a weekend data age is the last market update with its day, never late', () => {
    const f = mapSystemCard(card, '2026-11-14T10:00:00+05:30').freshness;
    expect(f).toMatchObject({state: 'OFF', detail: 'Last market update Fri 13 Nov · market closed', closed: true});
    const svc = serviceCards({computed_at: '2026-11-14T10:00:00+05:30', cards: [card]})[0];
    expect(svc.late).toBe(false);
    expect(svc.line).toContain('Last market update Fri 13 Nov · market closed');
    // in session the budget still applies
    expect(mapSystemCard({...card, freshness: {...card.freshness, market_trading: true}}).freshness.state).toBe('STALE');
  });
  const board = (marketOpen) => {
    const b = clone(BOARD_LIVE);
    b.header.overall = 'OK';
    b.header.market_open = marketOpen;
    b.header.readiness = servedReadiness({market: {level: 'watch', words: 'Market data stream not ready', glance: 'Not ready'}});
    return b;
  };
  it('Ready stays the verdict (spec row S5: the staged readiness); a stage to watch is counted, never a second verdict', () => {
    const stages = {overall: {ready: true, blocked_by: null, level: 'info'},
      stages: [{id: 'DATA_READY', title: 'Market data stream', ok: false, level: 'watch'}]};
    for (const open of [false, true]) {
      // T-3961: the Trading readiness 'Market data' item to watch makes it 'Ready, with care' naming it (one verdict)
      const k = healthKpis(healthSummary({board: board(open)}), true, {body: stages}).find(x => x.id === 'ready');
      // T-3961 (REOPENED 19 Nov 2026): the stage to watch is a second reason of the same one verdict (named in the popup)
      expect(k).toMatchObject({value: 'Ready, with care', change: 'Market data'});
      expect(k.help).toContain('Market data stream');
      // with every item fine the stage to watch alone makes it 'with care' (old: 'Ready', '1 to watch' beside a plain 'Yes')
      expect(healthKpis({items: [], board: {header: {readiness: servedReadiness()}}}, true, {body: stages}).find(x => x.id === 'ready'))
        .toMatchObject({value: 'Ready, with care', change: 'Market data stream'});
    }
  });
  it('the jobs tile names a failed job with succeeded / failed / done', () => {
    const jobs = [...Array.from({length: 50}, (_, i) => ({job: `job_${i}`, status: 'SUCCESS'})), {job: 'warm_option_history', status: 'FAILED'}];
    const fig = jobsFigure({chain: {session: '2026-11-13', done: true, counts: {ok: 50, failed: 1, waiting: 0, not_run: 0}, jobs}});
    expect(fig).toMatchObject({value: '1 failed', change: 'warm_option_history'});
    expect(fig.help).toBe('50 succeeded · 1 failed (warm_option_history) · 51 of 51 done · Fri 13 Nov');
  });
});
