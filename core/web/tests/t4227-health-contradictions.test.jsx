// T-4227 (live 19 Nov 2026, after the release): System › Health still contradicted itself. 'Ready to trade: every stage
// ready' stood beside the Overall tile 'Slow' and a Trading readiness card chip 'Watch' with nothing to watch; Daily
// reliability said '3 whole-app restarts' where the Services table said '4 restarts with the app' (the table counts the
// last 24 h, the card the day since midnight); 'Slow pages and APIs' named reads 'BANKNIFTY' / 'NIFTYFPI' and showed the
// single slow reads below smaller steady ones. SIMULATED bodies; behaviour only; each case fails on the old code.
import {describe, expect, it} from 'vitest';
import {healthAreas, healthKpis, healthSummary, healthVerdict} from '../components/system/health-summary';
import {safeVerdict} from '../components/system/safe-verdict';
import {readinessCards} from '../components/system/ReadinessCards';
import {serviceRow} from '../components/system/ServiceCards';
import {readName, slowView} from '../components/system/SlowPages';

const STAGES = {body: {as_of: '2026-11-19T10:00:00+00:00', overall: {ready: true, words: 'Every stage is ready.'},
  stages: [{id: 'services', title: 'Services started', ok: true, glance: 'up'}]}};
const fineItem = (id, title) => ({id, title, level: 'info', words: `${title} fine`, glance: 'OK'});
const board = overall => ({header: {overall, degrading: overall === 'DEGRADED' ? ['broker', 'web'] : [],
  readiness: {state: 'READY', count: 0, watch_count: 0, items: ['kite', 'ban', 'cal', 'data', 'market', 'cash'].map(id => fineItem(id, id))}},
  cards: [{id: 'broker', label: 'Broker', health: 'OK'}, {id: 'web', label: 'Web', health: 'OK'}], computed_at: '2026-11-19T10:00:00+00:00'});
const summaryOf = overall => healthSummary({board: board(overall), batch: null, storage: {backups: [{name: 'Local', level: 'ok'}]}});

describe('T-4227: Ready to trade does not say "every stage ready" while Overall is Slow', () => {
  it('a slow board is "Ready, with care", naming Overall; an OK board stays "Ready"', () => {
    const slow = summaryOf('DEGRADED');
    expect(healthVerdict(slow, STAGES.body).state).toBe('care');
    const tile = healthKpis(slow, true, STAGES).find(k => k.id === 'ready');
    expect(tile.value).toBe('Ready, with care');   // old: 'Ready' · 'every stage ready'
    expect(tile.change).toBe('Overall');
    expect(tile.help).toContain('Slow: Broker, Web');
    expect(safeVerdict(slow, STAGES.body).word).toBe('Yes, with care');
    expect(healthKpis(summaryOf('OK'), true, STAGES).find(k => k.id === 'ready')).toMatchObject({value: 'Ready', change: 'every stage ready'});
  });
  it('the Trading readiness card says Watch only when an item is to watch', () => {
    const summary = summaryOf('OK');
    const trading = readinessCards({summary, areas: healthAreas(summary), board: board('OK'), onBan: () => {}, stages: STAGES})
      .find(c => c.id === 'health-trading');
    expect(trading.urgency).toBe('info');   // old: always 'watch'
  });
});

describe('T-4227: the restart counts name their windows', () => {
  const svc = {id: 'svc-web', title: 'Web', health: 'OK', reasons: [], startingSince: null,
    stats: [{key: 'restarts', value: '0'}, {key: 'stack_restarts', value: '4'}]};
  it('4 restarts in 24 h with the app, 3 of them today (the Daily reliability card)', () => {
    const row = serviceRow(svc, {appToday: 3});
    expect(row.since).toBe('4 app restarts in 24 h');   // six words at most on a face
    expect(row.sinceTitle).toContain('3 of them today');
    expect(serviceRow(svc).since).toBe('4 app restarts in 24 h');
  });
  it('T-4304: more than two restarts in 24 h (own or with the app) is not a plain OK', () => {
    const often = {id: 'svc-ideas', title: 'Ideas', health: 'OK', reasons: [], startingSince: null, degrading: false,
      stats: [{key: 'restarts', value: '15'}, {key: 'stack_restarts', value: '0'}]};
    expect(serviceRow(often)).toMatchObject({state: 'OK · restarting often', tone: 'act'});
    expect(serviceRow({...often, stats: [{key: 'restarts', value: '0'}, {key: 'stack_restarts', value: '9'}]}).state).toBe('OK · restarting often');
    expect(serviceRow({...often, stats: [{key: 'restarts', value: '2'}, {key: 'stack_restarts', value: '1'}]})).toMatchObject({state: 'OK', tone: 'ok'});
  });
});

describe('T-4227: Slow pages and APIs', () => {
  it('an index in a read is named as the page names it, not its raw id', () => {
    expect(readName({id: '/api/market-data/signals/decision/BANKNIFTY'})).toBe('Market data · signals decision Bank NIFTY');
    expect(readName({id: '/api/market-data/signals/decision/NIFTYFPI'})).not.toMatch(/NIFTYFPI/);
    expect(readName({id: '/api/market-data/signals/decision/NIFTYFPI'})).toMatch(/FPI/);
  });
  it('the rows read slowest first even when the slowest are single reads', () => {
    const read = (id, p50, p95, n) => ({kind: 'read', id, label: id, ms: p95, p95_ms: p95, budget_ms: 500, over_recent: false,
      recent: {n: 0}, day: {n, p50_ms: p50, p95_ms: p95}, text: `${id} read takes ${p95} ms`});
    const view = slowView({enabled: true, incidents: 0, items: [read('/api/trades/personal/closed', 900, 2400, 40),
      read('/api/market-data/signals/decision/NIFTY', 90, 8400, 10), read('/api/ideas/mood/stocks', 270, 3900, 17)]});
    const ms = view.rows.map(r => r.time);
    expect(ms).toEqual(['8.4 s once', '3.9 s once', '2.4 s']);   // old: 2.4 s first (steady reads before single ones)
  });
});
