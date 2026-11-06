import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {NamedCard, namedCards} from '../components/backtesting/NamedSetups.jsx';
import {IdeaChartBody} from '../components/backtesting/IdeaChart.jsx';
import {resultCards} from '../components/backtesting/SetupTest.jsx';
import {chartView, figureText, levelsWords, volumeWords} from '../components/backtesting/setup-test.js';

// T-3125 and T-3129 (owner 6 Nov 2026). SIMULATED fixtures, behaviour only. Fails on the old code: no named setup cards, no chart.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const CARD = {
  id: 'stock-breakout-ema-45', name: 'Stock breakout, EMA 9/20, 45 min', evidence: 'exploratory, did not beat the luck test: +0.31 R on 233 replay trades', live: false,
  status: 'Not proven', status_why: 'A setup has no backtest of its own yet.', label: 'Exploratory, did not beat the luck test', config: {timeframe_minutes: 45},
  result: {net_r: 0.306, ci: [0.098, 0.32], words: 'Net per trade in the test windows'}, sample: {trades: 233, words: '392 replay trades'},
  facts: [{label: 'Won', value: 52.6, kind: 'pct'}, {label: 'Basis', value: 'The underlying move, no premium', kind: 'text'}],
  runs_on: 'A rerun here tests the recorded ideas.', last_run: null,
  tuning: {tried: ['The search.'], helped: ['Nearby periods agree.'], did_not: ['Does not beat luck.'], tries: 8226062, tries_words: 'Carried from the search.'}, tries: {report: 8226062, here: 3},
};

describe('a named setup on My strategies', () => {
  const face = text(renderToStaticMarkup(<NamedCard card={CARD} />));
  it('shows the label with the numbers, result, sample and the proof rule word', () => {
    expect(face).toContain('Exploratory, did not beat the luck test');
    expect(face).toContain('+0.31 R');
    expect(face).toContain('233');
    expect(face).toContain('Not proven');
    expect(face).toContain('52.6%');
  });
  it('opens Test a setup loaded with its settings', () => {
    const html = renderToStaticMarkup(<NamedCard card={CARD} />);
    expect(html).toContain('href="/backtesting?tab=setup-test&amp;card=stock-breakout-ema-45"');
    expect(face).toContain('Tune or rerun');
  });
  it('says what tuning tried, what helped, what did not and the tries counted', () => {
    expect(face).toContain('What was tried');
    expect(face).toContain('Nearby periods agree.');
    expect(face).toContain('Does not beat luck.');
    expect(face).toContain('82,26,065 tries counted');
    expect(face).toContain('3 rerun here');
  });
  it('states which are live on alerts first, and marks a live one', () => {
    const cards = namedCards({data: {line: 'None of these is on live alerts: they run only here, when you press run. Never an order.', cards: [CARD, {...CARD, id: 'b', live: true}], source: 'Saved reports', refreshed: '2026-11-06'}, error: ''});
    expect(text(renderToStaticMarkup(cards[0].body))).toContain('None of these is on live alerts');
    expect(cards.map(c => c.id)).toEqual(['named', 'named-stock-breakout-ema-45', 'named-b']);
    expect(renderToStaticMarkup(cards[2].chip)).toContain('LIVE ON ALERTS');
    expect(renderToStaticMarkup(cards[1].chip)).toContain('RESEARCH');
  });
  it('a viewer reads the refusal, no card', () => {
    const cards = namedCards({data: null, error: "Only the owner's own browser can use Test a setup."});
    expect(cards).toHaveLength(1);
    expect(text(renderToStaticMarkup(cards[0].body))).toContain('Only the owner');
  });
  it('reads percent figures', () => expect(figureText(52.6, 'pct')).toBe('52.6%'));
});

