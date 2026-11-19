// @vitest-environment node
// T-3809 (owner 17 Nov 2026, System page): "Slow pages and APIs" listed 51 rows: "Trades · personal strategy workbench"
// twice (the browser's read and the service's own answer of one route), and its worst rows were single reads (Ideas mood
// indices 6.2 s with a 38 ms median over 13 reads: with fewer than 20 reads the p95 is the slowest one). Fails on the old
// code: two rows for one route, a single slow read ranked as act now.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {isSingleSlowRead, mergeRoutes, slowCard, slowView} from '../components/system/SlowPages';

const read = (id, p50, p95, n, extra = {}) => ({kind: 'read', id, label: id, ms: p95, p95_ms: p95, budget_ms: 500,
  over_recent: false, recent: {n: 0}, day: {n, p50_ms: p50, p95_ms: p95}, text: `${id} read takes ${p95} ms`, ...extra});
const api = (route, p50, p95, n) => ({kind: 'api', id: `TRACKER ${route}`, route, label: 'Trades: Strategy workbench (server)',
  ms: p95, p95_ms: p95, budget_ms: 300, over_recent: false, recent: {n: 0}, day: {n, p50_ms: p50, p95_ms: p95}, text: 'server'});

describe('T-3809 slow pages and APIs', () => {
  it('lists one route once: the browser read with the service time', () => {
    const items = [read('/api/trades/personal/strategy-workbench', 376, 2956, 17),
      api('/api/trades/personal/strategy-workbench', 49, 2214, 96), read('/api/ideas/mood/indices', 38, 6161, 13)];
    const merged = mergeRoutes(items);
    expect(merged.map(i => i.kind)).toEqual(['read', 'read']);
    expect(merged[0].server.p95_ms).toBe(2214);
    const view = slowView({enabled: true, incidents: 0, items});
    expect(view.rows.map(r => r.name)).toEqual(['Ideas · mood indices', 'Trades · personal strategy workbench']);   // T-3963: slowest first
    expect(view.rows[1].text).toContain('the service itself answers in');
  });

  it('review S4: a merged row keeps the service side incident, and an incident makes the card urgent', () => {
    const items = [read('/api/trades/personal/strategy-workbench', 49, 900, 5),
      {...api('/api/trades/personal/strategy-workbench', 49, 2214, 96), incident: true}];
    const [row] = mergeRoutes(items);
    expect(row.incident).toBe(true);
    const card = slowCard({slow: {enabled: true, incidents: 1, items}});
    expect([card.urgent, card.watch]).toEqual([true, true]);
    expect(renderToStaticMarkup(card.chip)).toContain('incident');
  });

  it('says a single slow read as such (once beside its time), never act now', () => {
    const one = read('/api/ideas/mood/indices', 38, 6161, 13);
    const steady = read('/api/trades/personal/closed', 906, 1148, 3);
    expect([isSingleSlowRead(one), isSingleSlowRead(steady)]).toEqual([true, false]);
    const view = slowView({enabled: true, incidents: 0, items: [one, steady]});
    expect(view.rows.map(r => [r.name, r.single])).toEqual([['Ideas · mood indices', true], ['Trades · personal closed', false]]);   // T-4227: one order, slowest first
    expect(view.rows[0].text.startsWith('One slow read: usually 38 ms; the slowest of 13 took')).toBe(true);
    const onlySingles = slowCard({slow: {enabled: true, incidents: 0, items: [one]}});
    expect([onlySingles.urgent, onlySingles.watch]).toEqual([false, false]);
    expect(renderToStaticMarkup(onlySingles.chip)).toContain('single slow reads');
    expect(slowCard({slow: {enabled: true, incidents: 0, items: [one, steady]}}).urgent).toBe(true);
  });
});
