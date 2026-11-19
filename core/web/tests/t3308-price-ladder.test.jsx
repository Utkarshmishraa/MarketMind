// T-3308 (owner 12 Nov 2026: "Trades page earlier had a box with target and stoploss layout, I want that back. Also so
// much text on open position, make it look more informative"): the open file's Targets & stop price ladder from the open
// row (price-ladder.js) and the open file as figures: tiles, the money at the stop with a trade R bar, plan and GTT chips,
// events and how the money is counted folded. Fixed SIMULATED rows, fixed clock; behaviour, not layout.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {priceLadder, rGauge} from '../components/trades/price-ladder.js';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {OpenFile} = await import('../components/trades/TradeFile.jsx');
const {planChips} = await import('../components/trades/OpenFacts.jsx');

const NOW = Date.parse('2026-11-06T11:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const ROW = {id: 'o1', name: 'Nifty Nov 24500 call (simulated)', symbol: 'NIFTY26N1124500CE', underlying: 'NIFTY', side: 'BUY', qty: 150, lots: 2,
  entry: 100, now: {price: 110, at: '2026-11-06T10:59:00+05:30', word: 'live'}, pnl: 1500, pnl_pct: 10, stop: 92, target: 120,
  opened_at: '2026-11-06T09:40:00+05:30', word: 'hold', risk: {state: 'at_risk', value: 1350, text: '₹1,350 to stop', r_now: 0.8},
  file: {targets: [{n: 1, price: 105, hit_at: '2026-11-06T10:05:00+05:30'}, {n: 2, price: 120, hit_at: null}],
    stop_moves: [{from: 90, to: 92, at: '2026-11-06T10:10:00+05:30', who: 'you'}],
    profit_steps: {steps: [{label: 'T1', kind: 'TARGET', premium: 105, net_per_lot: 310, underlying_approx: 24512.4},
      {label: '+₹1,000 / lot', kind: 'RUPEES', premium: 114.5, net_per_lot: 1003.2, underlying_approx: 24530.1}], underlying_label: 'approx.'},
    time: {mis_applies: true, mis_square_off_at: '2026-11-06T15:20:00+05:30', minutes_to_plan_exit: 42.4, expires_today: true,
      expiry_note: 'EXPIRES TODAY: settles at the close'},
    gtt: null, state_line: 'Holding above the stop; T1 reached', partial: 'held 1 of 3 lots',
    events: [{type: 'OPENED', at: '2026-11-06T09:40:00+05:30', price: 100, summary: null}]}};

