// T-2341 (owner 29 Oct: "4 cards and one card with same details ... doesn't look to have changed since inception"): the
// Backtest › Idea families page model. One card per family, no card repeating another's figure; the last 20 sessions
// lead, the 60-session window, the long run and what the newest run added sit under it; the drawer adds the long run
// by market trend, the loss-filter effect and the real-option sample; Learn notes; replay + advisory labels stay.
// Fixture figures (REPLAY), no clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/useBacktest', () => ({useBacktestFamilies: () => globalThis.__families}));
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: () => ({data: undefined, isError: false, status: 'pending'})}));
vi.mock('@/hooks/useOutsideCalls', () => ({useOutsideCalls: () => ({data: undefined, isError: false})}));
vi.mock('@/components/paper-ledger/PaperLedger', () => ({default: () => null}));
vi.mock('@/components/ui', () => ({
  Chip: ({children}) => <b>{children}</b>,
  PageLayout: ({cards}) => <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.title}{c.chip}{c.body}{c.full}</section>)}</div>,
}));

import {familyCards, familyMeaning, howToRead, sinceLine} from '../components/backtesting/backtest-screens';
import {BacktestFamilies} from '../components/backtesting/BacktestScreens';
import {LEARN} from '../components/backtesting/teaching';

const fig = (trades, rs, extra = {}) => ({trades, expectancy_rs: rs, t1_rate: 0.44, sessions: 20, enough: true, ...extra});
const fam = (family, side, trades, rs, recent) => ({family, side, trades, cells: 48, expectancy_rs: rs, t1_rate: 0.58,
  from_session: '2016-10-18', to_session: '2026-10-01', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []},
  by_regime: [{regime: 'TREND_UP', trades: 20000, expectancy_rs: -210, t1_rate: 0.6}, {regime: 'RANGE', trades: 32175, expectancy_rs: -340, t1_rate: 0.57}],
  recent});
const RECENT = {
  last_20: fig(412, -150.4), last_60: fig(1190, -260.2, {sessions: 60}),
  since_previous_run: fig(21, -95, {enough: false, sessions: 1}),
  loss_filter: {sessions: 60, filtered_trades: 300, filtered_expectancy_rs: -420, old_rule: fig(1490, -292.6), kept: fig(1190, -260.2)},
  real_option: fig(120, 48, {enough: false}),
};
const BODY = {
  state: 'OK', run: {finished_at: '2026-10-29T17:29:53Z'}, freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-29'},
  basis: 'Modelled trades on the development sessions. Replay data, not live results.',
  recent: {state: 'OK', windows: {20: {sessions: 20, from_session: '2026-10-01', to_session: '2026-10-29'}, 60: {sessions: 60, from_session: '2026-08-04', to_session: '2026-10-29'}},
    previous_run: {covered_through: '2026-10-28', new_sessions: ['2026-10-29']}, basis: 'The last run\'s trades of every layer. Replay data, not live results.'},
  families: [fam('STAGED_BREAKOUT', 'CE', 52175, -287.34, RECENT),
    fam('STAGED_BREAKDOWN', 'PE', 47698, -179.44, {...RECENT, last_20: fig(380, 35), last_60: fig(1001, -12), since_previous_run: null, loss_filter: null, real_option: null})],
};
const FIGURE = /[−+]₹[\d,]+|\b\d[\d,]*\d trades\b/g;

