// T-1510 (owner 23 Oct 22:05 / 22:10): the pairing model of the ONE paired chart. Every symbol below is SIMULATED.
import {describe, expect, it} from 'vitest';
import {alignedTimes, levelKeys, pairForIdea, pairForTrade, paneLevels, parseKiteSymbol, resolvePair, timesSignature, withWhitespace} from '../components/chart/pairing.js';
import {closedCandles, closeKnownMinFor, historyRequest} from '../components/chart/model.js';
import {paneDrawing, panePrice} from '../components/chart/pane-data.js';
import {createTimeSync, valueAt} from '../components/chart/time-sync.js';
import {drawableCandles, liveOnlyChange} from '../components/market-insight/CandlesChart.jsx';

describe('resolvePair: any symbol -> its pair', () => {
  it.each([
    ['NIFTY26O1325200CE', 'NIFTY', 'NIFTY 50', 25200, 'CE'],          // weekly index option
    ['NIFTY26OCT25200PE', 'NIFTY', 'NIFTY 50', 25200, 'PE'],          // monthly index option
    ['BANKNIFTY26O2054000PE', 'BANKNIFTY', 'Bank NIFTY', 54000, 'PE'],
    ['FINNIFTY26OCT27000CE', 'FINNIFTY', 'Fin NIFTY', 27000, 'CE'],
    ['MIDCPNIFTY26O2013000CE', 'MIDCPNIFTY', 'Midcap NIFTY', 13000, 'CE'],
  ])('index option %s pairs with the %s index on top', (symbol, under, label, strike, type) => {
    expect(parseKiteSymbol(symbol)).toEqual({kind: 'option', underlying: under, strike, optionType: type});
    const pair = resolvePair({symbol, exchange: 'NFO'});
    expect(pair.mode).toBe('pair');
    expect(pair.underlying).toEqual({symbol: under, exchange: null, label, index: true, freezeKind: 'index'});
    expect(pair.contract).toMatchObject({symbol, exchange: 'NFO', kind: 'option', freezeKind: null});
  });
  it('stock options pair with the stock (NSE, closing-auction freeze), names with digits and & included', () => {
    for (const [symbol, under] of [['RELIANCE26OCT1400CE', 'RELIANCE'], ['M&M26OCT3000PE', 'M&M'], ['360ONE26NOV1100CE', '360ONE'], ['LICHSGFIN26NOV500PE', 'LICHSGFIN']]) {
      const pair = resolvePair({symbol});
      expect(pair.mode).toBe('pair');
      expect(pair.underlying).toMatchObject({symbol: under, exchange: null, index: false, freezeKind: 'cas'});
      expect(pair.contract.exchange).toBe('NFO');   // an option without an exchange is on NFO
    }
  });
  it('futures pair with their underlying; BSE index derivatives on BFO with the index on BSE', () => {
    expect(parseKiteSymbol('NIFTY26OCTFUT')).toEqual({kind: 'future', underlying: 'NIFTY'});
    expect(resolvePair({symbol: 'NIFTY26OCTFUT'})).toMatchObject({mode: 'pair', underlying: {symbol: 'NIFTY', index: true}, contract: {kind: 'future', exchange: 'NFO'}});
    expect(resolvePair({symbol: 'TCS26NOVFUT', kind: 'FUTURE'})).toMatchObject({underlying: {symbol: 'TCS'}, contract: {kind: 'future'}});
    expect(resolvePair({symbol: 'SENSEX26O1582000PE'})).toMatchObject({underlying: {symbol: 'SENSEX', exchange: 'BSE', index: true}, contract: {exchange: 'BFO'}});
  });
  it('a plain stock or index is one pane; an unknown derivative shape is never guessed', () => {
    expect(resolvePair({symbol: 'RELIANCE'})).toEqual({mode: 'single', single: {symbol: 'RELIANCE', exchange: null, label: 'RELIANCE', index: false, freezeKind: 'cas'}});
    expect(resolvePair({symbol: 'NIFTY'})).toMatchObject({mode: 'single', single: {symbol: 'NIFTY', label: 'NIFTY 50', index: true, freezeKind: 'index'}});
    expect(resolvePair({symbol: 'KALYANKJILOCT530PESIM', kind: 'OPTION'}).mode).toBe('single');   // no underlying given or readable
    expect(resolvePair({symbol: 'KALYANKJILOCT530PESIM', kind: 'OPTION', underlying: 'KALYANKJIL'}).mode).toBe('pair');
    expect(resolvePair(null)).toBeNull();
  });
  it('a Tracker leg and an option idea give the same pair shape', () => {
    const leg = {tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE', display_name: 'NIFTY 13th w OCT 25200 CE', expiry: '2026-10-13'};
    expect(pairForTrade(leg)).toMatchObject({mode: 'pair', underlying: {symbol: 'NIFTY'}, contract: {symbol: 'NIFTY26O1325200CE', exchange: 'NFO'}});
    expect(pairForTrade({tradingsymbol: 'INFY', kind: 'EQUITY'}).mode).toBe('single');
    expect(pairForIdea({kind: 'OPTION', underlying: 'NSE:DABUR', contract: {display_name: 'DABUR OCT 375 PE', tradingsymbol: 'DABUR26OCT375PE', exchange: 'NFO'}}))
      .toMatchObject({underlying: {symbol: 'DABUR'}, contract: {symbol: 'DABUR26OCT375PE', exchange: 'NFO', label: 'DABUR OCT 375 PE'}});
    expect(pairForIdea({kind: 'OPTION', symbol: 'DABUR', contract: {display_name: 'DABUR OCT 375 PE'}})).toBeNull();   // no contract symbol
    expect(pairForIdea({kind: 'EQUITY', symbol: 'DABUR'})).toBeNull();
  });
});

describe('aligned bars: a sparse option shares the underlying bar times', () => {
  const bar = (time, close = 1) => ({time, open: close, high: close, low: close, close});
  it('the union of both panes, and whitespace where a pane has no candle', () => {
    const under = [bar(300), bar(600), bar(900), bar(1200)];
    const option = [bar(300), bar(900), bar(1500)];
    const times = alignedTimes(under, option);
    expect(times).toEqual([300, 600, 900, 1200, 1500]);
    expect(withWhitespace(option, times).map(c => (c.whitespace ? `_${c.time}` : c.time))).toEqual([300, '_600', 900, '_1200', 1500]);
    expect(withWhitespace(under, times).map(c => c.time)).toEqual(times);
    expect(withWhitespace(under, null)).toBe(under);
    expect(timesSignature(times)).toBe(timesSignature([...times]));
    expect(timesSignature(times)).not.toBe(timesSignature([300, 600]));
  });
  it('T-2161: a pane without candles draws nothing, never a whitespace-only series (lightweight-charts 5.2 then loses the whitespace on repaint)', () => {
    expect(withWhitespace([], [300, 600, 900])).toEqual([]);
    expect(withWhitespace(null, [300, 600])).toEqual([]);
  });
  it('a pane that drew only whitespace repaints in full when its candles arrive (never a one-bar tick update)', () => {
    const blank = [300, 600, 900].map(time => ({time, whitespace: true}));
    const filled = withWhitespace([bar(300), bar(900)], [300, 600, 900]);
    expect(liveOnlyChange(blank, filled)).toBe(false);
    expect(liveOnlyChange(filled, [...filled.slice(0, -1), bar(900, 2)])).toBe(true);   // a tick on the last bar still is one
  });
  it('whitespace bars reach the chart as a time without prices; broken bars still never do (T-1124)', () => {
    expect(drawableCandles([bar(60), {time: 120, whitespace: true}, {time: 180, open: 1, high: 1, low: 1, close: null}]).map(c => c.time)).toEqual([60, 120]);
  });
  it('the shared crosshair reads the price of the last real bar at or before the hovered time', () => {
    const data = [{time: 300, close: 10}, {time: 600}, {time: 900, close: 12}];
    expect(valueAt(data, 600)).toBe(10);
    expect(valueAt(data, 900)).toBe(12);
    expect(valueAt(data, 100)).toBeNull();
  });
});

describe('one timeframe: both panes read and close candles by the same rule', () => {
  const DAY = 86400;
  it('1W reads day candles (Kite has no week interval) for every pane, and builds the same weeks', () => {
    for (const identity of [{symbol: 'NIFTY'}, {symbol: 'NIFTY26O1325200CE', exchange: 'NFO'}]) {
      const q = new URLSearchParams(historyRequest(identity, {timeframe: 'week', range: '3M'}));
      expect(q.get('interval')).toBe('day');
    }
    expect(new URLSearchParams(historyRequest({symbol: 'X', exchange: 'NFO'}, {timeframe: '15minute', range: '1D'})).get('interval')).toBe('15minute');
    const mon = Date.parse('2026-10-05T00:00:00+05:30') / 1000;
    const days = [0, 1, 2, 3, 4, 7, 8].map((d, i) => ({time: mon + d * DAY, open: 10 + i, high: 20 + i, low: 5, close: 11 + i, volume: 1}));
    const now = mon + 9 * DAY + 3600;   // the next Wednesday, before the open: every day bar is closed
    const weeks = closedCandles(days, 'week', now, {closeKnownMin: 960}).closed;
    expect(weeks.map(w => w.time)).toEqual([mon, mon + 7 * DAY]);
    expect(weeks[0]).toMatchObject({open: 10, high: 24, close: 15});
  });
  it("today's day candle is closed after its own market's close is known (index / stock / F&O)", () => {
    const times = {indexCloseKnown: 935, cmCloseKnown: 940, foCloseKnown: 930};
    expect([closeKnownMinFor('index', times), closeKnownMinFor('cas', times), closeKnownMinFor(null, times)]).toEqual([935, 940, 930]);
    const today = Date.parse('2026-10-08T00:00:00+05:30') / 1000;
    const bars = [{time: today - DAY, open: 1, high: 1, low: 1, close: 1}, {time: today, open: 2, high: 2, low: 2, close: 2}];
    const at = hm => today + hm * 60;
    expect(closedCandles(bars, 'day', at(15 * 60 + 40), {closeKnownMin: 935}).closed).toHaveLength(2);
    expect(closedCandles(bars, 'day', at(15 * 60 + 20), {closeKnownMin: 935}).closed).toHaveLength(1);
  });
});

describe('levels: one rule for every pane and timeframe', () => {
  const leg = {id: 'P1', tradingsymbol: 'NIFTY26O1325200CE', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE', status: 'OPEN', side: 'BUY',
    avg_price: 118.6, anchor_entry: 118.2, levels: {status: 'AVAILABLE', stop: 108, current_stop: 112, targets: [131.6], underlying_invalidation: 25110},
    level_sources: {mia: {initial_stop: 108, stop: 112, targets: [131.6]}, yours: {gtt_stop: 105, gtt_target: 140, own_stop: null}}};
  const idea = {id: 'I2', kind: 'OPTION', symbol: 'NIFTY', underlying: 'NIFTY', entry: 117, stop: 104, targets: [130],
    contract: {tradingsymbol: 'NIFTY26O1325200CE'}, underlying_invalidation: 25110, evidence: {underlying_price: 25150}};
  it('the contract pane: the idea premium levels, MIA levels and YOUR GTT; the underlying pane: invalidation and trigger', () => {
    const contract = paneLevels({role: 'contract', symbol: 'NIFTY26O1325200CE', trade: leg, ideas: [idea]}).lines.map(l => l.title);
    expect(contract).toEqual(expect.arrayContaining(['ENTRY 117', 'STOP 104', 'T1 130', 'MIA STOP AT ENTRY 108.00', 'MIA STOP NOW 112.00',
      'MIA T1 131.60', 'YOUR GTT STOP 105.00', 'YOUR GTT TARGET 140.00']));
    expect(contract.some(t => /INVALIDATION/.test(t))).toBe(false);   // never an underlying price on the premium axis
    const under = paneLevels({role: 'underlying', symbol: 'NIFTY', trade: leg, ideas: [idea]}).lines.map(l => l.title);
    expect(under).toEqual(['INVALIDATION 25,110', 'TRIGGER 25,150 (underlying at entry)', 'MIA INVALIDATION 25,110.00 (underlying points)']);
  });
  it('a pane draws the same keys whatever its candles, once each; the Show menu filters MIA and your lines', () => {
    const own = paneLevels({role: 'contract', symbol: 'NIFTY26O1325200CE', trade: leg, ideas: [idea]}).lines;
    const bars = n => Array.from({length: n}, (_, i) => ({time: 1000 + i * 300, open: 110, high: 120, low: 100, close: 115, volume: 1}));
    const five = paneDrawing(bars(30), {pdh: 130}, {groupsOn: {prev: true}, own});
    const fifteen = paneDrawing(bars(10), {pdh: 130}, {groupsOn: {prev: true}, own});
    expect(levelKeys(five.lines)).toBe(levelKeys(fifteen.lines));
    expect(new Set(five.lines.map(l => l.id)).size).toBe(five.lines.length);
    expect(paneDrawing(bars(5), {}, {own, show: {levels: true, ideas: false, mine: true, indicators: true, labels: true}}).lines.some(l => l.group === 'idea')).toBe(false);
    expect(paneDrawing(bars(5), {}, {own, groupsOn: {mine: false}}).lines.some(l => l.group === 'mine')).toBe(false);
    expect(paneDrawing([], {}, {own}).lines).toHaveLength(own.length);   // levels show before the candles arrive
  });
});

describe('T-1445 price words on a pane', () => {
  it('a fresh price shows no age; a stale one says STALE in minutes; the source is named', () => {
    const now = Date.parse('2026-10-08T11:41:58+05:30');
    const fresh = panePrice({tick: {ltp: 25123.45, at: now / 1000 - 5}, nowMs: now, staleSeconds: 120});
    expect(fresh).toMatchObject({text: '25,123.45', source: 'live · Kite stream', chip: ''});
    const last = {time: Math.floor(now / 1000) - 1200, close: 25100};
    const stale = panePrice({lastCandle: last, intervalS: 300, source: 'fixture', nowMs: now, staleSeconds: 120});
    expect(stale.source).toBe('last closed candle · fixture');
    expect(stale.chip).toMatch(/^STALE · \d+ min$/);
  });
});

describe('one time window and one crosshair for the pair', () => {
  function fakeChart(data) {
    const handlers = {range: [], cross: []};
    const chart = {set: [], cleared: 0,
      timeScale: () => ({subscribeVisibleLogicalRangeChange: h => handlers.range.push(h), unsubscribeVisibleLogicalRangeChange: () => {},
        setVisibleLogicalRange: () => {}, getVisibleRange: () => null, options: () => ({barSpacing: 6})}),
      subscribeCrosshairMove: h => handlers.cross.push(h), unsubscribeCrosshairMove: () => {},
      // programmatic, no sourceEvent; on a whitespace bar lightweight-charts reports no time (seen in the quick view)
      setCrosshairPosition(value, time) { chart.set.push([value, time]); const p = data.find(d => d.time === time); handlers.cross.forEach(h => h(p && p.close === undefined ? {} : {time})); },
      clearCrosshairPosition() { chart.cleared += 1; handlers.cross.forEach(h => h({})); },
      move: param => handlers.cross.forEach(h => h(param))};
    return {chart, series: {data: () => data}};
  }
  it('hovering one chart puts the other on the same time at its own price, never echoes back, and leaving clears both', () => {
    const sync = createTimeSync();
    const a = fakeChart([{time: 300, close: 25100}, {time: 600, close: 25110}]);
    const b = fakeChart([{time: 300, close: 112}, {time: 600}]);
    const ea = {dataset: {}, addEventListener() {}, removeEventListener() {}}, eb = {dataset: {}, addEventListener() {}, removeEventListener() {}};
    sync.add(a.chart, {leader: true, element: ea, series: a.series});
    sync.add(b.chart, {element: eb, series: b.series});
    a.chart.move({time: 600});   // lightweight-charts sends a pointer move without a sourceEvent too
    expect(b.chart.set).toEqual([[112, 600]]);   // the option has no trade at 600: its last price
    expect(a.chart.set).toEqual([]);             // never copied back
    expect([ea.dataset.hoverTime, eb.dataset.hoverTime]).toEqual(['600', '600']);
    b.chart.move({});   // the library re-reports the placed crosshair later without a time (whitespace bar): it stays
    expect(eb.dataset.hoverTime).toBe('600');
    a.chart.move({});
    expect(b.chart.cleared).toBe(1);
    expect([ea.dataset.hoverTime, eb.dataset.hoverTime]).toEqual([undefined, undefined]);
  });
});
