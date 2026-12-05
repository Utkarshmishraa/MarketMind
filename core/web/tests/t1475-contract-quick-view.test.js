// T-1475: the Contract quick view's rules (components/chart/quick-view-model.js) and its data hook's reads
// (hooks/useContractQuickView.js), driven through React Query's QueryObserver as the domain hooks are (tests/domain-hooks).
// SIMULATED legs and candles only; fetch is mocked; fixed clock. Fails on the old code: none of these modules existed, the
// Charts page ignored ?trade= / ?symbol=, and a chain leg / alert / news story carried no contract to open.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {environmentManager, QueryClient, QueryObserver} from '@tanstack/react-query';
import {chartHref, findIdea, findMonitor, findPosition, ltpFreshness, quickFacts, quickLevels, quickLtp, quickViewModel} from '../components/chart/quick-view-model';
import {quickContract} from '../components/chart/quick-contract';
import {QUICK_VIEW_TIMEFRAME, quickViewHistoryQuery, quickViewIdeasQuery} from '../hooks/useContractQuickView';
import {chartLinkTimeframe, parseChartLink} from '../components/chart/display';
import {resolveView} from '../components/chart/model';
import {chainLegContract} from '../components/market-insight/OptionChainTab';
import {alertBox} from '../components/alerts-global/alert-box';
import {mapStory} from '../components/ai/news/model';

const NOW = Date.parse('2026-10-23T12:03:00+05:30');
const sec = hms => Math.floor(Date.parse(`2026-10-23T${hms}+05:30`) / 1000);
const LEG = {id: 'O1', status: 'OPEN', tradingsymbol: 'KALYANKJIL26OCT530PE', exchange: 'NFO', display_name: 'KALYANKJIL Oct 530 Put (SIMULATED)',
  kind: 'OPTION', side: 'BUY', quantity: 1500, avg_price: 6.6, opened_at: '2026-10-23T05:50:00Z', anchor_entry: 6.6,
  levels: {status: 'AVAILABLE', stop: 4.05, current_stop: 4.05, targets: [8.7, 10.85]},
  level_sources: {mia: {stop: 4.05, initial_stop: 4.05, targets: [8.7, 10.85]}, yours: {gtt_stop: 5, gtt_target: 12, own_stop: null}},
  price: {ltp: 6.87, price_at: new Date(NOW - 4000).toISOString(), source: 'KITE_WS_TICK', state: 'live', age_seconds: 4, delayed: false, label: 'live · Kite stream'},
  idea_link: {idea_id: 'I9'}};

describe('quickContract: one clean contract shape from every opener', () => {
  it('keeps a Kite symbol, a known exchange, ids and facts; drops anything else', () => {
    const c = quickContract({...LEG, positionId: 'O1', facts: {oi: 7900000, iv: 11.8, bid: 120.4, ask: 120.6}});
    expect(c).toMatchObject({key: 'pos:O1', symbol: 'KALYANKJIL26OCT530PE', exchange: 'NFO', positionId: 'O1', label: 'KALYANKJIL Oct 530 Put (SIMULATED)'});
    expect(c.facts).toMatchObject({oi: 7900000, iv: 11.8, bid: 120.4, ask: 120.6, ltp: null});
    expect(quickContract({symbol: '<img onerror=x>'})).toBeNull();
    expect(quickContract({symbol: 'NFO:NIFTY26O2025000CE'})).toMatchObject({symbol: 'NIFTY26O2025000CE', exchange: 'NFO'});
    expect(quickContract({symbol: 'SENSEX26OCT82000CE'}).exchange).toBe('BFO');
    expect(quickContract({symbol: 'RELIANCE'}).exchange).toBeNull();
    expect(quickContract({symbol: 'RELIANCE', exchange: 'EVIL'}).exchange).toBeNull();
    expect(quickContract(null)).toBeNull();
  });
  it('"Open full chart" opens the Charts page on that leg or symbol, and the Charts page reads it back', () => {
    expect(chartHref(quickContract({...LEG, positionId: 'O1'}))).toBe('/charts?trade=O1');
    expect(chartHref(quickContract({symbol: 'NIFTY26O2025000CE', exchange: 'NFO'}))).toBe('/charts?symbol=NIFTY26O2025000CE&exchange=NFO');
    expect(chartHref(quickContract({symbol: 'RELIANCE', exchange: 'NSE'}))).toBe('/charts?symbol=RELIANCE');
    expect(parseChartLink('?trade=O1')).toEqual({kind: 'trade', id: 'O1'});
    expect(parseChartLink('?symbol=NIFTY26O2025000CE&exchange=NFO')).toEqual({kind: 'stock', symbol: 'NIFTY26O2025000CE', exchange: 'NFO'});
    expect(parseChartLink('?symbol=NIFTY')).toEqual({kind: 'index', symbol: 'NIFTY'});
    expect(parseChartLink('?symbol=RELIANCE&at=2026-10-23T10:00:00Z')).toBeNull();   // a replay link (the alert link's, lib/alert-chart-link.js)
    expect(parseChartLink('')).toBeNull();
    // T-2907 (live 5 Nov: /charts?symbol=NIFTY&tf=5minute opened on 15 minutes): a plain link's ?tf= is read, in the one
    // link reader's words; a timeframe the chart does not draw, none, or an alert link (its own tf) opens as before
    expect(chartLinkTimeframe('?symbol=NIFTY&tf=5minute')).toBe('5minute');
    expect(chartLinkTimeframe('?symbol=NIFTY&tf=1h')).toBe('60minute');
    expect(chartLinkTimeframe('?symbol=NIFTY&tf=3minute')).toBeNull();
    expect(chartLinkTimeframe('?symbol=NIFTY')).toBeNull();
    expect(chartLinkTimeframe('?symbol=NIFTY&tf=day&at=2026-10-23T10:00:00Z')).toBeNull();
    // the option keeps its exchange on the Charts page, so its candles resolve (no CAS freeze on a premium)
    expect(resolveView({kind: 'stock', symbol: 'NIFTY26O2025000CE', exchange: 'NFO'}, [])).toMatchObject({chartSymbol: 'NIFTY26O2025000CE', exchange: 'NFO', freezeKind: null});
    expect(resolveView({kind: 'stock', symbol: 'RELIANCE'}, [])).toMatchObject({chartSymbol: 'RELIANCE', freezeKind: 'cas'});
  });
});

