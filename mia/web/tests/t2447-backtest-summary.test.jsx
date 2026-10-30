// T-2447 (owner 30 Oct: Backtest "answer first"): the summary model over the existing reads (families, outside calls per
// month, day review) and the Idea families page order. Before it, the page opened on one card per family with no
// what-works / what-does-not answer, no exit named and no day story. Fixture reads (REPLAY / PAPER figures), no clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/useBacktest', () => ({useBacktestFamilies: () => globalThis.__families}));
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: () => ({data: undefined, isError: false, status: 'pending'})}));
vi.mock('@/hooks/useOutsideCalls', () => ({useOutsideCalls: () => globalThis.__outside}));
vi.mock('@/components/paper-ledger/PaperLedger', () => ({default: () => null}));
vi.mock('@/components/ui', () => ({
  Chip: ({children}) => <b>{children}</b>,
  PageLayout: ({cards}) => <div>{cards.map(c => <section key={c.id} data-card={c.id} data-urgency={c.urgency}>{c.title}{c.chip}{c.body}{c.full}</section>)}</div>,
}));

import {backtestSummary, exitLine, familyVerdicts, outsideSummary} from '../components/backtesting/backtest-summary';
import {dayStory} from '../components/backtesting/day-review';
import {BacktestFamilies} from '../components/backtesting/BacktestScreens';

const fam = (family, side, rs, certification = 'NOT_CERTIFIED', trades = 1000) => ({family, side, trades, cells: 4,
  expectancy_rs: rs, t1_rate: 0.5, from_session: '2016-10-18', to_session: '2026-10-01', certification, examples: {wins: [], losses: []}, by_regime: []});