describe('priceLadder: the open position\'s Targets & stop ladder', () => {
  it('orders the rungs highest price first, the unset target slot beyond the set ones, the stop at the bottom', () => {
    const lad = priceLadder(ROW);
    expect(lad.rungs.map(r => r.key)).toEqual(['t3', 't2', 'step-+₹1,000 / lot', 'now', 't1', 'entry', 'stop']);
    expect(lad.rungs.map(r => r.kind)).toEqual(['target', 'target', 'step', 'now', 'target', 'entry', 'stop']);
  });
  it('says each level in rupees from your entry for the whole position and per lot, the entry itself has none', () => {
    const by = Object.fromEntries(priceLadder(ROW).rungs.map(r => [r.key, r]));
    expect([by.t2.rupees, by.t2.perLot]).toEqual([3000, 1500]);   // (120 - 100) x 150 qty, x 75 a lot (150 qty / 2 lots)
    expect([by.now.rupees, by.now.perLot]).toEqual([1500, 750]);
    expect([by.stop.rupees, by.stop.perLot]).toEqual([-1200, -600]);
    expect([by.entry.rupees, by.entry.perLot]).toEqual([null, null]);
    expect(priceLadder({...ROW, file: {...ROW.file, lot_size: 50}}).rungs.find(r => r.key === 't2').perLot).toBe(1000);   // the exchange lot wins
  });
  it('folds the profit steps into the rungs: net per lot after charges and the underlying level', () => {
    const by = Object.fromEntries(priceLadder(ROW).rungs.map(r => [r.key, r]));
    expect([by.t1.netPerLot, by.t1.underlyingAt]).toEqual([310, 24512.4]);
    expect(by['step-+₹1,000 / lot']).toMatchObject({price: 114.5, netPerLot: 1003.2, underlyingAt: 24530.1});
    expect(by.t2.netPerLot).toBeNull();
    expect(priceLadder(ROW).underlying).toBe('NIFTY');
    expect(priceLadder({...ROW, file: {...ROW.file, profit_steps: null}}).underlying).toBeNull();
  });
  it('marks a reached target with its time; one still to come has none; the stop carries its last move', () => {
    const by = Object.fromEntries(priceLadder(ROW).rungs.map(r => [r.key, r]));
    expect(by.t1.reachedAt).toBe('2026-11-06T10:05:00+05:30');
    expect(by.t2.reachedAt).toBeNull();
    expect(by.stop.moved).toMatchObject({from: 90, to: 92});
  });
  it('a value the row does not have is a missing rung, never an invented number', () => {
    const lad = priceLadder({side: 'BUY', qty: 75, file: {}});
    expect(lad.rungs.map(r => [r.key, r.missing])).toEqual([['t3', true], ['t2', true], ['t1', true], ['now', true], ['entry', true], ['stop', true]]);
    expect(lad.rungs.every(r => r.price === null && r.rupees === null && r.perLot === null)).toBe(true);
    // with no entry the priced rungs keep their price but say no rupees; with no lot size no per-lot figure
    const noEntry = priceLadder({...ROW, entry: null, lots: null});
    expect(noEntry.rungs.find(r => r.key === 'now')).toMatchObject({price: 110, rupees: null, perLot: null});
    expect(priceLadder({...ROW, lots: null}).rungs.find(r => r.key === 'now')).toMatchObject({rupees: 1500, perLot: null});
  });
  it('a short: the stop is above, targets below, money counts the other way; unset slots and a missing stop at their ends', () => {
    const sell = {side: 'SELL', qty: -50, lots: 1, entry: 100, now: {price: 95}, stop: 108, file: {targets: [{n: 1, price: 90}, {n: 2, price: 80}]}};
    const lad = priceLadder(sell);
    expect(lad.side).toBe('SELL');
    expect(lad.rungs.map(r => r.key)).toEqual(['stop', 'entry', 'now', 't1', 't2', 't3']);
    const by = Object.fromEntries(lad.rungs.map(r => [r.key, r]));
    expect([by.stop.rupees, by.now.rupees, by.t2.rupees, by.t2.perLot]).toEqual([-400, 250, 1000, 1000]);
    expect(priceLadder({...sell, stop: null}).rungs[0]).toMatchObject({key: 'stop', missing: true});
  });
  it('trade R now as a bar from -1 R to +3 R, clamped; not known is no bar', () => {
    expect(rGauge(0.8)).toEqual({value: 0.8, fill: 45, zero: 25, tone: 'up'});
    expect(rGauge(-2).fill).toBe(0);
    expect(rGauge(5).fill).toBe(100);
    expect(rGauge(null)).toBeNull();
  });
});