describe('T-2341 Backtest families page model', () => {
  const {cards} = familyCards(BODY, () => '29 Oct, 23:00 IST');
  const [staged] = cards;
  const text = c => [c.value, ...c.lines.map(l => l.text), c.meaning].join(' · ');

  it('leads with the last 20 sessions and keeps the 60-session window and the long run under it', () => {
    expect(staged).toMatchObject({value: '−₹150', tone: 'loss', valueLabel: 'per trade after costs, last 20 sessions'});
    expect(staged.lines.map(l => l.id)).toEqual(['last20', 'last60', 'long', 'since']);
    expect(staged.lines[0].text).toBe('Last 20 sessions (1 Oct–29 Oct): 412 trades · Target 1 hit 44%');
    expect(staged.lines[1].text).toBe('Last 60 sessions (4 Aug–29 Oct): −₹260 per trade · 1,190 trades');
    expect(staged.lines[2].text).toMatch(/^Long run 2016–2026 \(development sessions\): −₹287 per trade · 52,175 trades/);
  });

  it('shows what the newest run added since the previous run, or says nothing new came', () => {
    expect(staged.lines[3].text).toBe('The newest run added 1 session (29 Oct): 21 trades, −₹95 each.');
    expect(cards[1].lines.at(-1).text).toBe('The newest run added 1 session (29 Oct): no trade of this family.');
    expect(sinceLine(null, {covered_through: '2026-10-29', new_sessions: []})).toBe('No new session since the previous run.');
    expect(sinceLine(null, {covered_through: null, new_sessions: []})).toBe('No earlier run to compare with yet.');
  });

  it('no figure repeats inside a card, and no card is a summary of the family cards', () => {
    for (const c of cards) {
      const figures = text(c).match(FIGURE);
      expect(new Set(figures).size, `${c.id}: ${figures}`).toBe(figures.length);
    }
    // T-2447: the family cards sit under the summary, opened by the details toggle (?details=1)
    const html = (globalThis.__families = {data: BODY, isError: false, status: 'success'}, renderToStaticMarkup(<BacktestFamilies details />));
    expect(html).not.toContain('data-card="expectancy"');   // the retired comparison card repeated every family figure
    expect([...html.matchAll(/data-card="(fam-[^"]+)"/g)].map(m => m[1])).toEqual(['fam-STAGED_BREAKOUT-CE', 'fam-STAGED_BREAKDOWN-PE']);
    const how = html.slice(html.indexOf('data-card="how"'), html.indexOf('data-card="details"'));
    expect(how.match(FIGURE)).toBeNull();
  });

  it('a plain "what this means" line compares recent with the long run and flags a small sample', () => {
    expect(staged.meaning).toBe('Still losing lately, but less than over the long run.');
    expect(cards[1].meaning).toBe('Doing better lately than its long-run loss.');
    expect(familyMeaning(fig(10, 20, {enough: false}), -5)).toContain('below the certification minimum');
    expect(familyMeaning(null, -5)).toBe('Lost money over the long run; the newest sessions show after the next nightly run.');
  });

  it('the drawer facts: long run by market trend, the loss-filter effect and the real-option sample', () => {
    expect(staged.regimes.map(r => r.text)).toEqual(['Trending up: −₹210 per trade · 20,000 trades', 'Sideways: −₹340 per trade · 32,175 trades']);
    expect(staged.lossFilter).toBe('Last 60 sessions: the loss filters held back 300 trades that would have made −₹420 each; without the filters the average would be −₹293 per trade.');
    expect(staged.realOption).toBe('120 trades on real option prices, +₹48 each · too few to judge.');
    expect(cards[1].lossFilter).toBe('Last 60 sessions: the loss filters held back no trade of this family.');
    expect(cards[1].realOption).toBe('No trade on real option prices yet.');
  });

  it('Learn notes come with the cards and the how-to card, and show only in Learn mode', () => {
    expect(staged.learn).toEqual([LEARN.recent]);
    expect(staged.learnDetail).toEqual([LEARN.regime, LEARN.lossFilter, LEARN.realOption]);
    expect(howToRead(BODY, {basis: BODY.basis}).learn).toEqual([LEARN.longRun]);
    globalThis.__families = {data: BODY, isError: false, status: 'success'};
    expect(renderToStaticMarkup(<BacktestFamilies />)).not.toContain('data-learn');   // Learn mode is off by default
  });

  it('keeps the replay and advisory labels; missing recent rows fall back to the long run and say why', () => {
    const how = howToRead({...BODY, recent: {state: 'UNAVAILABLE', reason: 'recent sessions unreadable (FileNotFoundError)'}}, {basis: BODY.basis});
    expect(how.lines.join(' ')).toContain('advisory (D-011)');
    expect(how.lines.join(' ')).toContain('Replay data, not live results');
    expect(how.recentNote).toBe('Recent sessions unavailable: recent sessions unreadable (FileNotFoundError).');
    const old = familyCards({...BODY, recent: {state: 'UNAVAILABLE'}}, () => '').cards[0];
    expect(old).toMatchObject({value: '−₹287', valueLabel: 'per trade after costs, long run'});
    expect(old.lines.map(l => l.id)).toEqual(['long']);
    expect(old.lossFilter).toBeNull();
  });
});
