// T-3197 (owner 7 Nov 2026): a research card shows how far the share has moved since the list, with or against its call,
// and where its level stands. Old code: nothing on the card said what happened after the list. SIMULATED service answers;
// every word and the phase come from the service.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {WatchlistItems, WatchlistResults} from '../components/dashboard/TomorrowWatchlist';
import {liveView, watchlistView} from '../lib/tomorrow-watchlist';

import {useWatchlistLive} from '../components/dashboard/useDashboardData';
import {useLiveQuery} from '../lib/use-live-query';

vi.mock('../lib/use-live-query', async importOriginal => ({
  ...await importOriginal(),
  useLiveQuery: vi.fn(),
}));

const LIVE = {state: 'LIVE', call: 'PE, bearish', pct: -1.2, since: 'since Fri close', word: 'with the call', price: 1747.5, at: 'at 10:20',
  note: '', triggers: [{level: 1749.5, state: 'crossed at 10:12'}]};
const PICK = {symbol: 'PIIND', plain: {direction: 'PE, bearish'}, live: {state: 'LIVE', note: 'Reading the live price', triggers: []}};
const BLOCK = {state: 'PAST', target_session: '2026-11-09', picks: [PICK]};
const answer = pick => ({target_session: '2026-11-09', picks: {PIIND: pick}});

describe('the live move on a research card', () => {
  it('says the move, the word, the price with its time and the level', () => {
    const [item] = watchlistView(BLOCK, answer(LIVE)).items;
    expect(item.live.line).toBe('−1.2 % since Fri close · with the call');
    expect([item.row.price, item.row.at]).toEqual(['₹1,747.50', 'at 10:20']);   // owner 12 Nov: one price line, the pick row's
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
  });
  it('a pick with no side says no call, with or without a figure', () => {
    expect(liveView({...LIVE, word: 'no call'}).line).toBe('−1.2 % since Fri close · no call');
    expect(liveView({state: 'WAITING', pct: null, note: 'Waits for Sun 8 Nov to open', word: 'no call', price: 100, at: 'Fri 6 Nov close', triggers: []}).line)
      .toBe('Waits for Sun 8 Nov to open · no call');
  });
  it('before the open it waits, with the last price and its session', () => {
    const v = liveView({state: 'WAITING', pct: null, note: 'Waits for Sun 8 Nov to open', word: '', price: 1459.3, at: 'Fri 6 Nov close', triggers: [{level: 1404.1, state: 'not reached yet'}]});
    expect(v.line).toBe('Waits for Sun 8 Nov to open');
    expect(v.triggers).toEqual(['Level 1,404.10: not reached yet']);
  });
  it('a closed list\'s result says its move against the call, with the session named', () => {
    const results = watchlistView({state: 'PAST', picks: [], results: {state: 'READY', summary: {text: 's'}, picks: [
      {symbol: 'PIIND', verdict: 'WORKED', verdict_word: 'Worked', verdict_text: 't', also: [], metrics: [],
        move: {call: 'PE, bearish', pct: -1.98, since: 'since Thu close', word: 'with the call', at: 'Fri 6 Nov close'}}]}}).results;
    expect(render(<WatchlistResults results={results} />)).toContain('PE, bearish · −2.0 % since Thu close · with the call · Fri 6 Nov close');
  });
});

it('Home can read stored stories for the upcoming list without enabling the Charts poll', () => {
  const upcoming = {...BLOCK, state: 'UPCOMING'};
  const served = answer({state: 'WAITING', news: [{title: 'New order announced', sentiment: 'Positive'}]});
  useLiveQuery.mockImplementation(({enabled}) => ({data: enabled ? served : undefined}));
  expect(useWatchlistLive(upcoming, 60_000)).toBeUndefined();
  const live = useWatchlistLive(upcoming, 60_000, {includeUpcoming: true});
  expect(watchlistView(upcoming, live).items[0].row.news[0].title).toBe('New order announced');
  expect(useWatchlistLive(undefined, 60_000, {includeUpcoming: true})).toBeUndefined();
  expect(useWatchlistLive(BLOCK, 60_000)).toBe(served);
});
