// UI refinement spec of 16 Nov 2026, work package 3, part 2: the rows of Trades and Research left after part 1. Each case
// fails on the old code. Fixed SIMULATED data, no pixels, no network.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const P = vi.hoisted(() => ({matrix: {isPending: true, data: undefined}, summary: {isPending: true, data: undefined}}));
vi.mock('@/hooks/usePerformance', () => ({usePerformance: () => P.matrix, useResearchSummary: () => P.summary}));
vi.mock('react', async (orig) => ({...(await orig()), useState: init => [typeof init === 'function' ? init() : init, () => {}]}));

const {usePerformanceCards} = await import('../components/paper-ledger/Performance.jsx');
const {extraKpis} = await import('../components/trades/trades-extras.js');
const {priceLadder} = await import('../components/trades/price-ladder.js');
const {phoneOrder, tradesCards, POSITION_HELP} = await import('../components/trades/TradesPage.jsx');
const {strategyKpis} = await import('../components/trades/strategies/StrategiesView.jsx');
const {countedLines} = await import('../components/trades/history/DayAndAlerts.jsx');
const {executionPattern} = await import('../components/trades/execution.js');
const {runLine} = await import('../components/backtesting/view-model.js');
const {optionLaneModel} = await import('../components/backtesting/option-lane.js');
const {startingWords} = await import('../components/backtesting/SetupTest.jsx');
const {recordedDaysCard} = await import('../components/backtesting/BacktestTestDayRuns.jsx');
const {summaryFacts} = await import('../components/paper-ledger/paper-today.js').then(m => ({summaryFacts: m.paperTodayView}));

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('RP3: the Performance cards leave "Loading" once the read answers', () => {
  it('pending says loading; an answer replaces it on both cards', () => {
    P.matrix = {isPending: true, data: undefined};
    let [matrix, checks] = usePerformanceCards();
    expect(text(renderToStaticMarkup(matrix.body))).toContain('Loading performance');
    expect(text(renderToStaticMarkup(checks.body))).toBe('Loading…');
    P.matrix = {isPending: false, data: {status: 'OK', by_type: [], confirmation: [], blocks: {}}};
    [matrix, checks] = usePerformanceCards();
    expect(text(renderToStaticMarkup(matrix.body))).not.toMatch(/Loading/);
    expect(text(renderToStaticMarkup(checks.body))).not.toMatch(/Loading/);
  });
});

describe('TO4 / TO7 / TO8 / TO12 / TO13: Trades › Open', () => {
  it('Given back keeps its tile and says ₹0 when no best point was recorded, never "Not available"', () => {
    const g = extraKpis({notes: {state: 'ok', given_back: null, best: null}}).find(k => k.id === 'givenback');
    expect(g).toMatchObject({value: '₹0', change: 'no best point today', reason: undefined});
  });
  it('one "how to read this" on the Position now card', () => {
    const [card] = tradesCards({view: {parts: {}}, selected: {kind: 'open', row: {id: 'p'}}, now: 0});
    expect(card).toMatchObject({id: 'trade', help: POSITION_HELP});
  });
  it('levels at the same price are one rung, the stop first; milestones are their own kind', () => {
    const lad = priceLadder({side: 'BUY', entry: 100, qty: 50, lots: 1, stop: 125.25, now: {price: 130},
      file: {targets: [{n: 1, price: 140}, {n: 2, price: 125.25}], profit_steps: {steps: [{label: '+₹2,500 / lot', premium: 150, net_per_lot: 2500}]}}});
    expect(lad.rungs.filter(r => !r.missing).map(r => r.label)).toEqual(['+₹2,500 / lot', 'Target 1', 'Now', 'Stop = Target 2', 'Entry']);
  });
  it('the advisory lines are the first card, act now', () => {
    const cards = tradesCards({view: {parts: {notes: {state: 'ok', advisories: ['Re-entry after a loss within 15 min']}}}, selected: null, now: 0});
    expect(cards[0]).toMatchObject({id: 'advisories', urgency: 'act'});
  });
  it('the phone strip leads with P&L, the day after charges (T-4300), Today, Open P&L; Won / lost follows', () => {
    const ids = phoneOrder(['week', 'givenback', 'today', 'wonlost', 'm2m', 'after', 'open', 'room'].map(id => ({id}))).map(k => k.id);
    expect(ids.slice(0, 5)).toEqual(['today', 'after', 'm2m', 'open', 'wonlost']);
  });
});

