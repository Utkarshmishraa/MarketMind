// T-4139 (from T-3965, click audit of 17 Nov 2026): the key-figure popups of Research and System said 'Source: not
// stated' and 'As of: time not known'. Root cause: the page models built their tiles without a source or a read time,
// so the shared popup had nothing to show. Fails on the old code: Research tiles had no source and no time, the System
// Health and lane tiles no time. SIMULATED reads, fixed times, no clock.
import {describe, expect, it, vi} from 'vitest';
import {kpiBasisFacts} from '../lib/ui-core/fact-format';
import {healthKpis, healthSummary} from '../components/system/health-summary.js';
import {strategyKpis} from '../components/system/strategies-model';
import BODY from './fixtures/mvp028-strategy-status.json';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {kpiView} = await import('../components/ui/KpiStrip');
const {SUMMARY_SOURCES, summaryKpis} = await import('../components/backtesting/ResearchFamilies.jsx');

const NOW = Date.parse('2026-11-17T11:40:00+05:30');
const READ = Date.parse('2026-11-17T11:37:30+05:30');
/** What the popup shows for one tile: its Source and As of rows. */
const popup = (kpi, offMarket = false) => {
  const rows = kpiBasisFacts(kpi, kpiView(kpi, NOW, offMarket));
  const of = key => String(rows.find(r => r.key === key)?.value ?? '');
  return {source: of('source'), asOf: of('asof'), age: of('age')};
};
const stated = p => { expect(p.source).not.toMatch(/not stated/i); expect(p.source.length).toBeGreaterThan(8); expect(p.asOf).not.toMatch(/time not known/i); expect(p.asOf).toMatch(/\d{2}:\d{2}/); };

describe('T-4139 Research › Results key figures', () => {
  const query = (data, at = READ) => ({data, dataUpdatedAt: at, isPending: false});
  const mine = query({my_strategies: {strategies: [{enabled: true, grade: 'PROVEN'}, {enabled: false, grade: 'NO EDGE'}]}, switch_list: []});
  const research = query({research_rules: {state: 'OK', session: '2026-11-16', minutes: 87, rules: [], coverage: {lines_scored: 265, lines_registered: 5479}}});
  const families = query({run: {backtest: {finished_at: '2026-11-16T19:54:00+05:30'}}});

  it('every tile names its source and the time this page read it', () => {
    const tiles = summaryKpis({mine, research, families});
    expect(tiles.map(k => k.id)).toEqual(['live', 'edge', 'rules', 'lines', 'night', 'backtest']);
    for (const k of tiles) stated(popup(k));
    const by = Object.fromEntries(tiles.map(k => [k.id, k]));
    expect(by.rules.source).toBe(SUMMARY_SOURCES.rules);
    expect(popup(by.rules).asOf).toContain('11:37');
    expect([by.live.asOf, by.lines.asOf, by.backtest.asOf]).toEqual([READ, READ, READ]);
  });

  it('each figure carries the time of its own read; off-market it shows no closed-market age (a run result is not a market value)', () => {
    const later = READ + 90_000;
    const tiles = Object.fromEntries(summaryKpis({mine, research: query(research.data, later), families}).map(k => [k.id, k]));
    expect(tiles.lines.asOf).toBe(later);
    expect(tiles.live.asOf).toBe(READ);
    expect(kpiView(tiles.night, NOW, true).ageText).toBe('');
  });

  it('a read that has not answered yet claims no time', () => {
    const none = {data: undefined, dataUpdatedAt: 0, isPending: true};
    for (const k of summaryKpis({mine: none, research: none, families: none})) expect(k.asOf).toBeUndefined();
  });
});

describe('T-4139 System key figures', () => {
  const fine = (id, short) => ({id, short, title: short, level: 'info', urgency: 'info', state: 'Fine', word: 'Fine', text: `${short} is fine.`});
  const SUMMARY = {board: {computed_at: '2026-11-17T06:07:30+00:00'}, storageAt: '2026-11-17T00:30:00+00:00',
    items: [fine('kite', 'Kite login'), fine('services', 'Services'), fine('jobs', 'Jobs'), fine('backups', 'Backups')]};
  it('Health: Kite, Services and Tonight’s jobs carry the status board’s time, Backups the storage measure’s', () => {
    const tiles = Object.fromEntries(healthKpis(SUMMARY, true, null).map(k => [k.id, k]));
    for (const id of ['ready', 'kite', 'services', 'jobs', 'backups']) stated(popup(tiles[id]));
    expect(tiles.kite.asOf).toBe(SUMMARY.board.computed_at);
    expect(tiles.backups.asOf).toBe(SUMMARY.storageAt);
    expect(tiles.ready.asOf).toBe(SUMMARY.board.computed_at);   // no staged readiness read: the board's time, never none
    expect(new Set(['kite', 'services', 'jobs', 'backups'].map(id => tiles[id].source)).size).toBe(4);   // each names its own read
  });
  it('the health summary hands the storage measure’s time on', () => {
    expect(healthSummary({board: {computed_at: 'x'}, storage: {measured_at: '2026-11-17T00:30:00+00:00', backups: []}}).storageAt).toBe('2026-11-17T00:30:00+00:00');
    expect(healthSummary({board: null}).storageAt).toBeNull();
  });
  it('Settings: the lane’s tiles carry the time the service computed the read; a tile with no value claims none', () => {
    const tiles = strategyKpis(BODY);
    for (const k of tiles.filter(t => t.value !== null)) { stated(popup(k)); expect(k.asOf).toBe(BODY.computed_at); }
    const unread = strategyKpis({...BODY, regime: {status: 'failed', reason: 'lane log not read'}}).find(k => k.id === 'regime');
    expect([unread.value, unread.asOf]).toEqual([null, undefined]);
  });
});
