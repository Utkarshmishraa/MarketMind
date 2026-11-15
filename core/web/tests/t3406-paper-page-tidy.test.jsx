// T-3406 (T-3404 review 12 Nov 2026): Research › Paper tidy. A My strategy setup by its own name (the server's
// family_names), never its register id ('My stock ema 9 20 45 hold 2 sessions'); other families through the plain-words
// map ('Intraday 44ema pullback' -> '44 EMA pullback (intraday)'); 'What each check adds' in a trader's words (was
// 'group derivatives', 'loss filter cost share'); the short Target 1 tile label (the long one was cut off); the page
// banner's ALL-CAPS source label not repeated on every card. Fixture bodies only; fails on the old code.
import {describe, expect, it} from 'vitest';
import {paperTodayView} from '../components/paper-ledger/paper-today';
import {checkName, confirmationRows} from '../components/paper-ledger/performance-model';
import {HIT_LABEL, paperKpis, withoutPageLabel} from '../components/paper-ledger/paper-board';
import {familyName} from '../components/backtesting/model';
import {simulationLabel} from '../components/paper-ledger/model';

const row = (family, over = {}) => ({idea_id: `${family}-1`, state: 'closed', symbol: 'SIMSTOCK', label: 'SIMSTOCK NOV 100 CE', family, kind: 'OPTION',
  side: 'BUY', entry: 10, entry_at: '2026-11-12T10:00:00+05:30', exit: {price: 11, at: '2026-11-12T11:00:00+05:30', type: 'TIME_EXIT'},
  result: {net_rupees: 100, net_r: 0.1, cost_basis: 'AFTER_COSTS'}, ...over});
const body = (rows, names) => ({status: 'OK', session: '2026-11-12', is_today: false, in_session: false, counts: {closed: rows.length},
  closed: {count: rows.length, priced: rows.length, net_rupees: 200, net_r: 0.2}, rows, ...(names ? {family_names: names} : {})});

describe('T-3406 setup names', () => {
  it('a My strategy group is titled by its setup name from the server', () => {
    const v = paperTodayView(body([row('MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS'), row('BREAKOUT')],
      {MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS: 'Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions'}));
    const titles = v.groups.map(g => g.title);
    expect(titles).toContain('Stock EMA 9/20 cross, 45 min breakout, monthly for 2 sessions');
    expect(titles).toContain('Breakout');
    expect(titles.join(' ')).not.toMatch(/ema 9 20 45/);
  });
  it('a family with no server name reads in plain words, EMA kept', () => {
    expect(familyName('INTRADAY_44EMA_PULLBACK')).toBe('44 EMA pullback (intraday)');
    expect(familyName('STAGED_BREAKOUT')).toBe('Staged breakout');
    expect(familyName('PULLBACK')).toBe('Pullback');
  });
});

describe("T-3406 'What each check adds' in words", () => {
  it('names each stamped check for a trader, never the code', () => {
    const part = n => ({n, mean_net_r: null, sample: 'too few to judge'});
    const inc = ['group:derivatives', 'loss_filter:cost_share', 'backtest_gate', 'intraday_regime', 'group:execution', 'group:new_thing']
      .map(c => ({family: 'ALL', confirmation: c, base: part(10), passed: part(5), failed: part(5), delta_mean_net_r: null}));
    const titles = confirmationRows({blocks: {PAPER_LIVE: {incremental: inc}}}).map(r => r.title);
    expect(titles).toEqual(['Options data agrees', 'Costs a small share (loss filter)', 'Backtest check passed',
      "Today's market type agrees", 'Good spread and liquidity', 'New thing']);
    expect(titles.join(' ')).not.toMatch(/group |loss filter cost|backtest gate|_/);
    expect(checkName('market_now')).toBe('Market moving the same way');
  });
});

describe('T-3406 tiles and the repeated banner', () => {
  it('the Target 1 tile has a short label; the full sentence is its help', () => {
    const live = {status: 'OK', recent: {weeks: 4, net_rupees_1_lot_total: -100, priced: 1, calls: 1, score: {status: 'OK', hit_rate: 0.37, break_even_after_costs: 0.61}}};
    const hit = paperKpis({live, replay: {status: 'OK', cells: []}}).find(k => k.id === 'hit');
    expect(hit.label).toBe(HIT_LABEL);
    expect(HIT_LABEL.length).toBeLessThanOrEqual(16);
    expect(hit.help).toMatch(/target 1 before the stop/);
  });
  it("a card under the page's own source label carries none of its own; a card from another source keeps it", () => {
    const page = simulationLabel('LIVE');
    const out = withoutPageLabel([{id: 'a', provenance: page}, {id: 'b', provenance: 'HISTORICAL REPLAY'}, {id: 'c'}], page);
    expect(out.map(c => c.provenance)).toEqual([undefined, 'HISTORICAL REPLAY', undefined]);
  });
});