const BODY = {
  state: 'OK', judged_exit: 'managed exit', run: {finished_at: '2026-10-29T17:29:53Z'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-29'}, basis: 'Replay data, not live results.',
  families: [fam('STAGED_BREAKOUT', 'CE', -287.3), fam('INTRADAY_BREAKOUT', 'CE', 42, 'CERTIFIED', 2400),
    fam('STAGED_BREAKDOWN', 'PE', 120.4), fam('INTRADAY_BREAKDOWN', 'PE', -12), fam('STAGED_BREAKOUT', 'PE', null)],
  closest_to_certified: {state: 'EMPTY', cells: [], thresholds: {}},
};
const side = (over = {}) => ({calls: 12, entered: 10, t1_first: 5, stop_first: 4, expired: 1, net_rupees_1_lot_total: 900,
  net_rupees_1_lot_average: 75, hit_rate_words: 'hit rate not shown: 10 decided, it needs at least 30', ...over});
const OUTSIDE = {status: 'OK', monthly: [{month: '2026-10', sources: [{source: 'Channel A', ...side()}],
  marketmind: {live: side({calls: 40, t1_first: 20, stop_first: 15, expired: 0, net_rupees_1_lot_total: -400, net_rupees_1_lot_average: -10,
    hit_rate_words: 'hit rate 57% of 35 decided'}), held: null}}]};

describe('what works and what does not', () => {
  const v = familyVerdicts(BODY);
  it('splits the tested families by their figure after costs, best first and worst first', () => {
    expect(v.works.map(r => r.title)).toEqual(['Staged breakdown · PE', 'Intraday breakout · CE']);
    expect(v.doesNot.map(r => r.title)).toEqual(['Staged breakout · CE', 'Intraday breakdown · PE']);
    expect(v).toMatchObject({untested: 1, total: 5, even: 0});
  });
  it('says each one in plain words with its certification state, never a code', () => {
    expect(v.works[1].text).toBe('Intraday breakout · CE: +₹42 per trade after costs over 2,400 trades · certified');
    expect(v.doesNot[0].text).toBe('Staged breakout · CE: −₹287 per trade after costs over 1,000 trades · not certified yet');
    expect(JSON.stringify([...v.works, ...v.doesNot].map(r => r.text))).not.toMatch(/[A-Z]{2,}_[A-Z]/);
  });
  it('an untested family is never counted as a loss', () => {
    expect(familyVerdicts({families: [fam('STAGED_BREAKOUT', 'PE', null)]})).toMatchObject({works: [], doesNot: [], untested: 1});
  });
});

describe('the exit the figures judge', () => {
  it('names the managed exit from the server, and says when it is not stated or older rules may differ', () => {
    expect(exitLine(BODY)).toBe('Figures judge the managed exit, after costs.');
    expect(exitLine({...BODY, judged_exit: undefined})).toBe('This answer does not say which exit the figures judge.');
    expect(exitLine({...BODY, state: 'OLDER_VERSION'})).toMatch(/now judge the managed exit; these figures were built for older rules/);
  });
});

describe('summary order and freshness', () => {
  it('current results: the answers first, how current last', () => {
    const s = backtestSummary({families: BODY, outside: OUTSIDE});
    expect(s.order).toEqual(['sum-works', 'sum-not', 'closest', 'sum-outside', 'version']);
    expect(s.fresh).toMatchObject({kind: 'current', text: 'Backtest results current through 29 Oct.', through: '29 Oct'});
    expect(s.fresh.rules).toBe('Built for the rules in force now.');
  });
  it('stale or older results: the freshness card comes first as act now', () => {
    const stale = backtestSummary({families: {...BODY, freshness: {state: 'STALE', stale: true, covered_through: '2026-10-27'}}});
    expect(stale.order[0]).toBe('version');
    expect(stale.urgency.version).toBe('act');
    expect(stale.fresh.text).toMatch(/^Backtest results are from 27 Oct/);
    const older = backtestSummary({families: {...BODY, state: 'OLDER_VERSION'}});
    expect(older.order[0]).toBe('version');
    expect(older.fresh.rules).toMatch(/older version of the rules/);
  });
  it('no answer when the results are unavailable (the page states the reason instead)', () => {
    expect(backtestSummary({families: {state: 'UNAVAILABLE', reason: 'x'}})).toBeNull();
  });
});

describe('outside calls this month', () => {
  it('each source next to MarketMind, then who made more per call, flagged when the sample is small', () => {
    const o = outsideSummary(OUTSIDE);
    expect(o.state).toBe('ok');
    expect(o.lines[0]).toBe('Outside: Channel A: 12 calls · hit rate not shown: 10 decided, it needs at least 30 · +₹900 after costs, 1 lot each');
    expect(o.lines[1]).toMatch(/^MarketMind ideas: 40 calls · hit rate 57% of 35 decided · −₹400/);
    expect(o.compare).toBe('More per call after costs this month: Outside: Channel A (+₹75 per call); fewer than 30 decided calls on a side, so this may be luck.');
  });
  it('states unavailable, empty and loading instead of guessing', () => {
    expect(outsideSummary(undefined).state).toBe('loading');
    expect(outsideSummary({status: 'UNAVAILABLE', reason: 'store unreadable'})).toMatchObject({state: 'na', reason: 'store unreadable'});
    expect(outsideSummary({status: 'OK', monthly: [{month: '2026-10', sources: [], marketmind: {live: side()}}]}).lines).toEqual(['No outside call this month.']);
    expect(outsideSummary({status: 'OK', monthly: [{month: '2026-10', sources: [{source: 'A', ...side({net_rupees_1_lot_average: null})}],
      marketmind: {live: side()}}]}).compare).toBe('Not enough priced calls on both sides to compare yet.');
  });
});

describe('the day as a story', () => {
  const card = (id, group, net, feedback = null) => ({idea_id: id, contract: `NIFTY ${id}`, family: 'STAGED_BREAKOUT', outcome: {group, net_rupees_1_lot: net}, feedback});
  const GROUPS = {target: 'Reached target 1', stop: 'Stopped out', other_exit: 'Closed without target or stop', open: 'Still open (carried)', not_triggered: 'Entry price never reached'};
  const cards = [...Array.from({length: 5}, (_, i) => card(`t${i}`, 'target', 500 + i * 100, {verdict: 'worked'})),
    ...Array.from({length: 4}, (_, i) => card(`s${i}`, 'stop', -300 - i * 50)),
    ...Array.from({length: 3}, (_, i) => card(`e${i}`, 'other_exit', i === 0 ? null : 20, {verdict: 'right_to_skip'}))];
  it('counts the cards by outcome in the service words, then net, best and worst', () => {
    const s = dayStory({status: 'OK', groups: GROUPS, cards, counts: {paper_net_rupees_1_lot: 1840}});
    expect(s.headline).toBe('12 cards: 5 reached target 1, 4 stopped out, 3 closed without target or stop.');
    expect(s.lines).toEqual(['Paper net of 11 priced cards: +₹1,840 after costs, 1 lot each.',
      'Best: NIFTY t4 (Staged breakout), +₹900.', 'Worst: NIFTY s3 (Staged breakout), −₹450.', '4 of 12 not marked by you yet.']);
  });
  it('an empty or unanswered day says so', () => {
    expect(dayStory({status: 'OK', cards: []}).headline).toBe('No cards were shown on this session.');
    expect(dayStory({status: 'UNAVAILABLE'})).toBeNull();
    expect(dayStory({status: 'OK', groups: GROUPS, cards: [card('x', 'open', null)], counts: {}}).lines[0]).toBe('No card priced on paper yet.');
  });
});

describe('Idea families page: answer first, details one click below', () => {
  const ids = html => [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
  it('opens on the summary cards; the family cards wait behind the toggle', () => {
    globalThis.__families = {data: BODY, isError: false, status: 'success'};
    globalThis.__outside = {data: OUTSIDE, isError: false};
    const html = renderToStaticMarkup(<BacktestFamilies />);
    expect(ids(html)).toEqual(['sum-works', 'sum-not', 'closest', 'sum-outside', 'version', 'how', 'details']);
    expect(html).toContain('Figures judge the managed exit, after costs.');
    expect(html).toContain('Show the detailed results (5 cards)');
    expect(html).not.toContain('data-family=');
  });
  it('?details=1 shows every family card under the summary', () => {
    const html = renderToStaticMarkup(<BacktestFamilies details />);
    expect(ids(html).slice(-5)).toEqual(['fam-STAGED_BREAKOUT-CE', 'fam-INTRADAY_BREAKOUT-CE', 'fam-STAGED_BREAKDOWN-PE', 'fam-INTRADAY_BREAKDOWN-PE', 'fam-STAGED_BREAKOUT-PE']);
  });
  it('a failed outside read is stated on its card, the rest still answers', () => {
    globalThis.__outside = {data: undefined, isError: true, error: new Error('HTTP 502')};
    const html = renderToStaticMarkup(<BacktestFamilies />);
    expect(ids(html)).toContain('sum-works');
  });
});
