// @vitest-environment node
// T-3963 (click audit of 17 Nov 2026 in session), the System, Logs and Settings parts: internal codes and routes on
// screen. System › Health 'Slow pages and APIs': 'Ideas · desk idea {event id}', 'Option-chart · candles {symbol}',
// 'Kite · zerodha candles history', and 6.1 s / 4.1 s rows under a 557 ms one. Logs: 'api:market data service
// /api/kite/charges/legs ... (strategy-math 25)', 'apiORCHESTRATOR /api/ideas/mood/indices'. Settings: 'hold ist start
// cm cas.open-60m · end FO.close+15m', 'ai extract', '(advisory, RESEARCH)'. Root causes: the page models passed a route
// template's placeholder, a service's other name, a slow line's "api:" key and a nested schedule anchor straight to
// the screen, and the slow list kept the service's order (times over budget) under times it showed. Fails on the old
// code: every expectation below. The services' shapes, SIMULATED values, no clock.
import {describe, expect, it} from 'vitest';
import {readName, slowView} from '../components/system/SlowPages';
import {plainLogText, rowText} from '../components/logs/logs-model.js';
import {anchorWords, fieldWords, readableValue} from '../components/system/setting-value.js';
import {settingLabel, settingValue} from '../components/system/model.js';
import {screenGuardHits} from '../lib/plain-words';

describe('T-3963 System › Health: a slow read is named in words', () => {
  it('no route placeholder, no second name of the service, the service with a space', () => {
    expect(readName({id: '/api/ideas/desk/idea/{event_id}'})).toBe('Ideas · idea');
    expect(readName({id: 'read:/api/option-chart/candles/{symbol}'})).toBe('Option chart · candles');
    expect(readName({id: '/api/broker/zerodha/candles/history'})).toBe('Kite · candles history');
    expect(readName({id: '/api/broker/zerodha/chart/mine'})).toBe('Kite · chart yours');
    expect(readName({id: '/api/ideas/ui-prefs/switches'})).toBe('Ideas · display settings switches');    expect(readName({id: 'INSIGHT_DATA /api/kite/charges/legs'})).toBe('Kite · charges legs');
    // T-3963 (live 19 Nov): the Option chain tools are named as the page names them, never 'buildup lab' or 'oi'
    expect(readName({id: '/api/market/buildup-lab/timeline/BANKNIFTY'})).toBe('Market data · build-up by strike timeline Bank NIFTY');
    expect(readName({id: '/api/ideas/price-vs-oi/data'})).toBe('Ideas · price vs positions data');
    expect(readName({id: '/api/ideas/smart-oi/trend'})).toBe('Ideas · position flow trend');
    for (const id of ['/api/ideas/desk/idea/{event_id}', '/api/option-chart/candles/{symbol}', '/api/broker/zerodha/chart/mine']) {
      expect(readName({id})).not.toMatch(/[{}]|zerodha|desk|Option-chart/);
    }
  });

  const read = (id, p50, p95, n, extra = {}) => ({kind: 'read', id, label: id, ms: p95, p95_ms: p95, budget_ms: 500, over_recent: false,
    recent: {n: 0}, day: {n, p50_ms: p50, p95_ms: p95}, text: `${id} read takes ${p95} ms`, ...extra});
  it('the list reads slowest first, an incident leading; a single slow read says once beside its time', () => {
    // the service's order (by how many times over its budget): a 557 ms read first, the 6.1 s and 4.1 s ones after it
    const items = [read('/api/trades/personal/closed', 520, 557, 40), read('/api/ideas/desk/idea/{event_id}', 900, 6100, 60),
      read('/api/option-chart/candles/{symbol}', 700, 4100, 30), read('/api/ideas/mood/indices', 38, 6161, 13),
      read('/api/trades/view/history', 600, 900, 50, {incident: true}), read('/api/ideas/market/indices', 40, 9000, 5)];
    const view = slowView({enabled: true, incidents: 1, items});
    expect(view.rows.map(r => r.name)).toEqual(['Trades · history', 'Ideas · market indices', 'Ideas · mood indices', 'Ideas · idea', 'Option chart · candles',
      'Trades · personal closed']);   // T-4227: one order (it was steady reads, then single ones)
    const steady = view.rows.filter(r => !r.single && !r.incident).map(r => r.time);
    expect(steady).toEqual(['6.1 s', '4.1 s', '557 ms']);   // the steady reads keep their order among themselves
    expect(view.rows.filter(r => r.single).map(r => r.time)).toEqual(['9.0 s once', '6.2 s once']);   // a single read says so beside its time
  });
});

