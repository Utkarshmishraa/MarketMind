// T-2449 (owner 30 Oct 2026): Market insight is ONE research page per symbol. The page model (research-model.js) builds,
// from fixture reads in the services' shapes (SIMULATED test data, fixed times), the sections in the research order
// (price and chart, key levels, options picture, our past ideas, news, the "Ask about this" slot), their unavailable
// states with the reason, the snapshot timeline's labelled gaps (T-2424), and the plain "indices only" line for a stock.
// Fails on the old code: the page was ten option cards for NIFTY / BANKNIFTY with no per-symbol research model.
import {describe, expect, it} from 'vitest';
import {
  ASK_SLOT_TEXT, OPTIONS_INDICES_ONLY, ideaResult, researchFromParams, researchHref, researchPageModel, researchSymbol, symbolPicks,
  chartHref, contractChartHref, looksLikeContract,
} from '../components/market-insight/research-model.js';
import {pageOrder} from '../lib/urgency.js';
import * as F from './market-insight-fixtures.js';

const ok = data => ({data, loading: false, error: ''});
const GAPS = [{time: '10:12', timestamp: '2026-10-07T10:12:00+05:30', reason: 'market-data restarted'},
  {time: '10:13', timestamp: '2026-10-07T10:13:00+05:30', reason: 'market-data restarted'}];
const GAP_NOTE = 'Not recorded (no data stored for these minutes, nothing filled in): 10:12-10:13 (market-data restarted)';
const IDEAS = [
  {idea_id: 'i1', kind: 'OPTION', symbol: 'NIFTY', contract: {underlying: 'NIFTY', display_name: 'NIFTY 13 OCT 25000 CE'}, side: 'BUY',
    family: 'ORB_BREAKOUT', status: 'CLOSED', targets_hit: 1, opened_session: '2026-10-06', entry: 120,
    realised_legs: [{return_pct: 18.5}]},
  {idea_id: 'i2', kind: 'EQUITY', symbol: 'RELIANCE', side: 'BUY', family: 'PULLBACK', status: 'EXPIRED', targets_hit: 0,
    opened_session: '2026-10-05', entry: 1400, realised_legs: []},
  {idea_id: 'i3', kind: 'EQUITY', symbol: 'RELIANCE', side: 'SELL', family: 'PULLBACK', status: 'ACTIVE', targets_hit: 0,
    opened_session: '2026-10-07', entry: 1420, realised_legs: []},
];
const STORIES = [
  {key: 's1', title: 'Reliance results beat estimates', url: 'https://example.test/r', outlet: 'Example Wire', published: '2 h ago', symbols: ['RELIANCE']},
  {key: 's2', title: 'NIFTY ends higher on bank stocks', url: null, outlet: 'Example Wire', published: '1 h ago', symbols: []},
];
const READS = {
  indices: ok(F.INDICES),
  oi: ok({...F.OI, timeline_gaps: GAPS, timeline_status: GAP_NOTE}),
  todayIdeas: ok([]),
  ideas: ok(IDEAS),
  news: ok({items: []}),
};
const ids = model => model.sections.map(s => s.id);
const section = (model, id) => model.sections.find(s => s.id === id);

