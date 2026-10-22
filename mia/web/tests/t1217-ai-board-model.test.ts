import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {AI_OFF_TEXT, healthChip, mapBoard, mapHeader, mapKnowledge, mapSystemCard} from '../components/ai/model';
import AiOff from '../components/ai/AiOff';
import {KnowledgeCard, SystemCard} from '../components/ai/AiBoardParts';
import {mapFeed, formatPublishedAt} from '../components/ai/news/model';
import type {OpsBoard, OpsSystemCard} from '../hooks/useOpsBoard';
import {BOARD_AI_OFF, BOARD_AI_ON, NEWS_BODY} from './e2e/support/ops-board-fixture';
import {mapPlatformBoard} from '../components/system/operations-model';

// T-1217 / T-1219 / T-1223: the AI board and News mappers. SIMULATED fixtures only (tests/e2e/support/ops-board-fixture.ts).
const on = BOARD_AI_ON as unknown as OpsBoard;
const off = BOARD_AI_OFF as unknown as OpsBoard;
const html = (node: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(node);

describe('AI board mapper (T-1217)', () => {
  it('one card per system in the server order, the AI card included', () => {
    expect(mapBoard(on).cards.map((c) => c.id)).toEqual(['decisions', 'live-signals', 'market-data', 'server', 'trades', 'jobs', 'ai', 'web']);
  });

  it('passes DEGRADING and its reason through from the server, never deciding it', () => {
    const view = mapBoard(on);
    const market = view.cards.find((c) => c.id === 'market-data')!;
    expect(market).toMatchObject({degrading: true, health: 'WARN', reasons: ['p95 920 ms is over 1.5x the 7-day same-hour baseline (310 ms)']});
    expect(market.freshness).toEqual({state: 'STALE', detail: 'data 95 s old (budget 60 s)'});
    // a slow p95 the server did NOT flag stays un-flagged
    expect(view.cards.find((c) => c.id === 'server')!.degrading).toBe(false);
    expect(view.header.degrading).toEqual(['Market data']);
  });

  it('an over-age figure cannot say LIVE even when the cached over_budget flag is false', () => {
    const card = {...on.cards[0], freshness: {age_seconds: 57600, budget_seconds: 300, over_budget: false, market_trading: true}};
    expect(mapSystemCard(card as OpsSystemCard).freshness).toEqual({state: 'STALE', detail: 'data 16 h old (budget 5 min)'});
  });

  it('formats the figures (ms / s, %, MB / GB, restarts) and shows missing ones as unavailable', () => {
    const server = mapBoard(on).cards.find((c) => c.id === 'server')!;
    const byKey = Object.fromEntries(server.stats.map((s) => [s.key, s.value]));
    expect(byKey).toMatchObject({p50: '42 ms', p95: '1.5 s', '5xx': '0.00 %', throughput: '12.5', cpu: '3.2 %', rss: '1.4 GB', restarts: '0'});
    const signals = mapBoard(on).cards.find((c) => c.id === 'live-signals')!;
    expect(Object.fromEntries(signals.stats.map((s) => [s.key, s.value]))).toMatchObject({cpu: null, rss: null, restarts: null});
    expect(mapBoard(on).cards.find((c) => c.id === 'jobs')!.stats.find((s) => s.key === 'failures')!.value).toBe('2');
  });

  it('sparkline keeps null hours as gaps (never zero) and says what it measures', () => {
    const decisions = mapBoard(on).cards[0];
    expect(decisions.sparkline).toHaveLength(24);
    expect(decisions.sparkline.slice(0, 3)).toEqual([null, null, null]);
    expect(decisions.sparklineLabel).toBe('Decisions: mean_ms per hour, last 24 h');
    const out = html(createElement(SystemCard, {card: mapBoard(on).cards.find((c) => c.id === 'web')!}));
    expect(out).toContain('no trend data');
  });

  it('unknown health words read UNAVAILABLE, never OK', () => {
    expect(healthChip('UP')).toBe('UNAVAILABLE');
    expect(healthChip(undefined)).toBe('UNAVAILABLE');
    expect(mapSystemCard({id: 'x', label: 'X', service: 'S', health: 'BOGUS', degrading: false, degrading_reasons: [], sparkline: []} as unknown as OpsSystemCard).health)
      .toBe('UNAVAILABLE');
  });

  it('header: overall, Kite usage, watchdog and incidents in words', () => {
    const h = mapHeader(on.header, on.computed_at);
    expect(h.overall).toEqual({state: 'WARN', label: 'DEGRADED'});
    expect(h.kite).toEqual({state: 'WARN', label: 'NEAR LIMIT', detail: 'quote 2,400/h · historical 310/h'});
    expect(h.watchdog).toMatchObject({state: 'OK', detail: 'checked 40 s ago'});
    expect(h.incidents).toMatchObject({state: 'WARN', count: '2', detail: '1 need you', latest: 'Insight data restarted (fixture) · 09:42 IST'});
    expect(mapHeader(undefined).overall.state).toBe('UNAVAILABLE');
  });

  it('a degrading card renders the DEGRADING chip with its reason', () => {
    const out = html(createElement(SystemCard, {card: mapBoard(on).cards.find((c) => c.id === 'market-data')!}));
    expect(out).toContain('data-state="DEGRADING"');
    expect(out).toContain('data-degrading="true"');
    expect(out).toContain('over 1.5x the 7-day same-hour baseline');
  });

  it('AI on: model, VRAM, queue, answers, usefulness, where AI helped, jobs and knowledge', () => {
    const ai = mapBoard(on).ai;
    expect(ai.on).toBe(true);
    expect(ai.runtime).toMatchObject({state: 'OK', label: 'READY', models: 'qwen2.5:7b-instruct'});
    expect(ai.runtime.gpus[0]).toMatchObject({label: 'RTX 5070 VRAM free', value: '4.5 GB', unit: 'of 12.0 GB'});
    expect(Object.fromEntries(ai.answers.map((s) => [s.key, s.value]))).toEqual({requests: '96', p50: '2.1 s', p95: '6.4 s', errors: '2.1 %'});
    expect(ai.usefulness).toMatchObject({rate: '88 %', judged: '50'});
    expect(ai.helped.rows[0]).toEqual({task: 'alert_explain', calls: '41', ok: '39', failed: '2'});
    expect(ai.jobs[0]).toMatchObject({name: 'Decision evidence intake', status: 'OK', every: '2 min'});
    expect(Object.fromEntries(ai.knowledge.stats.map((s) => [s.key, s.value]))).toEqual({documents: '1,840', chunks: '9,120', today: '64', last: '2 min'});
    expect(ai.knowledge.state).toBe('LIVE');
  });
});

describe('System platform board mapper (T-1286)', () => {
  it('keeps the header and seven non-AI services in server order, with the source timestamp', () => {
    const view = mapPlatformBoard(on);
    expect(view.cards.map(card => card.id)).toEqual(['decisions', 'live-signals', 'market-data', 'server', 'trades', 'jobs', 'web']);
    expect(view.header.overall).toEqual({state: 'WARN', label: 'DEGRADED'});
    expect(view.asOf).toBe('11:00 IST');
  });

  it('leaves the AI card and AI figures on the AI page', () => {
    const view = mapPlatformBoard(on);
    expect(view.cards.some(card => card.id === 'ai')).toBe(false);
    expect(mapBoard(on).cards.find(card => card.id === 'ai')?.health).toBe('OK');
    expect(mapBoard(on).ai.on).toBe(true);
  });
});

describe('AI off (T-1219)', () => {
  it('the AI section is UNAVAILABLE with the plain message; system cards still map', () => {
    const view = mapBoard(off);
    expect(view.ai).toMatchObject({on: false, message: AI_OFF_TEXT});
    expect(view.ai.runtime.state).toBe('UNAVAILABLE');
    expect(view.ai.answers.every((s) => s.value === null)).toBe(true);
    expect(view.cards.find((c) => c.id === 'ai')).toMatchObject({health: 'UNAVAILABLE', message: AI_OFF_TEXT});
    expect(view.cards.filter((c) => c.id !== 'ai').every((c) => c.stats.length > 0)).toBe(true);
    expect(mapKnowledge(off.ai)).toMatchObject({state: 'UNAVAILABLE', reason: AI_OFF_TEXT});
  });

  it('renders the message, the UNAVAILABLE chip, the mm ai on command and a copy button, and no Start button', () => {
    const out = html(createElement(AiOff, {message: AI_OFF_TEXT}));
    expect(out).toContain('AI is off (on demand; trading never waits on it)');
    expect(out).toContain('data-state="UNAVAILABLE"');
    expect(out).toContain('>mm ai on</code>');
    expect(out).toContain('aria-label="Copy the command mm ai on"');
    expect(out.match(/<button/g)).toHaveLength(1);   // the copy button only: no Start button (T-1221 pending)
  });

  it('the Knowledge (RAG) card says UNAVAILABLE with dashes while AI is off', () => {
    const out = html(createElement(KnowledgeCard, {knowledge: mapKnowledge(off.ai)}));
    expect(out).toContain('Knowledge (RAG)');
    expect(out).toContain('data-state="UNAVAILABLE"');
    expect(out).toContain('aria-label="unavailable"');
  });
});

describe('News under AI mapper (T-1223)', () => {
  const NOW = Date.parse('2026-10-22T05:30:00Z');
  it('pins the India story, sorts the rest newest first and keeps the source labels', () => {
    const feed = mapFeed([NEWS_BODY as never], {}, NOW);
    expect(feed.pinned.map((s) => s.title)).toEqual(['Rates and currency update (fixture)', 'Oil inventories (fixture)']);
    expect(feed.stories.map((s) => s.title)).toEqual(['Global markets steady (fixture)']);
    expect(feed.pinned[0]).toMatchObject({attribution: 'The Economic Times · via Google News RSS', tickers: 'RELIANCE · name match'});
    expect(feed.status).toContain('4 of 7 feeds responded');
    expect(feed.regions).toEqual(['All', 'IN', 'Global']);
  });

  it('filters by region and search words', () => {
    expect(mapFeed([NEWS_BODY as never], {region: 'IN'}, NOW).matching).toBe(1);
    expect(mapFeed([NEWS_BODY as never], {search: 'oil'}, NOW).matching).toBe(1);
  });

  it('supports the News default of India stories matched to an NSE symbol or index', () => {
    const feed = mapFeed([NEWS_BODY as never], {region: 'IN', linkedOnly: true}, NOW);
    expect(feed.matching).toBe(1);
    expect(feed.pinned.map((s) => s.title)).toEqual(['Rates and currency update (fixture)']);
    expect(feed.stories).toEqual([]);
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