describe('TS5: the Strategies strip, served figures only', () => {
  it('counts, the book move and worst change; one account\'s margin, never a sum', () => {
    const k = Object.fromEntries(strategyKpis({strategies: [{}], single_legs: [{}, {}], suggestions: [{}]},
      {greeks: {total: {delta_rupees_1pct: -1200}}, stress: {worst: {change: -40000, what: 'index −3 %'}}, margin: {b: {state: 'ok', margin: 90000}}}).map(x => [x.id, x]));
    // T-3931: the suggested grouping is counted with the grouped strategy and the two single legs
    expect([k.strategies.value, k.waiting.value, k.delta.value, k.worst.value, k.margin.value]).toEqual(['4', '1', '−₹1,200', '−₹40,000', '₹90,000']);
    expect(strategyKpis(null, null).find(x => x.id === 'margin').reason).toBe('Portfolio risk not read yet');
  });
});

describe('TH3 / TH5: Trades › History', () => {
  it('repeated overlap lines are counted once each', () => {
    expect(countedLines(['NIFTY', 'NIFTY', 'NIFTY', 'PAGEIND'])).toEqual(['NIFTY ×3', 'PAGEIND']);
  });
  it('the range\'s exit pattern is fact tiles from the summary\'s fields', () => {
    const p = executionPattern({cut_s: 30, exits: 261, waited_over_cut: 19, text: 'Exits that waited…',
      bands: [{band: 'THIN', exits: 8, waited_over_cut: 4, median_wait_s: 35}]});
    expect(p.tiles.map(t => [t.label, t.value])).toEqual([['Slow exits (over 30 s)', '19 of 261'], ['Thin contracts', '4 of 8 slow']]);
  });
});

describe('RR8 / RT3 / RT5 / RT7: Research words', () => {
  it('the run line says the rebuild and the rules\' day in words', () => {
    const l = runLine({backtest: {state: 'OK', rebuilding: true, freshness: {state: 'CURRENT'}, finished_at: '2026-11-16T06:07:00+05:30'},
      research: {state: 'OK', built_at: '2026-11-13T20:00:00+05:30', waiting: 116}}, Date.parse('2026-11-16T20:00:00+05:30'));
    expect(l.text).toBe('Results are being rebuilt (last built Mon 16 Nov 06:07) · rules last run Fri 13 Nov (116 run next night)');
  });
  it('the lane verdict says what passed; the starting values in plain words', () => {
    const v = optionLaneModel({state: 'RAN', result: 'PASS', expected: 252, reached: 252, missed: 0, refused: {LIQUIDITY: 224}, alerts_sent: 28, delay_s: {}});
    expect(v.result).toBe('Lane check passed');
    expect(v.resultTitle).toContain('224 were refused by a check');
    expect(startingWords("Starting values: the owner's sentence and house values, not tuned or validated.")).toBe('Starting values: your defaults, not tested.');
  });
  it('a runnable recorded day has its own Run button in its row', () => {
    const card = recordedDaysCard([{id: 'r1', session: '2026-11-13', state: 'NOT_RUN'}], 'TEST', {}, {can: s => s === '2026-11-13', run: () => {}, busy: false});
    expect(renderToStaticMarkup(card.body)).toContain('data-testid="test-day-run" data-session="2026-11-13"');
  });
});

describe('RP8: no open row without a figure', () => {
  it('an unpriced open count adds no "Open now" fact', () => {
    const v = summaryFacts({session: '2026-11-16', rows: [], counts: {in_trade: 2, closed: 0}, closed: {count: 0}, open: {count: 2, priced: 0}});
    expect(JSON.stringify(v.facts || [])).not.toContain('Open now');
  });
});
