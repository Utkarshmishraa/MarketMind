import {describe, expect, it} from 'vitest';
import {AI_OFF_TEXT, healthChip, mapBoard, mapHeader, mapSystemCard} from '../components/ai/model';
import {mapFeed, formatPublishedAt} from '../components/ai/news/model';
import type {OpsBoard, OpsSystemCard} from '../hooks/useOpsBoard';
import {BOARD_AI_OFF, BOARD_AI_ON, NEWS_BODY} from './e2e/support/ops-board-fixture';
import {serviceCards} from '../components/system/system-screens';

// T-1217 / T-1219 / T-1223: the AI board and News mappers. SIMULATED fixtures only (tests/e2e/support/ops-board-fixture.ts).
const on = BOARD_AI_ON as unknown as OpsBoard;
const off = BOARD_AI_OFF as unknown as OpsBoard;

describe('AI board mapper (T-1217)', () => {
  it('one card per system in the server order, the AI card included', () => {
    expect(mapBoard(on).cards.map((c) => c.id)).toEqual(['ideas', 'collector', 'market-data', 'broker', 'trades', 'jobs', 'ai', 'web']);
  });

  it('passes DEGRADING and its reason through from the server, never deciding it', () => {
    const view = mapBoard(on);
    const market = view.cards.find((c) => c.id === 'market-data')!;
    expect(market).toMatchObject({degrading: true, health: 'WARN', reasons: ['slow: p95 0.92 s vs usual 0.31 s (over 1.5x the 7-day same-hour baseline)']});
    expect(market.freshness).toEqual({state: 'STALE', detail: 'data 1 min old (budget 1 min)', age: '1 min'});
    // a slow p95 the server did NOT flag stays un-flagged
    expect(view.cards.find((c) => c.id === 'broker')!.degrading).toBe(false);
    expect(view.header.degrading).toEqual(['Market data']);
  });

  it('an over-age figure cannot say LIVE even when the cached over_budget flag is false', () => {
    const card = {...on.cards[0], freshness: {age_seconds: 57600, budget_seconds: 300, over_budget: false, market_trading: true}};
    expect(mapSystemCard(card as OpsSystemCard).freshness).toEqual({state: 'STALE', detail: 'data 16 h old (budget 5 min)', age: '16 h'});
  });

  it('formats the figures (ms / s, %, MB / GB, restarts) and shows missing ones as unavailable', () => {
    const server = mapBoard(on).cards.find((c) => c.id === 'broker')!;
    const byKey = Object.fromEntries(server.stats.map((s) => [s.key, s.value]));
    expect(byKey).toMatchObject({p50: '42 ms', p95: '1.5 s', '5xx': '0.00%', throughput: '12.5', cpu: '3.2 % of one core', rss: '1.4 GB', restarts: '0'});
    const signals = mapBoard(on).cards.find((c) => c.id === 'collector')!;
    expect(Object.fromEntries(signals.stats.map((s) => [s.key, s.value]))).toMatchObject({cpu: null, rss: null, restarts: null});
    expect(mapBoard(on).cards.find((c) => c.id === 'jobs')!.stats.find((s) => s.key === 'failures')!.value).toBe('2');
  });

  it('sparkline keeps null hours as gaps (never zero) and says what it measures', () => {
    const decisions = mapBoard(on).cards[0];
    expect(decisions.sparkline).toHaveLength(24);
    expect(decisions.sparkline.slice(0, 3)).toEqual([null, null, null]);
    expect(decisions.sparklineLabel).toBe('Ideas: mean_ms per hour, last 24 h');
    expect(mapBoard(on).cards.find((c) => c.id === 'web')!.sparkline.every((v) => v === null)).toBe(true);
  });

  it('unknown health words read UNAVAILABLE, never OK', () => {
    expect(healthChip('UP')).toBe('UNAVAILABLE');
    expect(healthChip(undefined)).toBe('UNAVAILABLE');
    expect(mapSystemCard({id: 'x', label: 'X', service: 'S', health: 'BOGUS', degrading: false, degrading_reasons: [], sparkline: []} as unknown as OpsSystemCard).health)
      .toBe('UNAVAILABLE');
  });

  it('header: overall, watchdog and incidents in words', () => {
    const h = mapHeader(on.header, on.computed_at);
    expect(h.overall).toEqual({state: 'WARN', label: 'DEGRADED'});
    // T-3855 (17 Nov 2026, two Kite keys): the header mapper offered 'Kite API use' from kite_usage.families, which are
    // Account A's counts alone (quote 4/h while Account B, the main book, used 1,500/h). No screen drew it any more;
    // the reader is deleted so nothing can show one account's counts as the app's. Per key: t3408-kite-keys.test.js.
    const twoKeys = {...on.header, kite_usage: {status: 'OK', families: {quote: {requests_last_hour: 4}},
      keys: [{account: 'primary', label: 'Account A', role: 'tracked', families: {quote: {requests_last_hour: 4}}},
        {account: 'second', label: 'Account B (main)', role: 'book', families: {quote: {requests_last_hour: 1500}}}]}};
    expect(JSON.stringify(mapHeader(twoKeys as unknown as OpsBoard['header'], on.computed_at))).not.toContain('4/h');
    expect(h).not.toHaveProperty('kite');
    expect(h.watchdog).toMatchObject({state: 'OK', detail: 'checked 40 s ago'});
    expect(h.incidents).toMatchObject({state: 'WARN', count: '2', detail: '1 need you', latest: 'Insight data restarted (fixture) · 09:42 IST'});
    expect(mapHeader(undefined).overall.state).toBe('UNAVAILABLE');
  });

  it('a degrading card keeps the DEGRADING flag with its reason (T-1403: System › Health service card)', () => {
    const card = serviceCards(on).find((c) => c.id === 'svc-market-data')!;
    expect(card.degrading).toBe(true);
    expect(card.reasons.join(' ')).toContain('over 1.5x the 7-day same-hour baseline');
  });
});

