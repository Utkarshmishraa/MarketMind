// @vitest-environment node
// T-3144 (owner decision 6 Nov 2026): a My strategy row names its setup on the Desk and states the owner's plain line; a filter keeps
// only them; a viewer's stripped reads hold none of them. Fails on the old code: no such name, no filter, and a viewer read them.
// SIMULATED data, fixed clock; behaviour only, no pixels.
import {createRequire} from 'node:module';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {stripPrivate} from '../lib/owner-private.mjs';
import {dayLines, strategyLines} from '../components/backtesting/MyStrategyCards.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/orchestrator', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams()}));

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const LINE = 'My strategy, not proven: did not beat the luck test';
const NOW = Date.parse('2026-11-05T05:00:00Z');
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: new Date(NOW - 60000).toISOString(), symbol: 'SIMCO',
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id, contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [140]}},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'Type not proven yet', ...over});
const MINE = card('M1', {idea_lines: [LINE, 'Strategy: EMA 9/20 cross, 45 min breakout']});
const OTHER = card('O1');
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {}, monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [MINE, OTHER], blocked: [], hard_to_exit: []}}};

describe('My strategy on the Desk', () => {
  const desk = M.buildDesk(src, {now: NOW});
  const rows = desk.lanes.flatMap(l => l.rows);
  it('names the setup and keeps the plain line on its row only', () => {
    const mine = rows.find(r => r.ideaId === 'M1');
    expect(mine.myStrategy).toBe('EMA 9/20 cross, 45 min breakout');
    expect(mine.ideaLines[0]).toBe(LINE);
    expect(rows.find(r => r.ideaId === 'O1').myStrategy).toBeFalsy();
  });
  it('the filter keeps only those rows and counts them', () => {
    const only = M.myStrategyLanes(desk.lanes);
    expect(only.flatMap(l => l.rows).map(r => r.ideaId)).toEqual(['M1']);
    const lane = only.find(l => l.rows.length);
    expect(lane.total).toBe(1);
    expect(M.myStrategyCount(desk.lanes)).toBe(1);
  });
  it('is never in Ready - verified on a watch verdict', () => {
    expect(desk.lanes.find(l => l.id === 'decide').rows.map(r => r.ideaId)).not.toContain('M1');
  });
});

describe('a viewer', () => {
  it('gets no row of a My strategy from a stripped read', () => {
    const body = {alerts: [{event_id: 'a', my_strategy: 'X'}, {event_id: 'b'}],
      queue: {items: [{event_id: 'c', payload: {detail: {my_strategy: {name: 'X'}}}}, {event_id: 'd', payload: {detail: {}}}]},
      ideas: [{idea_id: 'e', family: 'MY_UP_EMA920_45'}, {idea_id: 'f', family: 'STAGED_BREAKOUT'}]};
    const out = stripPrivate(body);
    expect(out.alerts.map(a => a.event_id)).toEqual(['b']);
    expect(out.queue.items.map(a => a.event_id)).toEqual(['d']);
    expect(out.ideas.map(a => a.idea_id)).toEqual(['f']);
    expect(JSON.stringify(out)).not.toContain('MY_');
  });
});

describe('Backtest > My strategies', () => {
  const base = {average: 'EMA', fast: 9, slow: 20, timeframe_minutes: 45, direction: 'breakout', universe: 'stock', today: 2,
    backtest: {net_r: 0.306, trades: 233, win_pct: 52.6}, evidence: 'Did not beat the luck test.'};
  it('says plainly when there is no forward result yet and puts the research figure beside it', () => {
    const lines = strategyLines({...base, forward: null}).join(' ');
    expect(lines).toContain('no finished trade with a recorded quote yet');
    expect(lines).toContain('+0.306 R on 233 trades, 52.6 % wins');
    expect(lines).toContain('Did not beat the luck test.');
  });
  it('says the watchlist, its bias and what differs from the test', () => {
    const lines = strategyLines({...base, forward: null, watchlist: ['SBIN'], live_note: 'Without the expiry filter, not as tested'}).join(' ');
    expect(lines).toContain('on SBIN');
    expect(lines).toContain('selection bias');
    expect(lines).toContain('Without the expiry filter, not as tested.');
    expect(strategyLines({...base, forward: null, watchlist: []})[0]).toContain('fires nothing');
  });
  it('the day card has three sides and an honest first day', () => {
    expect(dayLines({session: null})[0]).toContain('First comparison');
    const side = {trades: 2, win_pct: 50, mean_net_r: 0.1, net_rupees_1_lot: 500, label: 'Paper'};
    const lines = dayLines({session: '2026-11-09', sides: {my_strategies: side, system: side, owner: {trades: 1, win_pct: 100, net_rupees: 700, label: 'Real fills'}},
      caught_only_by: {my_strategies: ['A'], system: [], owner: ['B']}, overlap: {my_and_system: [], my_and_owner: []}, strategies: [], owner_not_signalled: [{tradingsymbol: 'B'}]}).join(' ');
    expect(lines).toContain('Real fills');
    expect(lines).toContain('Only My strategies caught: A');
    expect(lines).toContain('You took and no setup signalled: B');
  });
  it('states the forward result in words, modelled fills apart', () => {
    const lines = strategyLines({...base, forward: {trades: 4, sessions: 2, wins: 2, win_pct: 50, mean_net_r: -0.1, net_rupees: -1200, unpriced: 3}}).join(' ');
    expect(lines).toContain('-0.100 R a trade on 4 trades over 2 sessions, 50 % wins');
    expect(lines).toContain('3 more with no recorded quote');
    expect(renderToStaticMarkup(<p>{lines}</p>)).toContain('after costs');
  });
  it('T-3233: states its grade with its record and the forward line, before the weight', () => {
    const lines = strategyLines({...base, forward: null, weight: 'Mostly the overnight rise', grade: 'SMALL EDGE',
      grade_label: 'Small edge: +0.09 % a night on 630, t 2.9', grade_forward: 'Going forward: 0 trades with a recorded quote; 30 are needed.'});
    const at = lines.indexOf('Small edge: +0.09 % a night on 630, t 2.9.');
    expect(at).toBeGreaterThan(0);
    expect(lines[at + 1]).toBe('Going forward: 0 trades with a recorded quote; 30 are needed.');
    expect(lines[at + 2]).toBe('Weight: Mostly the overnight rise.');
    expect(strategyLines({...base, forward: null}).join(' ')).not.toContain('edge');   // an ungraded row says no grade
  });
});
