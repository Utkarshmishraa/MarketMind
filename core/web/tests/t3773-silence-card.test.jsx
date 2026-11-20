// T-3773 (owner roadmap phase 1): the silence card. When nothing can be taken now, the Ideas page's Act now says
// "Nothing qualifies right now" with the time it was true and names what would change it (served by
// core/ideas/desk_view_silence.py). Old behaviour: the empty Act now band read "Nothing to act on now." and named nothing.
// Fixed SIMULATED bodies, a fixed clock; behaviour, not pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import {silenceView} from '../components/desk/desk-view-model';
import {silenceFor} from '../components/desk/kinds';

const NOW = Date.parse('2026-11-09T10:40:00+05:30');
const SILENCE = {title: 'Nothing qualifies right now', as_of: '2026-11-09T05:00:00+00:00',
  changes: [{kind: 'price', text: 'INFY above 1,512.50 reaches its level (0.6% away)'},
    {kind: 'check', text: 'INFY NOV 1500 CE (SIMULATED): waiting for the backtest'},
    {kind: 'time', text: 'Market closes at 15:30'}],
  none_named: null, basis: 'The scanner\'s nearest levels, the checks the ideas on watch still wait for, and the session times. Not a recommendation.'};
const watchRow = {key: 'idea:W1', band: 'watch', group: 'stock_option', label: 'Buy INFY NOV 1500 CE (SIMULATED)', status: 'Watch',
  numbers: [], why: 'waiting for the backtest', at: null, kind: 'idea'};
const body = extra => ({view: 'desk', version: 'v1', parts: {ideas: {state: 'ok'}}, kpis: [], rows: [watchRow], ...extra});
const client = () => new QueryClient({defaultOptions: {queries: {retry: false}}});
const page = props => render(<QueryClientProvider client={client()}><DeskScreen now={NOW} {...props} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

describe('T-4308 item 1: the silence card follows the chosen kind', () => {
  const idx = {kind: 'level', text: 'NIFTY 50: a candle closing above 25,514.30 reaches its level'};
  const stock = {kind: 'price', text: 'INFY above 1,512.50 reaches its level (0.6% away)'};
  const both = {title: 'Nothing qualifies right now', changes: [idx, stock], none_named: null};
  it('index lines show under Index options and All only', () => {
    expect(silenceFor(both, 'all')).toBe(both);
    expect(silenceFor(both, 'index_options')).toBe(both);
    expect(silenceFor(both, 'stocks').changes).toEqual([stock]);
  });
  it('a kind left with no line says so in words', () => {
    const only = silenceFor({...both, changes: [idx]}, 'strategies');
    expect(only.changes).toEqual([]);
    expect(only.none_named).toMatch(/^No levels are named for this kind/);
    expect(silenceFor(null, 'stocks')).toBeNull();
  });
});

describe('the silence card', () => {
  it('reads the served card: its title, the as-of time and what would change it, in order', () => {
    const v = silenceView(body({silence: SILENCE}));
    expect(v.title).toBe('Nothing qualifies right now');
    expect(v.asOf).toBe('as of 10:30');
    expect(v.lines.map(l => l.kind)).toEqual(['price', 'check', 'time']);
    expect(silenceView(body({silence: null}))).toBeNull();
    expect(silenceView(body({silence: {...SILENCE, changes: [], none_named: 'No level, check or time is near enough to name yet'}})).empty)
      .toBe('No level, check or time is near enough to name yet');
  });
  it('replaces the empty Act now line on the live page and names what would change it', () => {
    const t = text(page({body: body({silence: SILENCE})}));
    expect(t).toMatch(/Nothing qualifies right now · as of 10:30 What would change it: INFY above 1,512.50 reaches its level \(0.6% away\)/);
    expect(t).toMatch(/Market closes at 15:30/);
    expect(t).not.toMatch(/Nothing to act on now/);
  });
  it('a build with no silence card keeps the plain empty line; a replay never shows it', () => {
    expect(text(page({body: body({silence: null})}))).toMatch(/Nothing to act on now/);
    const replay = text(page({body: body({silence: SILENCE}), mode: {kind: 'replay', day: '2026-11-06'}}));
    expect(replay).not.toMatch(/Nothing qualifies right now/);
  });
});