describe('what the quick view shows', () => {
  const c = quickContract({...LEG, positionId: 'O1'});
  it('finds your leg, its monitor row and its linked idea', () => {
    expect(findPosition([{...LEG, id: 'X', status: 'CLOSED'}, LEG], c).id).toBe('O1');
    expect(findPosition([LEG], quickContract({symbol: 'KALYANKJIL26OCT530PE'})).id).toBe('O1');   // an alert names only the symbol
    const feed = {active: [{position_id: 'O1', link: {idea_id: 'I9'}}], queue: {items: [{tradingsymbol: 'KALYANKJIL26OCT530PE', liquidity: {verdict: 'THIN'}}]}};
    expect(findMonitor(feed, c, LEG)).toMatchObject({row: {position_id: 'O1'}, queue: {liquidity: {verdict: 'THIN'}}});
    expect(findIdea([{idea_id: 'I1', status: 'ACTIVE', symbol: 'X'}, {idea_id: 'I9', status: 'ACTIVE', symbol: 'KALYANKJIL'}], c, LEG, null).idea_id).toBe('I9');
    expect(findIdea([{idea_id: 'I2', status: 'EXPIRED', contract: {tradingsymbol: 'KALYANKJIL26OCT530PE'}}], quickContract({symbol: 'KALYANKJIL26OCT530PE'}), null, null)).toBeNull();
  });
  it('core levels vs YOUR GTT, labelled as on the Charts page', () => {
    const {lines} = quickLevels({position: LEG, idea: null, symbol: c.symbol});
    const by = owner => lines.filter(l => l.owner === owner).map(l => l.title);
    expect(by('mia')).toEqual(['RULE STOP AT ENTRY 4.05', 'RULE T1 8.70', 'RULE T2 10.85']);
    expect(by('yours')).toEqual(expect.arrayContaining(['YOUR OPEN AVG 6.60 (fills not read)', 'YOUR GTT STOP 5.00', 'YOUR GTT TARGET 12.00']));
    const idea = {idea_id: 'I3', status: 'ACTIVE', kind: 'OPTION', symbol: 'NIFTY', side: 'BUY', entry: 120, stop: 90, targets: [150], contract: {tradingsymbol: 'NIFTY26O2025000CE'}};
    expect(quickLevels({position: null, idea, symbol: 'NIFTY26O2025000CE'}).lines.map(l => l.title)).toEqual(['IDEA BUY ENTRY 120', 'IDEA STOP 90', 'IDEA T1 150']);
    expect(quickLevels({position: null, idea: null, symbol: 'X'}).notes[0]).toMatch(/^No levels/);
  });
  it('the last price names its source; T-1445: no age while fresh, STALE · N min only when stale', () => {
    const fresh = quickLtp({position: LEG, nowMs: NOW});
    // T-1720: the Tracker's one state word (old code: its long label, a third wording); the label is the title
    expect(fresh).toMatchObject({value: 6.87, source: 'Your trade · live', title: 'live · Kite stream'});
    // the same words as Trades (live-prices.js positionPriceStatus): a price that is not live carries its age
    expect(quickLtp({position: {...LEG, price: {...LEG.price, state: 'last trade', label: 'last trade 11:20 · Kite stream (no trade since)'}}, nowMs: NOW}).source)
      .toBe('Your trade · last trade · 4 s old');
    // batch 2 review #2: the Tracker said 'live' 4 s before NOW; a minute later with no newer answer it is no longer live
    expect(quickLtp({position: LEG, nowMs: NOW + 60_000}).source).toBe('Your trade · last trade · 1 min old');   // T-2507 C: the one age format (lib/ui-core/age.js, whole units floored)
    expect(ltpFreshness(fresh, {nowMs: NOW, staleSeconds: 120}).chip).toBe('');
    const old = quickLtp({position: null, facts: {ltp: 120.5, ltpAt: NOW - 7 * 60_000, ltpSource: 'option chain snapshot'}});
    expect(old.source).toBe('option chain snapshot');
    expect(ltpFreshness(old, {nowMs: NOW, staleSeconds: 120})).toMatchObject({chip: 'STALE · 7 min', state: 'stale'});
    expect(ltpFreshness(old, {nowMs: NOW, staleSeconds: 120, closed: true})).toMatchObject({chip: '', state: 'closed'});   // owner 5 Nov: the time and "Closed" only in the top bar
    const candle = quickLtp({lastCandle: {time: sec('11:55:00'), close: 101.5}, historySource: 'kite'});
    expect(candle).toMatchObject({value: 101.5, source: 'last 5-minute candle close · kite', at: sec('12:00:00') * 1000});
    expect(quickLtp({tick: {ltp: 7.1, at: sec('12:02:59')}, facts: {ltp: 1}}).source).toBe('live · Kite stream');
  });
  it('OI / IV / spread / liquidity only when known', () => {
    expect(quickFacts(quickContract({symbol: 'RELIANCE'}), null)).toEqual([]);
    const facts = quickFacts(quickContract({symbol: 'NIFTY26O2025000CE', facts: {oi: 7900000, iv: 11.8, bid: 120.4, ask: 120.6}}), {liquidity: {verdict: 'OK'}});
    expect(facts.map(f => [f.id, f.value])).toEqual([['oi', '79 L'], ['iv', '11.8%'], ['spread', '0.17% (120.40 / 120.60)'], ['liquidity', 'OK']]);
  });
  it('the whole view: title, price, links with status, full-chart link', () => {
    const v = quickViewModel({contract: c, position: LEG, idea: {idea_id: 'I9', status: 'ACTIVE', symbol: 'KALYANKJIL'}, nowMs: NOW, staleSeconds: 120});
    expect(v.title).toBe('KALYANKJIL Oct 530 Put (SIMULATED)');
    expect(v.ltp).toMatchObject({text: '6.87', chip: ''});
    expect(v.links.map(l => [l.kind, l.status])).toEqual([['Your trade', 'OPEN'], ['Idea', 'ACTIVE']]);
    expect(v.chartHref).toBe('/charts?trade=O1');
  });
  // T-2864 (live 5 Nov 09:09 pre-open: '3,010.00 live · Kite stream' with no age, yesterday's candles under 'Today').
  // Old code: no `at` on the price and the chart line always said 'Today'.
  it('the price says when it was true and the candles say their own session', () => {
    const y = {time: Math.floor(Date.parse('2026-10-22T15:25:00+05:30') / 1000), close: 3010};
    const v = quickViewModel({contract: quickContract({symbol: 'M&M', exchange: 'NSE'}), candles: [y], nowMs: NOW, staleSeconds: 120, closed: true});
    expect(v.ltp.at).toBe('22 Oct 15:30 IST');
    expect(v.session).toBe('Thu 22 Oct');
    const t = {time: sec('11:55:00'), close: 101.5};
    const today = quickViewModel({contract: quickContract({symbol: 'M&M', exchange: 'NSE'}), candles: [t], nowMs: NOW, staleSeconds: 120});
    expect(today.ltp.at).toBe('12:00 IST');
    expect(today.session).toBe('Today');
    expect(quickViewModel({contract: quickContract({symbol: 'M&M', exchange: 'NSE'}), candles: [], nowMs: NOW}).session).toBe('');
  });
});

