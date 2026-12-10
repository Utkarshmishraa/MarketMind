// T-4237 (owner 19 Nov 2026: 'when we get an idea on screen we see almost all the details but the chart snippet is missing,
// telling where and when the breakout or breakdown happened'): the signal chart snippet of an idea. The served `trigger`
// block (core/ideas/desk_view_trigger.py, pinned in core/ideas/tests/test_t4237_trigger_block.py) names the rule, the signal
// candle, the level, the lag and the late word; the page picks the candles around the signal, marks the signal candle,
// draws each level in its own pane and says in words what it could not show. Fails on the old code: the case had no
// signal card and no chart of where the breakout happened. SIMULATED candles and a fixed trigger; no pixels, no screenshots.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {LAYOUT} from '../lib/ui-layout.js';
import {paneLines, snippetRead, snippetWords} from '../components/chart/snippet-model.js';
import {spreadLabels} from '../lib/chart-scale';
import {snippetWindow} from '../lib/chart-candle-time';
import {SnippetWords} from '../components/chart/TriggerSnippet.jsx';
import {CARD_NAMES, caseCardIds, caseStrings, urgencyOf} from '../components/desk/case/case-model.js';
import {ideaCards} from '../components/desk/case/IdeaCase.jsx';
import {AlertRow} from '../components/alerts-global/AlertBox.jsx';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const SIGNAL_AT = '2026-11-09T10:15:00+05:30';
const SIGNAL_OPEN = Math.floor(Date.parse(SIGNAL_AT) / 1000) - 300;   // the candle that closed at 10:15 opened at 10:10
const candle = (time, close = 25300) => ({time, open: close - 2, high: close + 3, low: close - 4, close, volume: 100});
/** n 5-minute candles ending with the one whose open is `lastOpen` */
const series = (n, lastOpen) => Array.from({length: n}, (_, i) => candle(lastOpen - (n - 1 - i) * 300));

const TRIGGER = {
  rule: 'Index · Strong running trend',
  lines: {rule: 'Rule: Index · Strong running trend',
    signal: 'Signal 10:15 (5-minute close above 25,300) · alert 10:17, 2 min later · NIFTY 50 +0.4 %, option +3.1 % since the signal'},
  signal: {at: SIGNAL_AT, at_text: '10:15', candle_minutes: 5, level: 25300, direction: 'up', words: '5-minute close above 25,300'},
  alert: {at: '2026-11-09T10:17:00+05:30', at_text: '10:17', lag_s: 120, lag_text: '2 min later'},
  late: {word: 'Late', why: 'the price ran +6.2 % past the entry; chase limit 5 %'},
  levels: {broke: 25300, direction: 'up', invalidation: 25210, entry: 120.5, zone_high: 126.53, stop_now: 110, stop_initial: 101.25, targets: [140, 160, 180]},
  chart: {symbol: 'NIFTY', contract: 'NIFTY26N1025300CE', exchange: 'NFO', kind: 'OPTION', strike: 25300, option_type: 'CE', timeframe: '5minute'},
};

describe('what chart the snippet reads', () => {
  it('an option reads the contract with its underlying on top, at the candle length the rule used', () => {
    const spec = snippetRead(TRIGGER);
    expect(spec.pair.mode).toBe('pair');
    expect(spec.pair.underlying.symbol).toBe('NIFTY');
    expect(spec.view).toEqual({chartSymbol: 'NIFTY26N1025300CE', exchange: 'NFO'});
    expect(spec.timeframe).toBe('5minute');
    expect(spec.assumed).toBe(false);
  });

  it('a stock reads the stock alone; a rule with no stored candle length says the 5-minute candles are assumed', () => {
    const stock = {...TRIGGER, chart: {symbol: 'SBIN', contract: null, exchange: 'NSE', kind: 'EQUITY', timeframe: '15minute'}};
    const spec = snippetRead(stock);
    expect(spec.pair.mode).toBe('single');
    expect(spec.view.chartSymbol).toBe('SBIN');
    expect(spec.timeframe).toBe('15minute');
    const unknown = snippetRead({...TRIGGER, chart: {...TRIGGER.chart, timeframe: null}});
    expect(unknown.timeframe).toBe('5minute');
    expect(unknown.assumed).toBe(true);
  });

  it('a trigger that names nothing to chart reads nothing', () => {
    expect(snippetRead({chart: {symbol: null, contract: null}})).toBeNull();
    expect(snippetRead(null)).toBeNull();
  });
});