describe('T-2449 research page model: an index', () => {
  const model = researchPageModel({symbol: 'nifty', reads: READS, stories: STORIES, phase: 'session'});

  it('has the six sections, a watch section (the gap) ahead of the info ones, then the research order', () => {
    expect(model.subject).toMatchObject({symbol: 'NIFTY', kind: 'index', label: 'NIFTY 50'});
    expect(pageOrder('research', 'session')).toEqual(['price', 'levels', 'options', 'ideas', 'news', 'ask']);
    expect(ids(model)).toEqual(['options', 'price', 'levels', 'ideas', 'news', 'ask']);
  });

  it('price: last, change, time and source from the shell index row', () => {
    expect(section(model, 'price')).toMatchObject({state: 'ok', chartHref: '/chart?symbol=NIFTY',
      quote: {last: '25,010.5', change: '+60.25', changePct: '+0.24%', direction: 'up'}});
    expect(section(model, 'price').quote.source).toMatch(/kite/i);
  });

  it('options picture: PCR, max pain, walls, expiry, the recorded minutes and the labelled gap', () => {
    const o = section(model, 'options');
    expect(o.state).toBe('ok');
    expect(Object.fromEntries(o.facts.map(f => [f.id, f.value]))).toMatchObject({pcr: '1.12', pcr5: '0.94', maxpain: '24,950', put: '24,900', call: '25,200', atm: '25,000'});
    expect(o.timeline).toEqual({points: 2, first: '09:16', last: '10:04'});
    expect(o.gapNote).toBe(GAP_NOTE);
    expect(o.urgency).toBe('watch');
  });

  it('key levels: the option walls and max pain when no idea is open today; past ideas with how they ended; news by name', () => {
    expect(section(model, 'levels').rows.map(r => r.id)).toEqual(['wall-put', 'wall-call', 'max-pain']);
    const ideas = section(model, 'ideas');
    expect(ideas.rows).toHaveLength(1);
    expect(ideas.rows[0]).toMatchObject({name: 'NIFTY 13 OCT 25000 CE', result: {open: false, tone: 'win'}});
    expect(ideas.rows[0].result.text).toBe('Closed · 1 target reached · +18.50% booked');
    expect(section(model, 'news').rows.map(r => r.id)).toEqual(['s2']);
  });

  it('the Ask about this slot names the symbol and no longer says "Coming next" (T-2475: its button sends mm:ask)', () => {
    expect(section(model, 'ask')).toMatchObject({state: 'slot', subject: 'NIFTY', reason: ASK_SLOT_TEXT});
    expect(ASK_SLOT_TEXT).not.toMatch(/Coming next/);
  });

  it('no gap: the options section stays info and the phase order holds; off-market our ideas come second', () => {
    const plain = researchPageModel({symbol: 'NIFTY', reads: {...READS, oi: ok(F.OI)}, stories: STORIES, phase: 'session'});
    expect(section(plain, 'options').gapNote).toBeNull();
    expect(ids(plain)).toEqual(['price', 'levels', 'options', 'ideas', 'news', 'ask']);
    const closed = researchPageModel({symbol: 'NIFTY', reads: {...READS, oi: ok(F.OI)}, stories: STORIES, phase: 'closed'});
    expect(ids(closed)).toEqual(['price', 'ideas', 'levels', 'options', 'news', 'ask']);
  });
});

describe('T-2449 research page model: a stock', () => {
  const model = researchPageModel({symbol: 'RELIANCE', reads: READS, stories: STORIES, phase: 'session'});

  it('says plainly the options picture is for indices only, and never reads an option chain for it', () => {
    expect(model.subject).toMatchObject({symbol: 'RELIANCE', kind: 'stock'});
    expect(section(model, 'options')).toMatchObject({state: 'unavailable', reason: OPTIONS_INDICES_ONLY});
    expect(OPTIONS_INDICES_ONLY).toMatch(/^Options picture available for indices only/);
  });

  it('price comes from the chart card (no index row); ideas on the stock with an open one first to watch; its news', () => {
    expect(section(model, 'price')).toMatchObject({state: 'ok', quote: null});
    const ideas = section(model, 'ideas');
    expect(ideas.rows.map(r => r.id)).toEqual(['i2', 'i3']);
    expect(ideas.rows[0].result.text).toBe('Expired · no exit recorded');
    expect(ideas.rows[1].result).toMatchObject({text: 'Open', open: true});
    expect(ideas.urgency).toBe('watch');
    expect(ids(model)[0]).toBe('ideas');
    expect(section(model, 'news').rows.map(r => r.id)).toEqual(['s1']);
    expect(section(model, 'levels').state).toBe('empty');
  });
});