describe('the openers hand over a contract', () => {
  it('an option chain leg carries its Kite symbol and its snapshot facts', () => {
    const c = quickContract(chainLegContract({symbol: 'NIFTY', expiry: '2026-10-27', timestamp: '2026-10-23T06:31:00Z'}, 25000,
      {tradingsymbol: 'NIFTY26O2725000CE', timestamp: '2026-10-23T06:30:00Z', lastPrice: 120.5, openInterest: 7900000, impliedVolatility: 11.8, bidprice: 120.4, askPrice: 120.6}, 'CE'));
    expect(c).toMatchObject({symbol: 'NIFTY26O2725000CE', exchange: 'NFO', optionType: 'CE', strike: 25000, expiry: '2026-10-27'});
    expect(c.facts).toMatchObject({ltp: 120.5, ltpSource: 'option chain snapshot', ltpAt: Date.parse('2026-10-23T06:30:00Z')});
    expect(quickContract(chainLegContract({symbol: 'NIFTY'}, 25000, {lastPrice: 1}, 'PE'))).toBeNull();   // no Kite symbol: not openable
  });
  it('an alert item and a news story name their contract', () => {
    const monitor = {alerts: [{event_id: 'q1', alert_key: 'k1', event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: new Date(NOW - 60000).toISOString(), idea_id: 'i', tradingsymbol: 'NIFTY26O2725000CE', symbol: 'NIFTY'}], active: [], alerts_derived: [], queue: {items: []}};
    const box = alertBox({monitor, now: NOW});
    expect(box.items.find(i => i.id === 'k1').quick).toEqual({symbol: 'NIFTY26O2725000CE'});
    expect(mapStory({title: 'x', tickers: ['RELIANCE', {symbol: 'tcs'}, 'bad symbol!']}, NOW).symbols).toEqual(['RELIANCE', 'TCS']);
  });
});