describe('System platform board mapper (T-1286)', () => {
  it('keeps the header and seven non-AI services in server order, with the source timestamp', () => {
    expect(serviceCards(on).map(card => card.id)).toEqual(['svc-ideas', 'svc-collector', 'svc-market-data', 'svc-broker', 'svc-trades', 'svc-jobs', 'svc-web']);
    expect(mapBoard(on).header.overall).toEqual({state: 'WARN', label: 'DEGRADED'});
    expect(mapBoard(on).header.computedAt).toBe('11:00 IST');
  });

  it('leaves the AI card and AI figures on the AI page', () => {
    expect(serviceCards(on).some(card => card.id === 'svc-ai')).toBe(false);
    expect(mapBoard(on).cards.find(card => card.id === 'ai')?.health).toBe('OK');
  });
});

describe('AI off (T-1219)', () => {
  it('the AI card says the plain message; system cards still map (T-1403: AI figures are on System › AI)', () => {
    const view = mapBoard(off);
    expect(view.cards.find((c) => c.id === 'ai')).toMatchObject({health: 'UNAVAILABLE', message: AI_OFF_TEXT});
    expect(view.cards.filter((c) => c.id !== 'ai').every((c) => c.stats.length > 0)).toBe(true);
  });
});

describe('News under AI mapper (T-1223)', () => {
  const NOW = Date.parse('2026-10-22T05:30:00Z');
  it('sorts every story newest first (T-2490: no pinning; the page groups them by symbol) and keeps the source labels', () => {
    const feed = mapFeed([NEWS_BODY as never], {}, NOW);
    expect(feed.stories.map((s) => s.title)).toEqual(['Oil inventories (fixture)', 'Rates and currency update (fixture)', 'Global markets steady (fixture)']);
    expect(feed.stories[1]).toMatchObject({attribution: 'The Economic Times · via Google News RSS', outlet: 'The Economic Times', symbols: ['RELIANCE']});
    expect(feed.status).toContain('4 of 7 feeds responded');
  });

  it('filters by region and search words', () => {
    expect(mapFeed([NEWS_BODY as never], {region: 'IN'}, NOW).matching).toBe(1);
    expect(mapFeed([NEWS_BODY as never], {search: 'oil'}, NOW).matching).toBe(1);
  });

  it('supports the News default of India stories matched to an NSE symbol or index', () => {
    const feed = mapFeed([NEWS_BODY as never], {region: 'IN', linkedOnly: true}, NOW);
    expect(feed.matching).toBe(1);
    expect(feed.stories.map((s) => s.title)).toEqual(['Rates and currency update (fixture)']);
  });

  it('no pages yet means waiting, not an empty success', () => {
    expect(mapFeed([undefined]).status).toBe('Waiting for the first source response');
    expect(formatPublishedAt(null)).toBe('Publication time unavailable');
  });

  it('the next page starts after the records received when the server omits page.nextOffset', () => {
    const page = (id: string) => ({items: [{id, title: id}], total: 3, page: {hasMore: true}});
    expect(mapFeed([page('a') as never]).nextOffset).toBe(1);
    expect(mapFeed([page('a') as never, page('b') as never]).nextOffset).toBe(2);
    expect(mapFeed([{...page('a'), page: {hasMore: true, nextOffset: 60}} as never]).nextOffset).toBe(60);
  });
});
