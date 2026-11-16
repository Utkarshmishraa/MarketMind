// T-2449 (owner 30 Oct 2026): Options is ONE page per symbol. T-2507 (design 8.2, one home per fact): the research cards
// below the options tool are only what no other page owns: our past ideas on the symbol ("Past ideas on <symbol>") and the
// "Ask about this" slot, in the research order, with a "Find a contract" card for a stock. The symbol's price (header /
// Charts), its key levels (Desk / Charts / the options tool) and its news (News) are links, never a second copy.
// SIMULATED fixture reads in the services' shapes, fixed times.
// Fails on the old code: the model built price, key levels, options picture and news sections (copies of other homes) and
// titled the ideas "Our past ideas".
import {describe, expect, it, vi} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {
  ASK_SLOT_TEXT, ideaResult, researchFromParams, researchHref, researchPageModel, researchSymbol, symbolPicks,
  chartHref, contractChartHref, looksLikeContract, newsHref,
} from '../components/market-insight/research-model.js';
import {pageOrder} from '../lib/urgency.js';
import {coverageLine} from '../components/market-insight/lib/index-list.js';

vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams('')}));
vi.mock('next/link', async () => {
  const {createElement: h} = await import('react');
  return {default: ({href, children, scroll: _s, prefetch: _p, ...rest}) => h('a', {href, ...rest}, children)};
});

const ok = data => ({data, loading: false, error: ''});
const IDEAS = [
  {idea_id: 'i1', kind: 'OPTION', symbol: 'NIFTY', contract: {underlying: 'NIFTY', display_name: 'NIFTY 13 OCT 25000 CE'}, side: 'BUY',
    family: 'ORB_BREAKOUT', status: 'CLOSED', targets_hit: 1, opened_session: '2026-10-06', entry: 120,
    realised_legs: [{return_pct: 18.5}]},
  {idea_id: 'i2', kind: 'EQUITY', symbol: 'RELIANCE', side: 'BUY', family: 'PULLBACK', status: 'EXPIRED', targets_hit: 0,
    opened_session: '2026-10-05', entry: 1400, realised_legs: []},
  {idea_id: 'i3', kind: 'EQUITY', symbol: 'RELIANCE', side: 'SELL', family: 'PULLBACK', status: 'ACTIVE', targets_hit: 0,
    opened_session: '2026-10-07', entry: 1420, realised_legs: []},
];
const READS = {ideas: ok(IDEAS)};
const ids = model => model.sections.map(s => s.id);
const section = (model, id) => model.sections.find(s => s.id === id);
const web = path.join(__dirname, '..');

