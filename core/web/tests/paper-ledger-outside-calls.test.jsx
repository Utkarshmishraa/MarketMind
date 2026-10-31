// T-2218 outside benchmark (Backtest › Paper): the browser sends the pasted call to the server's strict parser, saves
// only a confirmed call, and shows the server's paper results in plain words labelled OUTSIDE CALL. No maths here.
// Before T-2218 there was no outside-call model or section, so every test here failed. SIMULATED fixtures.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {OUTCOME_WORDS, OUTSIDE_LABEL, callBody, callCard, checkCall, checkView, compareView, fetchOutsideCalls,
  saveCall, sideView} from '../components/paper-ledger/outside-calls.js';
import {useOutsideCallCards} from '../components/paper-ledger/OutsideCalls.jsx';

const BASE = '/api/ideas/api/ideas/outside-calls';
const TEXT = 'NIFTY 3 NOV 22750 CE above 219, T 250/270/300, SL 180, lot 65';
const ok = body => ({ok: true, json: async () => body});

const side = (over = {}) => ({calls: 2, entered: 2, not_entered: 0, no_data: 0, t1_first: 1, stop_first: 1, expired: 0,
  open: 0, net_rupees_1_lot_total: 950.5, priced: 2,
  score: {status: 'INSUFFICIENT_SAMPLE', n: 2, min_n: 30, hits: 1, hit_rate: null, hit_rate_ci: null,
    expectancy_r: {n: 2, mean: null, ci: null}}, ...over});

const result = (over = {}) => ({outcome: 'T1_BEFORE_STOP', status: 'CLOSED', entry_fill: 219, entry_fill_basis: 'CANDLE',
  entry_at: '2026-10-29T10:41:00+05:30', exit_fill: 250, exit_fill_basis: 'TAPE', exit_at: '2026-10-29T10:42:00+05:30',
  net_rupees_1_lot: 1950.25, net_r: 0.77, targets_reached: 2, cost_basis: 'costs.yaml fallback slippage', ...over});

describe('outside calls: requests', () => {
  it('checks and saves through the decisions route; only a save carries confirm', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({ok: true}));
    vi.stubGlobal('window', {});
    try {
      await checkCall(fetcher, {text: TEXT, source: ' Channel A ', time: ''});
      await saveCall(fetcher, {text: TEXT, source: 'Channel A', time: '10:40'});
      await fetchOutsideCalls(fetcher, 12);
    } finally { vi.unstubAllGlobals(); }
    const [[parseUrl, parseInit], [saveUrl, saveInit], [readUrl, readInit]] = fetcher.mock.calls;
    expect(parseUrl).toBe(`${BASE}/parse`);
    expect(JSON.parse(parseInit.body)).toEqual({text: TEXT, source: 'Channel A'});
    expect(saveUrl).toBe(BASE);
    expect(JSON.parse(saveInit.body)).toEqual({text: TEXT, source: 'Channel A', called_at: '10:40', confirm: true});
    expect([readUrl, readInit.method]).toEqual([`${BASE}?weeks=12`, 'GET']);
  });

  it('a refused save says the server reasons', async () => {
    const fetcher = vi.fn().mockResolvedValue({ok: false, status: 422, json: async () => ({detail: {reasons: ['no stop loss found']}})});
    vi.stubGlobal('window', {});
    try {
      await expect(saveCall(fetcher, {text: 'NIFTY 3 NOV 22750 CE above 219 T 250'})).rejects.toThrow('no stop loss found');
    } finally { vi.unstubAllGlobals(); }
  });

  it('a blank call time is left to the server (now)', () => {
    expect(callBody({text: 'x', source: '', time: '  '})).toEqual({text: 'x', source: 'Liquide'});
    expect(callBody({text: 'x', source: ' Telegram '})).toEqual({text: 'x', source: 'Telegram'});
  });
});