describe('T-2449 unavailable and loading states say why', () => {
  it('a failed index read, a failed option read, ideas loading and news failing', () => {
    const model = researchPageModel({symbol: 'BANKNIFTY', stories: [], reads: {
      indices: {data: null, loading: false, error: 'Kite session expired'},
      oi: {data: null, loading: false, error: 'HTTP 503'},
      todayIdeas: {data: null, loading: true, error: ''},
      ideas: {data: null, loading: true, error: ''},
      news: {data: null, loading: false, error: 'HTTP 502'},
    }});
    expect(section(model, 'price')).toMatchObject({state: 'unavailable', reason: 'Index price unavailable: Kite session expired'});
    expect(section(model, 'options')).toMatchObject({state: 'unavailable', reason: 'Option data unavailable: HTTP 503'});
    expect(section(model, 'ideas').state).toBe('loading');
    expect(section(model, 'levels').state).toBe('loading');
    expect(section(model, 'news')).toMatchObject({state: 'unavailable', reason: 'News unavailable: HTTP 502'});
  });

  it('a market-closed answer is labelled as the last recorded session', () => {
    const last = {symbol: 'NIFTY', spot_price: null, atm_strike: 25000, pcr: null, pcr_atm_5: null, max_pain: null, walls: {}, timeline: [],
      expiry: '2026-10-13', source: 'KITE_LAST_SESSION', timestamp: '2026-10-06T15:29:00+05:30', last_session: {date: '2026-10-06'}};
    const o = section(researchPageModel({symbol: 'NIFTY', reads: {...READS, oi: ok(last)}}), 'options');
    expect(o.source).toBe('Last recorded session (market closed)');
    expect(o.facts.find(f => f.id === 'pcr').value).toBe('—');
  });
});

describe('T-2449 symbol, URL and picker', () => {
  it('reads ?symbol=, else the old ?index=', () => {
    expect(researchFromParams({})).toEqual({symbol: 'NIFTY'});
    expect(researchFromParams({index: 'banknifty'})).toEqual({symbol: 'BANKNIFTY'});
    expect(researchFromParams(new URLSearchParams('index=BANKNIFTY&q=q3'))).toEqual({symbol: 'BANKNIFTY'});
    expect(researchFromParams({symbol: 'reliance', q: 'q3'})).toEqual({symbol: 'RELIANCE'});
    expect(researchFromParams({symbol: '<script>'})).toEqual({symbol: 'NIFTY'});
    expect(researchHref('RELIANCE')).toBe('/market-insight?symbol=RELIANCE');
    expect(researchSymbol('nse:tcs')).toMatchObject({symbol: 'TCS', kind: 'stock'});
  });

  it('lists the four option indices and stocks of the loaded list that match the typed text', () => {
    const universe = {items: [{symbol: 'RELIANCE', companyName: 'Reliance Industries'}, {symbol: 'TCS', companyName: 'Tata Consultancy'}]};
    expect(symbolPicks({universe}).indices.map(i => i.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']);
    expect(symbolPicks({universe}).stocks).toEqual([]);
    expect(symbolPicks({universe, query: 'reli'}).stocks).toEqual([{symbol: 'RELIANCE', companyName: 'Reliance Industries'}]);
    expect(symbolPicks({universe, query: 'tata'}).stocks.map(s => s.symbol)).toEqual(['TCS']);
  });

  it('an idea with no status or legs says so instead of inventing a result', () => {
    expect(ideaResult({})).toMatchObject({text: 'Status not recorded · no exit recorded', open: false});
  });
});

// owner 30 Oct 23:30: "No stock matches 'nifty nov 23000 ce'" and "entire data is gone" on the Options page
describe('T-2449 follow-up: option contracts in the search, the full detail by default', () => {
  it('treats a strike with CE / PE / CALL / PUT as a contract search, never a plain stock name', () => {
    expect(looksLikeContract('nifty nov 23000 ce')).toBe(true);
    expect(looksLikeContract('BANKNIFTY 54000 PE')).toBe(true);
    expect(looksLikeContract('reliance 1400 call')).toBe(true);
    expect(looksLikeContract('reliance')).toBe(false);
    expect(looksLikeContract('PERSISTENT 5000')).toBe(false);
  });
  it('opens a contract on Charts by its Kite symbol', () => {
    expect(contractChartHref({tradingsymbol: 'NIFTY26N0323000CE', exchange: 'NFO'})).toBe('/chart?symbol=NIFTY26N0323000CE&exchange=NFO');
  });
  it('links a symbol to its page and opens it on Charts (no chart on this page: owner 30 Oct)', () => {
    expect(researchHref('NIFTY')).toBe('/market-insight?symbol=NIFTY&index=NIFTY');
    expect(chartHref('NIFTY')).toBe('/chart?symbol=NIFTY');
    expect(chartHref('RELIANCE')).toBe('/chart?symbol=RELIANCE');
  });
});