const CHART = {
  id: 'i1', idea: 'ABC NOV 600 CE', session: '2026-11-06', time: '12:40', minutes: 15, average: 'EMA 9/20', verdict: 'Did not qualify', direction: 1,
  candles: [{time: 100, open: 1, high: 2, low: 1, close: 2, volume: 10}, {time: 200, open: 2, high: 3, low: 2, close: 3, volume: 10}],
  fast: {label: 'EMA 9', points: [{time: 100, value: 1}]}, slow: {label: 'EMA 20', points: [{time: 100, value: 2}]}, supertrends: [{id: 'st-7-3', label: 'Supertrend 7,3', points: [{time: 200, value: 1}]}],
  usual: [{time: 200, value: 8}], cross: {found: true, on_chart: true, time: 100, words: 'The fast line crossed above the slow line on the candle that closed at 10:30.'},
  gap: {found: true, minutes: 130, words: 'The crossing candle closed at 10:30; the recorded idea is at 12:40: 2 hours 10 minutes later. This is the gap to an idea the system already had, not how fast a live version of this setup would be.'},
  rules: [{label: 'Large volume', state: 'Failed', why: '1.20 x usual, needs 1.5'}], volume: {rule: 'on', volume: 1000, usual: 800, ratio: 1.25, min_ratio: 1.5, note: ''},
  levels: {basis: 'option premium', draw: false, entry: 12.5, stop: 9, targets: [15, 18]}, outcome: {outcome: 'Stopped', has_result: true, net_r: -1, net_rs: -2400, note: ''}, note: 'Recorded candles only, up to the idea time.',
};

describe('an idea chart', () => {
  it('marks the crossing candle and the last candle before the idea, in time order', () => {
    const view = chartView(CHART);
    expect(view.markers.map(m => m.time)).toEqual([100, 200]);
    expect(view.markers[0].text).toBe('Cross');
    expect(view.markers[0].shape).toBe('arrowUp');
    expect(chartView({...CHART, direction: -1}).markers[0].shape).toBe('arrowDown');
    expect(chartView({...CHART, cross: {found: false}}).markers.map(m => m.text)).toEqual(['Last before the idea']);
  });
  it('draws the two lines, each Supertrend and the usual volume on the volume pane', () => {
    const lines = chartView(CHART).overlays;
    expect(lines.map(o => o.id)).toEqual(['fast', 'slow', 'st-7-3', 'usual']);
    expect(lines.at(-1).scale).toBe('vol');
  });
  it('states an option level and never draws it on the underlying; a stock level is drawn', () => {
    expect(chartView(CHART).lines).toEqual([]);
    expect(levelsWords(CHART.levels)).toContain('(option premium)');
    const stock = chartView({...CHART, levels: {basis: 'stock price', draw: true, entry: 100, stop: 95, targets: [110]}});
    expect(stock.lines.map(l => l.title)).toEqual(['Entry', 'Stop', 'Target 1']);
  });
  it('says the volume with its usual', () => {
    expect(volumeWords(CHART.volume)).toContain('usual for that time of day 800: 1.25 times');
    expect(volumeWords({rule: 'off', volume: 0, usual: null, note: 'The volume rule is off.', unknown: ''})).toContain('The volume rule is off.');
  });
  it('words the gap as the gap to an existing idea, the rule that failed and the outcome', () => {
    const face = text(renderToStaticMarkup(<IdeaChartBody body={CHART} />));
    expect(face).toContain('2 hours 10 minutes later');
    expect(face).toContain('not how fast a live version');
    expect(face).toContain('Large volume');
    expect(face).toContain('Failed');
    expect(face).toContain('Stopped');
    expect(face).toContain('−1.00 R');
  });
  it('every idea of a run opens its chart, the ones that failed too; an older run says run again', () => {
    const view = {verdict: {}, tries: {}, robust: {}, charts: true, ideas: [{id: 'q', idea: 'Q', session: 'd', outcome: 'o', has_result: false}], near: [{id: 'f', idea: 'F', session: 'd', has_result: false, stopped_by: ['Large volume']}], winners: {in_range: false}};
    const opened = [];
    const cards = resultCards(view, id => opened.push(id));
    const html = id => renderToStaticMarkup(cards.find(c => c.id === id).body);
    expect(html('ideas')).toContain('setup-open-chart');
    expect(html('near')).toContain('Stopped by Large volume');
    expect(html('near')).toContain('setup-open-chart');
    const old = resultCards({...view, charts: undefined, near: undefined}, () => {});
    const oldHtml = renderToStaticMarkup(old.find(c => c.id === 'ideas').body);
    expect(oldHtml).not.toContain('setup-open-chart');
    expect(oldHtml).toContain('run it again');
  });
});