describe('useContractQuickView reads (QueryObserver, mocked fetch, fixed clock)', () => {
  let client, fetchMock;
  const json = body => new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
  beforeEach(() => {
    vi.useFakeTimers({now: NOW});
    fetchMock = vi.fn(async url => (String(url).includes('/candles/history')
      ? json({source: 'kite (SIMULATED)', candles: [{time: sec('09:15:00'), open: 6, high: 6.5, low: 5.9, close: 6.2, volume: 10},
        {time: sec('09:20:00'), open: 6.2, high: 6.9, low: 6.1, close: 6.8, volume: 12}, {time: sec('09:20:00'), open: 1, high: 1, low: 1, close: 1}, {time: 'bad'}]})
      : json({ideas: [{idea_id: 'I9', status: 'ACTIVE'}]})));
    vi.stubGlobal('fetch', fetchMock);
    client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    environmentManager.setIsServer(() => false);
  });
  afterEach(() => { client.clear(); vi.unstubAllGlobals(); environmentManager.setIsServer(() => typeof window === 'undefined'); vi.useRealTimers(); });

  it('today\'s 5-minute candles of the contract, with its exchange; duplicates and bad bars dropped', async () => {
    const obs = new QueryObserver(client, quickViewHistoryQuery(quickContract({symbol: 'KALYANKJIL26OCT530PE', exchange: 'NFO'})));
    const off = obs.subscribe(() => {});
    await vi.advanceTimersByTimeAsync(10);
    const url = new URL(String(fetchMock.mock.calls[0][0]), 'http://x');
    expect(url.pathname).toMatch(/\/zerodha\/candles\/history$/);
    expect(Object.fromEntries(url.searchParams)).toMatchObject({symbol: 'KALYANKJIL26OCT530PE', interval: QUICK_VIEW_TIMEFRAME, range: '1D', exchange: 'NFO'});
    expect(obs.getCurrentResult().data.candles.map(c => c.close)).toEqual([6.2, 6.8]);
    expect(obs.getCurrentResult().data.source).toBe('kite (SIMULATED)');
    await vi.advanceTimersByTimeAsync(60_000);   // re-read every 60 s while open
    expect(fetchMock).toHaveBeenCalledTimes(2);
    off();
  });
  it('no symbol, no read; ideas of today\'s session', async () => {
    const none = new QueryObserver(client, quickViewHistoryQuery(null));
    const off1 = none.subscribe(() => {});
    const ideas = new QueryObserver(client, quickViewIdeasQuery('2026-10-23'));
    const off2 = ideas.subscribe(() => {});
    await vi.advanceTimersByTimeAsync(10);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/ideas\/list\?mode=live&limit=100&session=2026-10-23$/);
    expect(ideas.getCurrentResult().data).toEqual([{idea_id: 'I9', status: 'ACTIVE'}]);
    off1(); off2();
  });
});
