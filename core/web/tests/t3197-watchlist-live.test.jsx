// T-3197 (owner 7 Nov 2026): a research card shows how far the share has moved since the list, with or against its call,
// and where its level stands. Old code: nothing on the card said what happened after the list. SIMULATED service answers;
// every word and the phase come from the service.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {WatchlistItems, WatchlistResults} from '../components/dashboard/TomorrowWatchlist';
import {liveView, watchlistView} from '../lib/tomorrow-watchlist.js';
import {dayLines, signalMoveLine} from '../components/backtesting/MyStrategyCards';

const LIVE = {state: 'LIVE', call: 'PE, bearish', pct: -1.2, since: 'since Fri close', word: 'with the call', price: 1747.5, at: 'at 10:20',
  note: '', triggers: [{level: 1749.5, state: 'crossed at 10:12'}]};
const PICK = {symbol: 'PIIND', plain: {direction: 'PE, bearish'}, live: {state: 'LIVE', note: 'Reading the live price', triggers: []}};
const BLOCK = {state: 'PAST', target_session: '2026-11-09', picks: [PICK]};
const answer = pick => ({target_session: '2026-11-09', picks: {PIIND: pick}});

describe('the live move on a research card', () => {
  it('says the move, the word, the price with its time and the level', () => {
    const [item] = watchlistView(BLOCK, answer(LIVE)).items;
    expect(item.live.line).toBe('−1.2 % since Fri close · with the call');
    expect(item.live.price).toBe('Price 1,747.50, at 10:20');
    expect(item.live.triggers).toEqual(['Level 1,749.50: crossed at 10:12']);
    const html = render(<WatchlistItems items={[item]} />);
    expect(html).toContain('−1.2 % since Fri close · with the call');
    expect(html).toContain('Level 1,749.50: crossed at 10:12');
  });
  it('a rise carries its sign and the word against', () => {
    const {line} = liveView({...LIVE, pct: 0.8, word: 'against the call'});
    expect(line).toBe('+0.8 % since Fri close · against the call');
  });
  it('shows the plan\'s answer until the live read answers, and ignores a live read of another list', () => {
    expect(watchlistView(BLOCK).items[0].live.line).toBe('Reading the live price');
    const other = {target_session: '2026-11-06', picks: {PIIND: LIVE}};
    expect(watchlistView(BLOCK, other).items[0].live.line).toBe('Reading the live price');
  });
  it('says so instead of a number when there is no quote', () => {
    const v = liveView({state: 'LIVE', call: 'PE, bearish', pct: null, price: null, note: 'Only a delayed quote (at 10:02), so no figure here.', word: '', triggers: []});
    expect(v.line).toBe('Only a delayed quote (at 10:02), so no figure here.');
    expect(v.price).toBe('');
  });
  it('a pick with no side says no call, with or without a figure', () => {
    expect(liveView({...LIVE, word: 'no call'}).line).toBe('−1.2 % since Fri close · no call');
    expect(liveView({state: 'WAITING', pct: null, note: 'Waits for Sun 8 Nov to open', word: 'no call', price: 100, at: 'Fri 6 Nov close', triggers: []}).line)
      .toBe('Waits for Sun 8 Nov to open · no call');
  });
  it('before the open it waits, with the last price and its session', () => {
    const v = liveView({state: 'WAITING', pct: null, note: 'Waits for Sun 8 Nov to open', word: '', price: 1459.3, at: 'Fri 6 Nov close', triggers: [{level: 1404.1, state: 'not reached yet'}]});
    expect(v.line).toBe('Waits for Sun 8 Nov to open');
    expect(v.price).toBe('Price 1,459.30, Fri 6 Nov close');
    expect(v.triggers).toEqual(['Level 1,404.10: not reached yet']);
  });
  it('a closed list\'s result says its move against the call, with the session named', () => {
    const results = watchlistView({state: 'PAST', picks: [], results: {state: 'READY', summary: {text: 's'}, picks: [
      {symbol: 'PIIND', verdict: 'WORKED', verdict_word: 'Worked', verdict_text: 't', also: [], metrics: [],
        move: {call: 'PE, bearish', pct: -1.98, since: 'since Thu close', word: 'with the call', at: 'Fri 6 Nov close'}}]}}).results;
    expect(render(<WatchlistResults results={results} />)).toContain('PE, bearish · −2.0 % since Thu close · with the call · Fri 6 Nov close');
  });
});

describe('the My strategy day card', () => {
  const SIGNAL = {tradingsymbol: 'SIMCO26NOV1000PE', symbol: 'SIMCO', entry: 100, exit: 112, exit_at: '2026-11-06T13:05:00+05:30', taken: false, owner: []};
  it('says a signal\'s move on its contract against its call, with the time and the session', () => {
    const line = signalMoveLine(SIGNAL, 'Fri 6 Nov');
    expect(line).toContain('SIMCO · PE, bearish · +12.0 % on the contract, entry 100.00 to exit 112.00 · with the call · exit 13:05, Fri 6 Nov.');
    expect(signalMoveLine({...SIGNAL, exit: 90}, 'Fri 6 Nov')).toContain('−10.0 % on the contract');
    expect(signalMoveLine({...SIGNAL, exit: 90}, 'Fri 6 Nov')).toContain('against the call');
  });
  it('says no call without a contract side, and no figure without an exit', () => {
    expect(signalMoveLine({symbol: 'SIMCO', tradingsymbol: 'SIMCO'}, 'x')).toBe('SIMCO: no call.');
    expect(signalMoveLine({...SIGNAL, exit: null}, 'x')).toContain('no entry and exit recorded, so no figure');
  });
  it('the day card carries the line', () => {
    const day = {session: '2026-11-06', sides: {}, strategies: [{name: 'A', signals: [SIGNAL], taken: 0, missed: 1}], caught_only_by: {}, overlap: {}, owner_not_signalled: []};
    expect(dayLines(day).join(' ')).toContain('SIMCO · PE, bearish · +12.0 %');
  });
});