describe('outside calls: words', () => {
  it('shows what will be saved, or every reason it cannot be', () => {
    expect(checkView({ok: true, summary: 'NIFTY 3 Nov 2026 22750 CE: buy above 219', source: 'Channel A',
      called_at: '2026-10-29T10:40:00+05:30'}).lines[0]).toBe('NIFTY 3 Nov 2026 22750 CE: buy above 219');
    expect(checkView({ok: false, reasons: ['the entry has no direction', 'no stop loss found']})).toEqual({ok: false,
      lines: ['Not saved: the entry has no direction', 'Not saved: no stop loss found']});
  });

  it('a call card says what happened on paper and what MarketMind did on the same contract', () => {
    const card = callCard({call_id: 'oc-1', summary: 'NIFTY 3 Nov 2026 22750 CE: buy above 219', source: 'Channel A',
      called_at: '2026-10-29T10:40:00+05:30', result: result(),
      marketmind_same_contract: [{track: 'HELD', outcome: 'STOP_FIRST', net_rupees_1_lot: -700}]});
    const lines = Object.fromEntries(card.lines);
    expect(lines.Result).toBe(OUTCOME_WORDS.T1_BEFORE_STOP);
    expect(lines['Sold (paper)']).toContain('recorded quote');
    expect(lines['After costs, 1 lot']).toContain('1,950.25');
    expect(lines['Later targets']).toContain('only target 1 is counted');
    expect(lines['MarketMind on this contract']).toContain('held idea stop hit first');
    expect(card.tone).toBe('good');
    const stop = Object.fromEntries(callCard({call_id: 'oc-2', summary: 's', source: 'B', result: result({outcome: 'STOP_FIRST',
      net_rupees_1_lot: -2600, net_r: -1.1, targets_reached: 0})}).lines);
    expect(stop.Result).toBe('Stop hit first');
    expect(stop['MarketMind on this contract']).toBe('no MarketMind paper idea on this contract');
    const waiting = Object.fromEntries(callCard({call_id: 'oc-3', summary: 's', source: 'B', result: null,
      waiting: 'followed after tonight\'s close'}).lines);
    expect(waiting.Result).toContain('tonight');
    expect(Object.fromEntries(callCard({call_id: 'oc-4', summary: 's', source: 'B',
      result: result({outcome: 'NOT_ENTERED', entry_fill: null, exit_fill: null, net_rupees_1_lot: null})}).lines).Result)
      .toBe('Entry price never reached');
  });

  it('the comparison keeps sources and MarketMind apart and hides a rate below the minimum sample', () => {
    const view = compareView({status: 'OK', weeks: 4, since: '2026-10-02', sources: [{source: 'Channel A', ...side()}],
      marketmind: {live: side({calls: 40, entered: 40, net_rupees_1_lot_total: -874}), held: null}, calls: []});
    expect(view.sides.map(s => s.name)).toEqual(['Outside: Channel A', 'MarketMind ideas (paper)', 'MarketMind held ideas (paper)']);
    expect(view.sides[0].lines).toContain('Target 1 first: 1 · stop first: 1');
    expect(view.sides[0].lines.join(' ')).toContain('Too few trades to judge (2 of 30)');
    expect(view.sides[0].lines.join(' ')).not.toMatch(/% hit rate/);
    expect(view.sides[1].lines).toContain('After costs, 1 lot each: −₹874.00');
    expect(view.sides[2].lines).toEqual(['No paper rows yet']);
    expect(sideView('x', side({net_rupees_1_lot_total: null})).lines).toContain('After costs, 1 lot each: nothing priced yet');
    expect(compareView({status: 'UNAVAILABLE'})).toBeNull();
  });

  it('the cards are labelled OUTSIDE CALL and Save waits for a check', () => {
    // T-2491: the outside calls are three grid cards of the Paper page (useOutsideCallCards); their bodies render here
    // T-2532: what an outside call is, is the Add card's drawer (its title), not a paragraph on its face
    const Cards = () => <>{useOutsideCallCards().map(c => <section key={c.id}>{c.chip}{c.body}<aside data-drawer={c.id}>{c.detail}</aside></section>)}</>;
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><Cards /></QueryClientProvider>);
    expect(html).toContain(OUTSIDE_LABEL);
    expect(html).toMatch(/<aside data-drawer="outside-add"><p[^>]*>[^<]*never counted in MarketMind/);
    expect(html.replace(/<aside[\s\S]*?<\/aside>/g, '')).not.toContain('never counted in MarketMind');
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*data-testid="outside-call-save"/);
  });
});
