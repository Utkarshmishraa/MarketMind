// T-3578 (14 Nov 2026 app review, relevance and clarity): Trades > Strategies off-market Greeks, Backtest switch states
// and a replay's evidence coverage. Fixed SIMULATED payloads shaped like the services' reads, static render, no pixels.
// Fails on the old code: off-market the Greeks showed figures from the last close with no word that they were not live;
// a switch read "On" beside its grade with no certified state; a finished replay said only "Done".
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/backtest', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {StrategyBody} = await import('../components/trades/strategies/StrategyCard.jsx');
const {closedGreeksWords, greekRows} = await import('../components/trades/strategies/strategy-words.js');
const {SwitchList, switchStates} = await import('../components/backtesting/StrategySwitches.jsx');
const {evidenceCoverage, recordedDaysCard, summariesOf} = await import('../components/backtesting/BacktestTestDayRuns.jsx');
const {DrawerProvider} = await import('../components/ui/Drawer.tsx');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();

describe('Trades > Strategies: Greeks off-market', () => {
  const LEGS = [{leg_key: 'PERSONAL_LEG:lc', transaction_side: 'BUY', instrument_type: 'OPTION', option_right: 'CE', strike: 25000,
    expiry: '2026-11-24', quantity: 75}];
  const markOf = underlying => ({state: 'ok', quality: underlying.quality, greeks_label: 'MODELLED', underlying,
    totals: {delta: 31.2, gamma: 0.0012, vega: 210.5, theta_session: -380.25, value: 4875, pnl: 375}, incomplete: {}});
  const strategy = mark => ({strategy_id: 's', source: 'PERSONAL', underlying: 'NIFTY', structure: 'LONG_CALL', legs: LEGS,
    math: {state: 'ok', payoff: {state: 'ok', net_premium: 4500, net: 'DEBIT', max_profit: 'UNLIMITED', max_loss: 4500, breakevens: [25060]},
      curve: [], mark, stress: {state: 'unavailable', reason: 'x'}, margin: {state: 'not_read', reason: 'x'}}});
  const CLOSED = markOf({price: 25050.5, quality: 'OFF_MARKET', kind: 'SPOT', at: '2026-11-13T15:29:59+05:30'});

  it('says live Greeks are unavailable and names the last close with its day; no Greek figure from the old close', () => {
    expect(closedGreeksWords(CLOSED)).toBe('Live Greeks unavailable while the market is closed · last close 25,050.5 13 Nov 2026');
    expect(greekRows(CLOSED).map(g => g.value)).toEqual(['Not live', 'Not live', 'Not live', 'Not live']);
    const html = renderToStaticMarkup(<StrategyBody strategy={strategy(CLOSED)} />);
    expect(html).toContain('data-testid="greeks-closed"');
    const t = text(html);
    expect(t).toContain('Live Greeks unavailable while the market is closed · last close 25,050.5 13 Nov 2026');
    expect(t).not.toMatch(/31\.2|0\.0012|210\.5|380\.25/);
  });

  it('in session the Greeks are figures and no closed line shows; a close without a time names no day', () => {
    const live = markOf({price: 25050, quality: 'LIVE', kind: 'SPOT', at: '2026-11-16T10:00:00+05:30'});
    expect(closedGreeksWords(live)).toBeNull();
    expect(renderToStaticMarkup(<StrategyBody strategy={strategy(live)} />)).not.toContain('greeks-closed');
    expect(greekRows(live)[0].value).toBe('31.2');
    expect(closedGreeksWords(markOf({price: 25050, quality: 'OFF_MARKET'}))).toBe('Live Greeks unavailable while the market is closed · last close 25,050');
  });
});

describe('Backtest: monitoring, evidence and certification are separate states', () => {
  const sw = (on) => ({name: 'strategy.MY_B', value: on, set_at: null});
  const ROWS = [
    {key: 'MY_B', kind: 'strategy', name: 'Beta setup', grade: 'NO EDGE', grade_word: 'No edge yet', on: true, priority: null, switch: sw(true), reason: null},
    {key: 'FLAG', kind: 'rule', name: 'Flag pole', grade: 'PROVEN', grade_word: 'Proven', on: false, priority: null, switch: null, reason: 'a research rule raises no alert'},
  ];

  it('an ON switch reads "Monitoring on" beside its evidence grade and "not certified", never as proven', () => {
    expect(switchStates(ROWS[0])).toMatchObject({monitoring: 'Monitoring on', evidence: 'Evidence: No edge yet', standing: 'Approved by you · not certified'});
    expect(switchStates(ROWS[1])).toMatchObject({monitoring: 'Not monitored', evidence: 'Evidence: Proven', standing: 'Not certified · not approved'});
    expect(switchStates({...ROWS[0], certified: true})).toMatchObject({standing: 'Certified · approved'});
    const html = renderToStaticMarkup(<SwitchList rows={ROWS} save={async () => {}} />);
    const t = text(html);
    expect(t).toContain('Monitoring on');
    expect(t).toContain('Evidence: No edge yet');
    expect(t).toContain('Approved by you · not certified');
    expect(t).toContain('Not certified · not approved');
    expect((html.match(/data-testid="switch-standing"/g) || []).length).toBe(2);
    expect(t).not.toMatch(/\bOn\b(?! )/);
  });
});

describe('Backtest > Test a day: a finished replay shows its evidence coverage', () => {
  const run = (id, session, state = 'DONE') => ({id, session, state, text: `${session} · finished`, canShow: false});
  const BODY = {runs: [], daily: [
    {run_id: 'r1', session: '2026-11-13', state: 'DONE', summary: {data_gaps: {split: {ASKED_TOO_EARLY: 2, NEVER_STREAMED: 179}}}},
    {run_id: 'r2', session: '2026-11-12', state: 'DONE', summary: {data_gaps: {split: {}}}},
    {run_id: 'r3', session: '2026-11-11', state: 'DONE', summary: {status: 'CLEAR'}}]};

  it('counts the gaps into complete or partial; a run without counts says not stated', () => {
    expect(evidenceCoverage(BODY.daily[0].summary)).toMatchObject({state: 'partial', word: 'Partial', early: 2, stream: 179, tick: 0});
    expect(evidenceCoverage(BODY.daily[1].summary)).toMatchObject({state: 'complete', word: 'Complete'});
    expect(evidenceCoverage(BODY.daily[2].summary)).toMatchObject({state: 'unknown', word: 'Not stated'});
    expect(evidenceCoverage({data_gaps: {split: {REAL_LOSS: 1}}}).state).toBe('partial');
  });

  it('beside Finished, on the card face: the coverage and the counts under it (not only in a tooltip)', () => {
    const card = recordedDaysCard([run('r1', '2026-11-13'), run('r2', '2026-11-12'), run('r3', '2026-11-11'), run('r4', '2026-11-10', 'NOT_RUN')],
      'TEST', summariesOf(BODY));
    const html = renderToStaticMarkup(<DrawerProvider>{card.body}</DrawerProvider>);
    const t = text(html.replace(/title="[^"]*"/g, ''));   // what is on the face, tooltips removed
    expect(t).toMatch(/Fri 13 Nov Finished Evidence coverage Partial Early · no stream · no tick 2 · 179 · 0/);
    expect(t).toMatch(/Thu 12 Nov Finished Evidence coverage Complete Early · no stream · no tick 0 · 0 · 0/);
    expect(t).toMatch(/Wed 11 Nov Finished Evidence coverage Not stated Tue 10 Nov Not run/);
    expect((html.match(/data-testid="test-day-coverage"/g) || []).length).toBe(3);
  });
});