describe('T-2507 Options research cards: one home per fact', () => {
  const model = researchPageModel({symbol: 'nifty', reads: READS, phase: 'session'});

  it('holds only past ideas and Ask, in the research order (a stock adds Find a contract on the page)', () => {
    expect(model.subject).toMatchObject({symbol: 'NIFTY', kind: 'index', label: 'NIFTY 50'});
    expect(pageOrder('research', 'session')).toEqual(['find', 'ideas', 'ask']);
    expect(ids(model)).toEqual(['ideas', 'ask']);
    expect(ids(researchPageModel({symbol: 'NIFTY', reads: READS, phase: 'closed'}))).toEqual(['ideas', 'ask']);
  });

  it('no price, key levels, options picture or news copy: the page links to Charts and News instead', async () => {
    for (const id of ['price', 'levels', 'options', 'news']) expect(section(model, id), id).toBeUndefined();
    expect(chartHref('NIFTY')).toBe('/charts?symbol=NIFTY');
    expect(newsHref('NIFTY')).toBe('/news?symbol=NIFTY');
    const page = readFileSync(path.join(web, 'components/market-insight/ResearchPage.jsx'), 'utf8');
    expect(page).not.toMatch(/useNews|useMarketIndices|storiesAbout|mapStory/);   // the News page and the header own them
    // T-3380: the two links on the drawn picker (they were text matches over the JSX)
    const {IndexRow} = await import('../components/market-insight/ResearchPage.jsx');
    const html = renderToStaticMarkup(createElement(IndexRow, {subject: {symbol: 'BANKNIFTY', label: 'BANK NIFTY'}}));
    expect(html).toMatch(/<a class="ui-btn" href="\/charts\?symbol=BANKNIFTY" data-testid="research-open-chart">Open BANK NIFTY in Charts ›<\/a>/);
    expect(html).toMatch(/<a class="ui-btn" href="\/news\?symbol=BANKNIFTY" data-testid="research-news-link">News on BANK NIFTY ›<\/a>/);
  });

  it('"Past ideas on <symbol>" with how each ended (paper, not your trade)', () => {
    const ideas = section(model, 'ideas');
    expect(ideas.title).toBe('Past ideas on NIFTY 50');
    expect(ideas.rows).toHaveLength(1);
    expect(ideas.rows[0]).toMatchObject({name: 'NIFTY 13 OCT 25000 CE', entry: '120', result: {open: false, tone: 'win'}});
    expect(ideas.rows[0].result.text).toBe('Closed · 1 target reached · +18.50% booked');
  });

  it('the Ask about this slot names the symbol and no longer says "Coming next" (T-2475: its button sends mm:ask)', () => {
    expect(section(model, 'ask')).toMatchObject({state: 'slot', subject: 'NIFTY', reason: ASK_SLOT_TEXT});
    expect(ASK_SLOT_TEXT).not.toMatch(/Coming next/);
  });

  it('a stock: ideas on the stock with an open one first to watch; option positions are for the indices only', () => {
    const stock = researchPageModel({symbol: 'RELIANCE', reads: READS, phase: 'session'});
    expect(stock.subject).toMatchObject({symbol: 'RELIANCE', kind: 'stock'});
    const ideas = section(stock, 'ideas');
    expect(ideas.title).toBe('Past ideas on RELIANCE');
    expect(ideas.rows.map(r => r.id)).toEqual(['i2', 'i3']);
    expect(ideas.rows[0].result.text).toBe('Expired · no exit recorded');
    expect(ideas.rows[1].result).toMatchObject({text: 'Open', open: true});
    expect(ideas.urgency).toBe('watch');
    expect(coverageLine(null)).toMatch(/indices only/);
  });

  it('ideas loading or failing say why', () => {
    expect(section(researchPageModel({symbol: 'BANKNIFTY', reads: {ideas: {data: null, loading: true, error: ''}}}), 'ideas').state).toBe('loading');
    expect(section(researchPageModel({symbol: 'BANKNIFTY', reads: {ideas: {data: null, loading: false, error: 'HTTP 502'}}}), 'ideas'))
      .toMatchObject({state: 'unavailable', reason: 'Ideas unavailable: HTTP 502'});
  });
});

describe('T-2449 symbol, URL and picker', () => {
  it('reads ?symbol=, else the old ?index=', () => {
    expect(researchFromParams({})).toEqual({symbol: 'NIFTY'});
    expect(researchFromParams({index: 'banknifty'})).toEqual({symbol: 'BANKNIFTY'});
    expect(researchFromParams(new URLSearchParams('index=BANKNIFTY&q=q3'))).toEqual({symbol: 'BANKNIFTY'});
    expect(researchFromParams({symbol: 'reliance', q: 'q3'})).toEqual({symbol: 'RELIANCE'});
    expect(researchFromParams({symbol: '<script>'})).toEqual({symbol: 'NIFTY'});
    expect(researchHref('RELIANCE')).toBe('/option-chain?symbol=RELIANCE');
    expect(researchSymbol('nse:tcs')).toMatchObject({symbol: 'TCS', kind: 'stock'});
  });

  it('lists every option index and stocks of the loaded list that match the typed text', () => {
    const universe = {items: [{symbol: 'RELIANCE', companyName: 'Reliance Industries'}, {symbol: 'TCS', companyName: 'Tata Consultancy'}]};
    // T-3662: every index with a recorded chain, NSE and BSE, in the one index-list order
    expect(symbolPicks({universe}).indices.map(i => i.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY',
      'NIFTYNXT50', 'SENSEX', 'BANKEX', 'NIFTYFPI', 'SENSEX50']);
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
    expect(contractChartHref({tradingsymbol: 'NIFTY26N0323000CE', exchange: 'NFO'})).toBe('/charts?symbol=NIFTY26N0323000CE&exchange=NFO');
  });
  it('links a symbol to its page and opens it on Charts (no chart on this page: owner 30 Oct)', () => {
    expect(researchHref('NIFTY')).toBe('/option-chain?symbol=NIFTY&index=NIFTY');
    expect(chartHref('NIFTY')).toBe('/charts?symbol=NIFTY');
    expect(chartHref('RELIANCE')).toBe('/charts?symbol=RELIANCE');
  });
});