describe('T-3963 Logs: a slow line names what was slow, in words', () => {
  it("the service's own answer: no 'api:' key, no program code, no route, no caller counts", () => {
    const raw = 'Slow page or read symbol=api:INSIGHT_DATA /api/kite/charges/legs error=Market data: Charges legs answers in 6.1 s (budget 300 ms) · last 15 min, 30 requests (strategy-math 25) repeats=counted_until_recovered';
    const s = plainLogText(raw, 'ideas');
    expect(s).toBe('Market data service: its charges legs answer slow, 6.1 s against 300 ms');
    expect(screenGuardHits(s)).toEqual([]);
    const row = rowText({service: 'ideas', level: 'WARNING',
      message: 'slow_page_or_read symbol=api:ORCHESTRATOR /api/ideas/mood/indices error=Ideas: Mood indices answers in 6.2 s (budget 300 ms) · last 15 min, 13 requests (web 13) repeats=counted_until_recovered'});
    expect(row).toBe('Ideas service: its mood indices answer slow, 6.2 s against 300 ms');
    expect(row).not.toMatch(/api|ORCHESTRATOR|\/|\(web/);
  });
  it('a slow page and the line that ends an incident', () => {
    expect(plainLogText('Slow page or read symbol=page:/option-chain error=Option chain takes 6.5 s to finish (budget 2.0 s); slowest read: ATM signals 1.5 s · last 15 min, 5 page views'))
      .toBe('Option chain page slow, 6.5 s against 2.0 s');
    const back = rowText({service: 'ideas', level: 'INFO', message: 'slow_page_or_read_recovered symbol=api:ORCHESTRATOR /api/ideas/mood/indices failures=3 over_s=300'});
    expect(back).toBe('Ideas service: its mood indices answer back within its time after 5 min');
    expect(screenGuardHits(back)).toEqual([]);
  });
  it('a read with a route placeholder; the browser read keeps its sentence', () => {
    expect(plainLogText('Slow page or read symbol=read:/api/ideas/desk/idea/{event_id} error=Idea read takes 900 ms (budget 500 ms) count=3 window_s=900'))
      .toBe('Ideas: idea read slow, 900 ms against 500 ms, 3 times in 15 min');
    expect(plainLogText('Slow page or read symbol=read:/api/ideas/config-context error=Config context read takes 805 ms (budget 500 ms) count=14 window_s=900 repeats=counted_until_recovered', 'ideas'))
      .toBe('Ideas: settings read slow, 805 ms against 500 ms, 14 times in 15 min');
  });
});

describe('T-3963 Settings: a block value reads in words', () => {
  it('a schedule anchor inside a block says what it means', () => {
    expect(anchorWords('CM_CAS.open-60m')).toBe('60 min before the cash market open');
    expect(anchorWords('FO.close+15m')).toBe('15 min after the F&O close');
    expect(anchorWords('INDEX.close')).toBe('the index close');
    expect(anchorWords('09:15')).toBeNull();
    expect(anchorWords('apply')).toBeNull();
  });
  it('the fundamentals setting of the live page: the hold window and the AI switch', () => {
    const row = {id: 'data.fundamentals', value: {hold_ist: {start: 'CM_CAS.open-60m', end: 'FO.close+15m'}, ai_extract: true, max_companies: 40}};
    expect(fieldWords('hold_ist')).toBe('hold (IST)');
    expect(fieldWords('ai_extract')).toBe('AI extract');
    const lines = Object.fromEntries(readableValue(row.value).lines);
    expect(lines['hold (IST)']).toBe('start: 60 min before the cash market open · end: 15 min after the F&O close');
    expect(lines['AI extract']).toBe('yes');
    const shown = settingValue(row);
    const text = shown.lines.map(([k, v]) => `${k}: ${v}`).join(' ');
    expect(text).not.toMatch(/cm cas|CM_CAS|FO\.close|open-60m|hold ist|\bai extract\b/);
    expect(text).toContain('60 min before the cash market open');
  });
  it("the registry's provenance word in a label is a word", () => {
    const label = settingLabel({label: 'Stock in play: news in the last hours (advisory, RESEARCH)'});
    expect(label).toContain('(advisory, research)');
    expect(label).not.toContain('RESEARCH');
  });
});