describe('the open file as figures (owner 12 Nov 2026)', () => {
  it('opens with the plan chips and the Targets & stop ladder, then the number tiles', () => {
    // T-3933: the service sends a profit step for every target of the ladder, so Net / lot is filled on each target row
    const steps = [...ROW.file.profit_steps.steps, {label: 'T2', kind: 'TARGET', premium: 120, net_per_lot: 1435, underlying_approx: 24541.7}];
    const html = renderWithQuery(<OpenFile row={{...ROW, file: {...ROW.file, profit_steps: {...ROW.file.profit_steps, steps}}}} now={NOW} />);
    const at = id => html.indexOf(`data-testid="${id}"`);
    expect(at('file-plan')).toBeGreaterThan(-1);
    expect(at('price-ladder')).toBeGreaterThan(at('file-plan'));
    expect(at('trade-facts')).toBeGreaterThan(at('price-ladder'));
    expect(at('file-more')).toBeGreaterThan(at('trade-facts'));
    const lad = text(html.slice(at('price-ladder'), at('trade-facts')));
    for (const part of ['Target 2 120.00 24541.7 +₹3,000 +₹1,500 +₹1,435', 'Target 1 reached 10:05 105.00 24512.4 +₹750 +₹375 +₹310', 'Stop 92.00 −₹1,200 −₹600',
      'Target 3 —', 'NIFTY at', 'Net / lot', 'Stop 90.00 → 92.00 · 10:10 · you']) expect(lad).toContain(part);
    expect(html).toContain('data-testid="ladder-t1-hit"');
    expect(html).not.toContain('data-testid="ladder-t2-hit"');
  });
  it('the tiles say P&L, Now, Stop, Target, Entry and Held as numbers; the money at the stop is a toned tile with the R bar', () => {
    const html = renderWithQuery(<OpenFile row={ROW} now={NOW} />);
    const t = text(html.slice(html.indexOf('data-testid="trade-facts"'), html.indexOf('data-testid="trade-signals"')));
    for (const part of ['P&L', '+₹1,500.00', '+10.0%', 'Now', '110.00', 'live 10:59', 'Stop', '92.00', 'Target', '120.00', 'Entry', '100.00',
      'Held', '2 lots · 150 qty', 'At the stop', '−₹1,350', '+0.80 R now']) expect(t).toContain(part);
    expect(html).toMatch(/data-testid="risk-value"[^>]*>−₹1,350|data-tone="down" data-testid="risk-value"/);
    expect(html).toContain('data-testid="r-gauge"');
    // the long explanations are behind the ?, not on the face of the file
    expect(t).not.toContain('The stop in force');
    expect(html).toContain('title="The stop in force: yours, your GTT, or the rule stop."');
    const keeps = renderWithQuery(<OpenFile row={{...ROW, risk: {state: 'keeps', value: -600, text: 'Stop keeps ₹600', r_now: null}}} now={NOW} />);
    expect(text(keeps)).toContain('+₹600');
    expect(text(keeps)).toContain('Trade R not known');
    expect(text(renderWithQuery(<OpenFile row={{...ROW, risk: {state: 'no_stop', value: null, text: 'No stop', r_now: null}}} now={NOW} />))).toContain('No stop');
  });
  it('the plan and GTT are chips, each note behind its ?', () => {
    expect(planChips(ROW).map(c => c.text)).toEqual(['Expires today', 'MIS 15:20', 'Plan exit in 42 min', 'No GTT', 'Partly sold']);
    // the time facts' real MIS value is a bare "HH:MM" (shared/contracts/option_facts.py): it reads the same
    const bare = {...ROW, file: {...ROW.file, time: {...ROW.file.time, mis_square_off_at: '15:20'}}};
    expect(planChips(bare).find(c => c.key === 'mis').text).toBe('MIS 15:20');
    expect(planChips({...ROW, file: {gtt: {status: 'ACTIVE', triggers: [92, 135]}}}).map(c => [c.text, c.help]))
      .toEqual([['Kite GTT set', 'GTT exit set on Kite · triggers 92.00, 135.00']]);   // UI spec TO1: words, never the served code
    expect(planChips({...ROW, file: {time: {minutes_to_plan_exit: 9}}})[0]).toMatchObject({text: 'Plan exit in 9 min', tone: 'act'});
    const html = renderWithQuery(<OpenFile row={ROW} now={NOW} />);
    expect(html).toContain('title="settles at the close"');
    expect(html).toContain('title="Partly sold: held 1 of 3 lots"');
  });
  it('events and how the money is counted sit in a closed fold at the bottom, every fact still there', () => {
    const html = renderWithQuery(<OpenFile row={{...ROW, booked: 'booked +₹1,200 today'}} now={NOW} />);
    expect(html).toMatch(/<details[^>]*data-testid="file-more"/);
    expect(html).not.toMatch(/<details[^>]*open/);
    const more = text(html.slice(html.indexOf('data-testid="file-more"')));
    for (const part of ['Holding above the stop; T1 reached', '09:40 Opened at 100.00', 'P&L: your own Kite fills', 'booked +₹1,200 today (not in the open figure)'])
      expect(more).toContain(part);
  });
});