describe('which candles are drawn and which one is the signal', () => {
  it('draws the last 40 candles and marks the candle that closed at the signal time, now at the right', () => {
    const list = series(100, SIGNAL_OPEN + 10 * 300);   // the signal is 10 candles before the newest
    const w = snippetWindow(list, TRIGGER, 300);
    expect(w.candles).toHaveLength(LAYOUT.snippet.candles);
    expect(w.state).toBe('ok');
    expect(w.signalTime).toBe(SIGNAL_OPEN);
    expect(w.nowTime).toBe(list.at(-1).time);
  });

  it('widens back to the signal when it is older than the window, a few candles before it, never past the maximum', () => {
    const list = series(100, SIGNAL_OPEN + 60 * 300);   // 60 candles ago: outside the last 40
    const w = snippetWindow(list, TRIGGER, 300);
    expect(w.signalTime).toBe(SIGNAL_OPEN);
    expect(w.candles[0].time).toBe(SIGNAL_OPEN - LAYOUT.snippet.lead * 300);
    expect(w.candles.length).toBe(60 + LAYOUT.snippet.lead + 1);
    const far = snippetWindow(series(200, SIGNAL_OPEN + 150 * 300), TRIGGER, 300);   // too far back: the cap holds, no mark, says why
    expect(far.candles).toHaveLength(LAYOUT.snippet.candles);
    expect(far.state).toBe('no-signal');
    expect(far.why).toBe('the signal is further back than the candles drawn');
    expect(snippetWindow(series(20, SIGNAL_OPEN + 1e6), TRIGGER, 300).why).toBe('the signal is before the candles read (an earlier session)');
  });

  it('says why when the signal candle is missing and still draws the candles; says so when there are none', () => {
    const later = snippetWindow(series(20, SIGNAL_OPEN - 3600), TRIGGER, 300);
    expect(later.state).toBe('no-signal');
    expect(later.signalTime).toBeNull();
    expect(later.why).toBe('the signal is after the newest candle read');
    expect(later.candles).toHaveLength(20);
    const none = snippetWindow([], TRIGGER, 300);
    expect(none).toMatchObject({state: 'no-candles', why: 'no candles were read', candles: []});
    expect(snippetWindow(series(20, SIGNAL_OPEN), {signal: {at: null}}, 300).why).toBe('the signal time was not stored');
  });
});

describe('the lines of each pane', () => {
  it('by default only the five lines that matter: the key level on the underlying; entry, stop, T1, T2 on the option', () => {
    expect(paneLines(TRIGGER, 'underlying').map(l => l.id)).toEqual(['broke']);
    expect(paneLines(TRIGGER, 'underlying')[0].title).toBe('Broke above 25,300.00');
    expect(paneLines(TRIGGER, 'contract').map(l => l.id)).toEqual(['entry', 'stop', 't1', 't2']);
    expect(paneLines(TRIGGER, 'single').map(l => l.id)).toEqual(['broke', 'entry', 'stop', 't1', 't2']);
  });

  it('the one switch adds the rest: the entry zone, where the stop started, T3 and the invalidation', () => {
    const own = paneLines(TRIGGER, 'contract', true);
    expect(own.map(l => l.id)).toEqual(['entry', 'stop', 't1', 't2', 'zone', 'stop0', 't3']);
    expect(own.find(l => l.id === 'stop0').title).toBe('Stop at start 101.25');
    expect(paneLines(TRIGGER, 'underlying', true).map(l => l.id)).toEqual(['broke', 'invalidation']);
  });

  it('draws only what the idea stored: a missing target and a breakdown say so', () => {
    const lean = {...TRIGGER, levels: {broke: 25300, direction: 'down', entry: 120.5, stop_now: 101.25, stop_initial: 101.25, targets: []}};
    expect(paneLines(lean, 'contract', true).map(l => l.id)).toEqual(['entry', 'stop']);
    expect(paneLines(lean, 'underlying')[0].title).toBe('Broke below 25,300.00');
    expect(paneLines({}, 'contract')).toEqual([]);
  });
});

describe('line labels never overlap', () => {
  const GAP = LAYOUT.snippet.labelH;
  const apart = out => out.map(t => t.y).sort((a, b) => a - b).every((y, i, all) => !i || y - all[i - 1] >= GAP);

  it('lines at the same or nearly the same price get labels a full label apart', () => {
    const out = spreadLabels([{id: 'entry', y: 100}, {id: 'stop', y: 101}, {id: 't1', y: 100}, {id: 't2', y: 103}], {gap: GAP, min: GAP / 2, max: 280});
    expect(apart(out)).toBe(true);
    expect(out.map(t => t.id)).toEqual(['entry', 'stop', 't1', 't2']);
  });

  it('labels crowded at the bottom edge are pulled back up inside the chart, still apart', () => {
    const out = spreadLabels([{id: 'a', y: 270}, {id: 'b', y: 275}, {id: 'c', y: 279}], {gap: GAP, min: GAP / 2, max: 272});
    expect(apart(out)).toBe(true);
    expect(Math.max(...out.map(t => t.y))).toBeLessThanOrEqual(272);
  });

  it('labels already apart stay where their lines are', () => {
    const out = spreadLabels([{id: 'a', y: 40}, {id: 'b', y: 120}], {gap: GAP, min: 8, max: 280});
    expect(out.map(t => t.y)).toEqual([40, 120]);
  });
});

describe('the words under the chart and the cards that show them', () => {
  it('says the rule, the signal line and the late word with its reason, in plain words', () => {
    const html = renderToStaticMarkup(<SnippetWords trigger={TRIGGER} />);
    expect(html).toContain('Rule: Index · Strong running trend');
    expect(html).toContain('Signal 10:15 (5-minute close above 25,300) · alert 10:17, 2 min later');
    expect(html).toContain('data-testid="trigger-late"');
    expect(html).toContain('Late: the price ran +6.2 % past the entry; chase limit 5 %');
    expect(renderToStaticMarkup(<SnippetWords trigger={{...TRIGGER, late: null}} />)).not.toContain('trigger-late');
    expect(snippetWords(TRIGGER, '', 'a problem').problems).toEqual(['a problem']);
  });

  it('the case gets a Signal card right after the Decision, in the act-now band, only for an idea with a trigger', () => {
    const idea = {event_id: 'O1', idea_id: 'I-O1', trigger: TRIGGER, head: {label: 'Buy NIFTY'}, cards: [{id: 'decision', title: 'Decision'}]};
    expect(caseCardIds(idea).slice(0, 2)).toEqual(['decision', 'signal']);
    expect(caseCardIds({...idea, trigger: null})).not.toContain('signal');
    const card = ideaCards(idea, {now: Date.parse('2026-11-09T10:40:00+05:30')}).find(c => c.id === 'signal');
    expect(card.title).toBe(CARD_NAMES.signal);
    expect(card.urgency).toBe('act');
    expect(urgencyOf('signal', 'watch')).toBe('watch');   // never more urgent than the idea's own band
    expect(caseStrings(idea).filter(s => CODE.test(s))).toEqual([]);
    expect(caseStrings(idea)).toContain(TRIGGER.lines.signal);
  });

  it('an idea alert in the rail offers the signal behind its details, and reads nothing until they are opened', () => {
    const item = {id: 'i1', tier: 'dec', word: 'READY, VERIFIED', event: 'READY_VERIFIED', source: 'alert', kind: 'idea', actNow: true, contract: 'NIFTY 25300 CE',
      line: 'x', at: Date.parse('2026-11-09T04:47:00Z'), desk: true, focus: 'ev1'};
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><AlertRow item={item} now={Date.parse('2026-11-09T05:00:00Z')} readOnly /></QueryClientProvider>);
    expect(html).toContain('data-testid="alert-more"');
    expect(html).not.toContain('alert-signal');
    const trade = renderToStaticMarkup(<AlertRow item={{...item, id: 't1', kind: 'trade', desk: false, trade: '/trades?trade=P1', focus: undefined}} now={Date.parse('2026-11-09T05:00:00Z')} readOnly />);
    expect(trade).not.toContain('data-testid="alert-more"');
  });
});
